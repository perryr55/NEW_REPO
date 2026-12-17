"""Turn opportunity emails into opportunity records.

For each new received message:
  1. Split forwarded blocks (their original sender and date are what count).
  2. Decide the kind: a posting, or an update about one (closed, applied,
     shortlisted, rejected, offer, reopened), or not an opportunity at all
     ("stipend credited" mentions a stipend but is a payment notice).
  3. Postings: a job-board alert yields one item per job link; any other email
     yields one item, with fields extracted with their evidence.
  4. Entity resolution against known opportunities: merge, flag for review,
     or create a new one.
  5. Updates attach to the opportunity they are about (same topic, or the best
     match from the same organisation) as dated events.
Status is derived from events in effective-time order, so a late forward of an
old announcement cannot reopen a closed posting.
"""
import hashlib
import json
import re
import sqlite3
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from rapidfuzz.distance import JaroWinkler

from app.core import config
from app.ingestion.forwards import Segment, split_forwarded
from app.insights.deadlines import topic_key
from app.opportunities import extract as X
from app.opportunities.resolve import REVIEW_AT, estimate_u, match, record
from app.opportunities.sources import board_of, canonical_url, domain_root, job_key
from app.retrieval.temporal import fmt
from app.retrieval.threads import gmail_url

EVENT_FOR_KIND = {"posting": "SEEN", "closed": "CLOSED", "reopened": "REOPENED", "applied": "APPLIED",
                  "shortlisted": "SHORTLISTED", "rejected": "REJECTED", "offer": "OFFER"}
APPLICATION_ORDER = ["none", "applied", "shortlisted", "rejected", "offer"]
_PERSON = re.compile(r"^[A-Z][a-z]+(?: [A-Z][a-z.]+){0,2}$")


def _hid(*parts) -> str:
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:16]


def _day(ts: int | None) -> str | None:
    return datetime.fromtimestamp(ts, ZoneInfo(config.DISPLAY_TZ)).strftime("%Y-%m-%d") if ts else None


def _deadline_for(conn, message_id: str) -> tuple[int | None, str | None]:
    row = conn.execute(
        "SELECT due_ts, evidence FROM deadlines WHERE message_id=? AND kind='deadline' AND status='active' "
        "AND cancelled=0 ORDER BY COALESCE(effective_ts, 0) DESC, due_ts LIMIT 1", (message_id,)).fetchone()
    return (row[0], row[1]) if row else (None, None)


def _existing(conn) -> list[dict]:
    out = []
    for r in conn.execute("SELECT * FROM opportunities"):
        f = json.loads(r["fields"])
        out.append({"id": r["id"], "title": r["title"], "org": r["org"],
                    "location": json.loads(r["location"]) if r["location"] else None,
                    "deadline_day": f.get("deadline_day"), "url_canonical": f.get("url_canonical"),
                    "skills": f.get("skills"), "job_keys": json.loads(r["job_keys"])})
    return out


def _items_for(conn, msg, seg, links) -> list[dict]:
    text = seg.text
    source = board_of(seg.original_from or msg["sender_email"]) or "email"
    if source != "email":
        items = X.digest_items(text, links)
        if items:
            for it in items:
                it["source"] = source
            return items
    title, title_ev = X.role_title(msg["subject"], text)
    sender_name = msg["sender"].split("<")[0].strip().strip('"') if msg["sender"] else ""
    org, org_ev = X.organisation(text, sender_name, bool(_PERSON.match(sender_name)) or msg["is_sent"])
    if not org and seg.original_from and not board_of(seg.original_from):
        org, org_ev = domain_root(seg.original_from).split(".")[0], f"From: {seg.original_from}"
    link = X.apply_link(links)
    deadline_ts, deadline_ev = _deadline_for(conn, msg["id"])
    item = {
        "source": source, "title": title, "org": org, "location": X.location(text),
        "url": link["url"] if link else None,
        "url_canonical": canonical_url(link["url"]) if link else None,
        "job_key": job_key(link["url"]) if link else None,
        "stipend": X.stipends(text), "duration": X.duration(text), "eligibility": X.eligibility(text, seg.effective_ts),
        "skills": X.skills(text, conn, (org,)), "requirements": X.requirements(text, conn, (org,)),
        "deadline_ts": deadline_ts, "deadline_day": _day(deadline_ts),
        "evidence": {"title": title_ev, "org": org_ev, "deadline": deadline_ev},
    }
    return [item] if (title or org) else []


def _attach_update(conn, msg, seg, kind) -> str | None:
    """Find the opportunity an update is about: same topic first, then the same
    sending organisation (email domain, not a job board), then entity resolution."""
    key = topic_key(msg["subject"])
    sender = seg.original_from or msg["sender_email"]
    domain = None if (not sender or board_of(sender)) else domain_root(sender)
    by_domain = []
    for r in conn.execute("SELECT DISTINCT om.opportunity_id, m.subject, m.sender_email FROM opportunity_mentions om "
                          "JOIN messages m ON m.id = om.message_id WHERE om.opportunity_id IS NOT NULL "
                          "ORDER BY om.effective_ts DESC"):
        if topic_key(r["subject"]) == key:
            return r["opportunity_id"]
        if domain and r["sender_email"] and domain_root(r["sender_email"]) == domain:
            by_domain.append(r["opportunity_id"])
    if len(set(by_domain)) == 1:
        return by_domain[0]
    sender_name = msg["sender"].split("<")[0].strip().strip('"') if msg["sender"] else ""
    org, _ = X.organisation(seg.text, sender_name, bool(_PERSON.match(sender_name)))
    if not org and seg.original_from:
        org = domain_root(seg.original_from).split(".")[0]
    title, _ = X.role_title(msg["subject"], seg.text)
    probe = record({"title": title, "org": org})
    if not probe["org"]:
        return None
    existing = _existing(conn)
    u = estimate_u([record(e) for e in existing])
    best_p, best_id = 0.0, None
    for e in existing:
        cand = record(e)
        p = match(probe, cand, u)["probability"]
        if cand["org"] and JaroWinkler.similarity(cand["org"], probe["org"]) >= 0.90:
            p = max(p, REVIEW_AT)            # an update from the same organisation
        if p > best_p:
            best_p, best_id = p, e["id"]
    return best_id if best_p >= REVIEW_AT else None


def _merge_into(conn, opp_id: str, item: dict, ts: int) -> None:
    row = conn.execute("SELECT * FROM opportunities WHERE id=?", (opp_id,)).fetchone()
    fields = json.loads(row["fields"])
    for k in ("stipend", "duration", "eligibility", "url_canonical", "deadline_day", "deadline_ts"):
        if item.get(k) and not fields.get(k):
            fields[k] = item[k]
    fields["skills"] = sorted(set(fields.get("skills") or []) | set(item.get("skills") or []))
    known = {r["skill_id"] for r in fields.get("requirements") or []}
    fields["requirements"] = (fields.get("requirements") or []) + \
        [r for r in item.get("requirements") or [] if r["skill_id"] not in known]
    if item.get("deadline_ts") and item["deadline_ts"] != fields.get("deadline_ts"):
        fields["deadline_ts"], fields["deadline_day"] = item["deadline_ts"], item["deadline_day"]
    keys = sorted(set(json.loads(row["job_keys"])) | ({item["job_key"]} if item.get("job_key") else set()))
    conn.execute(
        "UPDATE opportunities SET title=COALESCE(title, ?), org=COALESCE(org, ?), location=COALESCE(location, ?), "
        "fields=?, job_keys=?, apply_url=COALESCE(apply_url, ?), last_seen=MAX(last_seen, ?) WHERE id=?",
        (item.get("title"), item.get("org"), json.dumps(item["location"]) if item.get("location") else None,
         json.dumps(fields), json.dumps(keys), item.get("url"), ts, opp_id))


def _create(conn, item: dict, ts: int) -> str:
    opp_id = _hid(item.get("job_key") or "", item.get("org"), item.get("title"), ts)
    fields = {k: item.get(k) for k in ("stipend", "duration", "eligibility", "skills", "requirements", "url_canonical",
                                       "deadline_ts", "deadline_day")}
    conn.execute(
        "INSERT OR IGNORE INTO opportunities (id, title, org, location, fields, job_keys, apply_url, first_seen, "
        "last_seen) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (opp_id, item.get("title"), item.get("org"),
         json.dumps(item["location"]) if item.get("location") else None, json.dumps(fields),
         json.dumps([item["job_key"]] if item.get("job_key") else []), item.get("url"), ts, ts))
    return opp_id


def _add_event(conn, opp_id, message_id, event, ts, evidence) -> None:
    conn.execute("INSERT OR IGNORE INTO opportunity_events (opportunity_id, message_id, event, effective_ts, evidence) "
                 "VALUES (?, ?, ?, ?, ?)", (opp_id, message_id, event, ts, (evidence or "")[:300]))


def refresh_status(conn, opp_id: str) -> None:
    events = conn.execute("SELECT event FROM opportunity_events WHERE opportunity_id=? ORDER BY effective_ts, id",
                          (opp_id,)).fetchall()
    status, app = "open", "none"
    for (e,) in events:
        if e == "CLOSED":
            status = "closed"
        elif e == "REOPENED":
            status = "open"
        elif e in ("APPLIED", "SHORTLISTED", "REJECTED", "OFFER"):
            cand = e.lower()
            if APPLICATION_ORDER.index(cand) > APPLICATION_ORDER.index(app):
                app = cand
    conn.execute("UPDATE opportunities SET status=?, application_status=? WHERE id=?", (status, app, opp_id))


def process_messages(conn: sqlite3.Connection) -> dict:
    rows = conn.execute(
        "SELECT m.* FROM messages m LEFT JOIN opportunity_scans s ON s.message_id = m.id "
        "WHERE s.message_id IS NULL AND m.is_sent = 0 ORDER BY m.internal_ts").fetchall()
    stats = {"messages": 0, "new": 0, "merged": 0, "review": 0, "updates": 0}
    for msg in rows:
        links = [dict(r) for r in conn.execute("SELECT anchor, url FROM links WHERE message_id=? ORDER BY position",
                                               (msg["id"],))]
        for seg in split_forwarded(f"{msg['subject']}.\n{msg['body_clean']}", msg["internal_ts"]):
            raw_seg = msg["body_raw"] if not seg.forwarded else seg.text
            kind = X.message_kind(seg.text)
            source = board_of(seg.original_from or msg["sender_email"]) or "email"
            if source != "email" and kind is None:
                kind = "posting"
            if kind in (None, "not_opportunity"):
                continue
            stats["messages"] += 1
            if kind != "posting":
                opp_id = _attach_update(conn, msg, seg, kind)
                if opp_id:
                    _add_event(conn, opp_id, msg["id"], EVENT_FOR_KIND[kind], seg.effective_ts, seg.text[:300])
                    refresh_status(conn, opp_id)
                    stats["updates"] += 1
                continue
            text_seg = Segment(raw_seg, seg.effective_ts, seg.forwarded, seg.original_from) \
                if source != "email" else seg       # job-board digests keep their line layout
            for item in _items_for(conn, msg, text_seg, links):
                existing = _existing(conn)
                u = estimate_u([record(e) for e in existing])
                probe = record(item)
                scored = sorted(((match(probe, record(e), u), e["id"]) for e in existing),
                                key=lambda x: x[0]["probability"], reverse=True)
                best = scored[0] if scored else None
                if best and best[0]["decision"] == "merge":
                    opp_id = best[1]
                    _merge_into(conn, opp_id, item, seg.effective_ts)
                    stats["merged"] += 1
                else:
                    opp_id = _create(conn, item, seg.effective_ts)
                    stats["new"] += 1
                    if best and best[0]["decision"] == "review":
                        a, b = sorted([opp_id, best[1]])
                        conn.execute("INSERT OR REPLACE INTO opportunity_review (a, b, probability, explanation) "
                                     "VALUES (?, ?, ?, ?)", (a, b, best[0]["probability"],
                                                             json.dumps(best[0]["explanation"])))
                        stats["review"] += 1
                mention_id = _hid(msg["id"], item.get("job_key"), item.get("title"), item.get("org"))
                conn.execute(
                    "INSERT OR IGNORE INTO opportunity_mentions (id, opportunity_id, message_id, source, kind, title, "
                    "org, data, effective_ts, match_info) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (mention_id, opp_id, msg["id"], item["source"], kind, item.get("title"), item.get("org"),
                     json.dumps(item, default=list), seg.effective_ts,
                     json.dumps(best[0]) if best else None))
                _add_event(conn, opp_id, msg["id"], "SEEN", seg.effective_ts, item.get("evidence") and
                           json.dumps(item["evidence"], default=str))
                refresh_status(conn, opp_id)
        conn.execute("INSERT OR REPLACE INTO opportunity_scans (message_id, scanned_at) VALUES (?, ?)",
                     (msg["id"], int(time.time())))
    _detect_applications_from_sent(conn)
    conn.commit()
    return stats


def _detect_applications_from_sent(conn) -> None:
    """A sent email to the organisation's domain after the posting appeared
    counts as an application (weak evidence, marked as such)."""
    for opp in conn.execute("SELECT id, first_seen FROM opportunities WHERE application_status='none'").fetchall():
        domains = set()
        for m in conn.execute("SELECT m.sender_email FROM opportunity_mentions om JOIN messages m ON m.id=om.message_id "
                              "WHERE om.opportunity_id=?", (opp["id"],)):
            if m[0] and not board_of(m[0]):
                domains.add(domain_root(m[0]))
        for d in domains:
            hit = conn.execute("SELECT id, internal_ts, subject FROM messages WHERE is_sent=1 AND internal_ts>=? "
                               "AND recipients LIKE ? LIMIT 1", (opp["first_seen"], f"%@{d}%")).fetchone()
            if hit:
                _add_event(conn, opp["id"], hit["id"], "APPLIED", hit["internal_ts"],
                           f"You emailed {d}: {hit['subject']} (inferred from sent mail)")
                refresh_status(conn, opp["id"])
                break


def list_opportunities(conn, status: str | None = "open", now: float | None = None, limit: int = 30) -> list[dict]:
    now = now or time.time()
    out = []
    for r in conn.execute("SELECT * FROM opportunities ORDER BY last_seen DESC"):
        f = json.loads(r["fields"])
        expired = bool(f.get("deadline_ts")) and f["deadline_ts"] < now
        state = "expired" if (r["status"] == "open" and expired) else r["status"]
        if status and state != status:
            continue
        sources = [x[0] for x in conn.execute("SELECT DISTINCT source FROM opportunity_mentions WHERE opportunity_id=? "
                                              "UNION SELECT DISTINCT kind FROM opportunity_sources WHERE opportunity_id=?",
                                              (r["id"], r["id"]))]
        first_msg = conn.execute("SELECT m.rfc822_id FROM opportunity_mentions om JOIN messages m ON m.id=om.message_id "
                                 "WHERE om.opportunity_id=? ORDER BY om.effective_ts LIMIT 1", (r["id"],)).fetchone()
        out.append({
            "opportunity_id": r["id"], "title": r["title"], "org": r["org"],
            "location": json.loads(r["location"]) if r["location"] else None,
            "deadline": fmt(f["deadline_ts"]) if f.get("deadline_ts") else None,
            "days_left": round((f["deadline_ts"] - now) / 86400, 1) if f.get("deadline_ts") else None,
            "status": state, "application_status": r["application_status"],
            "stipend": f.get("stipend"), "duration": (f.get("duration") or {}).get("text"),
            "eligibility": f.get("eligibility"),
            "requirements": [{"skill": q["label"], "strength": q["strength"]} for q in f.get("requirements") or []],
            "apply_url": r["apply_url"], "sources": sources,
            "seen_in_emails": conn.execute("SELECT COUNT(*) FROM opportunity_mentions WHERE opportunity_id=?",
                                           (r["id"],)).fetchone()[0],
            "gmail_url": gmail_url(first_msg[0]) if first_msg else None,
        })
        if len(out) >= limit:
            break
    return out


def detail(conn, opp_id: str) -> dict | None:
    r = conn.execute("SELECT * FROM opportunities WHERE id=?", (opp_id,)).fetchone()
    if not r:
        return None
    mentions = [{"source": m["source"], "kind": m["kind"], "title": m["title"], "org": m["org"],
                 "date": fmt(m["effective_ts"]), "match": json.loads(m["match_info"]) if m["match_info"] else None,
                 "untrusted_data": json.loads(m["data"])}
                for m in conn.execute("SELECT * FROM opportunity_mentions WHERE opportunity_id=? ORDER BY effective_ts",
                                      (opp_id,))]
    events = [{"event": e["event"], "date": fmt(e["effective_ts"]), "untrusted_evidence": e["evidence"]}
              for e in conn.execute("SELECT * FROM opportunity_events WHERE opportunity_id=? ORDER BY effective_ts, id",
                                    (opp_id,))]
    reviews = [{"other": x["b"] if x["a"] == opp_id else x["a"], "probability": x["probability"],
                "why": json.loads(x["explanation"])}
               for x in conn.execute("SELECT * FROM opportunity_review WHERE (a=? OR b=?) AND decision IS NULL",
                                     (opp_id, opp_id))]
    web = [{"kind": w["kind"], "url": w["url"], "fetched": fmt(w["fetched_at"]), "untrusted_quotes": json.loads(w["quotes"]),
            "data": json.loads(w["data"])}
           for w in conn.execute("SELECT * FROM opportunity_sources WHERE opportunity_id=? ORDER BY fetched_at", (opp_id,))]
    return {"opportunity_id": opp_id, "title": r["title"], "org": r["org"], "status": r["status"],
            "application_status": r["application_status"], "fields": json.loads(r["fields"]),
            "job_keys": json.loads(r["job_keys"]), "mentions": mentions, "web_sources": web, "history": events,
            "possible_duplicates": reviews}

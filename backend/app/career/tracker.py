"""The application tracker. Stages come from dated events: the email pipeline
already reads "we received your application", "shortlisted", "regret to
inform", "offer" and sent mail to the organisation; the user can also say it.
Each card shows the sentence (or the user's words) that moved it, so a wrong
move is visible and can be corrected."""
import json
import time

from app.core import config
from app.insights.deadlines import upcoming
from app.opportunities import pipeline as P
from app.opportunities.sources import board_of
from app.retrieval.temporal import fmt

STAGES = ["saved", "applied", "shortlisted", "offer", "rejected"]
EVENT_FOR = {"applied": "APPLIED", "shortlisted": "SHORTLISTED", "rejected": "REJECTED", "offer": "OFFER"}


def _latest_label(conn, opp_id: str) -> str | None:
    r = conn.execute("SELECT label FROM match_feedback WHERE opportunity_id=? AND label IS NOT NULL ORDER BY at DESC, id DESC "
                     "LIMIT 1", (opp_id,)).fetchone()
    return r["label"] if r else None


def _threads(conn, opp_id: str) -> set[str]:
    return {r[0] for r in conn.execute("SELECT DISTINCT m.thread_id FROM opportunity_mentions om JOIN messages m "
                                       "ON m.id=om.message_id WHERE om.opportunity_id=? UNION SELECT DISTINCT m.thread_id "
                                       "FROM opportunity_events e JOIN messages m ON m.id=e.message_id "
                                       "WHERE e.opportunity_id=?", (opp_id, opp_id))}


def contact_for(conn, opp_id: str) -> str | None:
    """The organisation's own address from its emails about this opening (not a job board)."""
    for (addr,) in conn.execute(
            "SELECT m.sender_email FROM opportunity_events e JOIN messages m ON m.id=e.message_id WHERE e.opportunity_id=? "
            "AND m.is_sent=0 UNION ALL SELECT m.sender_email FROM opportunity_mentions om JOIN messages m "
            "ON m.id=om.message_id WHERE om.opportunity_id=?", (opp_id, opp_id)):
        if addr and not board_of(addr) and "noreply" not in addr and "no-reply" not in addr:
            return addr
    return None


def _card(conn, r, now: float) -> dict | None:
    stage = r["application_status"] if r["application_status"] != "none" else None
    if stage is None:
        stage = "saved" if _latest_label(conn, r["id"]) == "interested" else None
    if stage is None:
        return None
    f = json.loads(r["fields"])
    last = conn.execute("SELECT * FROM opportunity_events WHERE opportunity_id=? AND event<>'SEEN' "
                        "ORDER BY effective_ts DESC, id DESC LIMIT 1", (r["id"],)).fetchone()
    since = last["effective_ts"] if last else r["first_seen"]
    letter = conn.execute("SELECT MAX(version) FROM letters WHERE opportunity_id=?", (r["id"],)).fetchone()[0]
    return {"opportunity_id": r["id"], "title": r["title"], "org": r["org"], "stage": stage, "status": r["status"],
            "since": fmt(since), "since_ts": since, "found_ts": r["first_seen"], "deadline_ts": f.get("deadline_ts"),
            "days_in_stage": int((now - since) // 86400),
            "deadline": f.get("deadline_day"),
            "days_left": round((f["deadline_ts"] - now) / 86400, 1) if f.get("deadline_ts") else None,
            "moved_by": {"event": last["event"], "date": fmt(last["effective_ts"]),
                         "untrusted_evidence": (last["evidence"] or "")[:240],
                         "from": "your words" if last["message_id"] is None else "an email"} if last else None,
            "letter_version": letter}


def board(conn, now: float | None = None) -> dict:
    now = now or time.time()
    cards = [c for c in (_card(conn, r, now) for r in conn.execute("SELECT * FROM opportunities")) if c]
    cols = {s: sorted([c for c in cards if c["stage"] == s], key=lambda c: c["days_in_stage"]) for s in STAGES}
    detected = [{"opportunity_id": e["opportunity_id"], "org": e["org"], "title": e["title"], "event": e["event"].lower(),
                 "date": fmt(e["effective_ts"]), "untrusted_evidence": (e["evidence"] or "")[:200], "thread_id": e["thread_id"],
                 "stage_now": e["application_status"]}
                for e in conn.execute(
                    "SELECT e.*, o.org, o.title, o.application_status, m.thread_id FROM opportunity_events e "
                    "JOIN opportunities o ON o.id=e.opportunity_id JOIN messages m ON m.id=e.message_id "
                    "WHERE e.message_id IS NOT NULL AND e.event IN ('APPLIED','SHORTLISTED','REJECTED','OFFER','CLOSED') "
                    "AND e.effective_ts>=? ORDER BY e.effective_ts DESC LIMIT 8", (int(now - 30 * 86400),))]
    return {"columns": cols, "counts": {s: len(v) for s, v in cols.items()}, "detected": detected,
            "note": "Stages move from emails (each card shows the sentence) or from what you tell me."}


def set_stage(conn, opp_id: str, stage: str, note: str = "", now: float | None = None) -> dict:
    now = now or time.time()
    r = conn.execute("SELECT id, title, org FROM opportunities WHERE id=?", (opp_id,)).fetchone()
    if not r:
        return {"ok": False, "error": "Unknown opportunity id."}
    if stage in ("saved", "not_interested"):
        conn.execute("INSERT INTO match_feedback (opportunity_id, label, note, at) VALUES (?, ?, ?, ?)",
                     (opp_id, "interested" if stage == "saved" else "not_interested", note[:300], int(now)))
        conn.commit()
        return {"ok": True, "opportunity_id": opp_id, "stage": stage}
    if stage not in EVENT_FOR:
        return {"ok": False, "error": f"stage is one of {['saved', 'not_interested', *EVENT_FOR]}"}
    P._add_event(conn, opp_id, None, EVENT_FOR[stage], int(now), f"You said: {note}" if note else "You said so.")
    P.refresh_status(conn, opp_id)
    conn.commit()
    now_stage = conn.execute("SELECT application_status FROM opportunities WHERE id=?", (opp_id,)).fetchone()[0]
    out = {"ok": True, "opportunity_id": opp_id, "stage": now_stage}
    if now_stage != stage:
        out["note"] = (f"Recorded, but the card stays at '{now_stage}': stages only move forward "
                       "(applied, shortlisted, rejected, offer).")
    return out


def today(conn, now: float | None = None) -> list[dict]:
    """What to do about applications today, most urgent first, each with why."""
    now = now or time.time()
    out = []
    by_thread = {}
    cards = [c for c in (_card(conn, r, now) for r in conn.execute("SELECT * FROM opportunities")) if c]
    for c in cards:
        for t in _threads(conn, c["opportunity_id"]):
            by_thread[t] = c
    for d in upcoming(conn, days=7, now=now):
        c = by_thread.get(d["thread_id"])
        if c and d["kind"] == "event":
            out.append({"do": "prepare", "opportunity_id": c["opportunity_id"], "title": c["title"], "org": c["org"],
                        "when": d["due"], "urgency": d["days_left"],
                        "why": f"Dated event in their email: \"{d['untrusted_evidence'][:160]}\"",
                        "next": f"applications(action='prep', opportunity_id='{c['opportunity_id']}')"})
    for c in cards:
        if c["stage"] == "saved" and c["days_left"] is not None and 0 <= c["days_left"] <= 7:
            out.append({"do": "apply", "opportunity_id": c["opportunity_id"], "title": c["title"], "org": c["org"],
                        "when": c["deadline"], "urgency": c["days_left"],
                        "why": f"You marked it interesting and it closes in {c['days_left']:.0f} days.",
                        "next": f"letter_pack(opportunity_id='{c['opportunity_id']}')"})
        elif c["stage"] == "applied" and c["days_in_stage"] >= config.FOLLOW_UP_DAYS and c["status"] == "open":
            to = contact_for(conn, c["opportunity_id"])
            out.append({"do": "follow_up", "opportunity_id": c["opportunity_id"], "title": c["title"], "org": c["org"],
                        "when": None, "urgency": 10, "contact": to,
                        "why": f"Applied {c['days_in_stage']} days ago with no news since.",
                        "next": (f"outreach_pack(kind='follow_up', to_email='{to}', opportunity_id='{c['opportunity_id']}')"
                                 if to else "No address from them in your mail; follow up through their portal.")})
        elif c["stage"] == "shortlisted" and c["days_in_stage"] >= 7:
            out.append({"do": "check", "opportunity_id": c["opportunity_id"], "title": c["title"], "org": c["org"],
                        "when": None, "urgency": 12, "why": f"Shortlisted {c['days_in_stage']} days ago and nothing since.",
                        "next": "Search your mail for interview details; ask them if nothing came."})
    return sorted(out, key=lambda a: a["urgency"])


def prep(conn, opp_id: str, explain: dict | None, answers: list[dict]) -> dict:
    """Interview preparation pack: what they asked for, your evidence, dated
    events and the emails about it, and your saved answers that fit."""
    d = P.detail(conn, opp_id)
    if d is None:
        return {"ok": False, "error": "Unknown opportunity id."}
    threads = _threads(conn, opp_id)
    events = [x for x in upcoming(conn, days=30, include_past_days=1) if x["thread_id"] in threads]
    mails = [dict(r) for r in conn.execute(
        "SELECT subject, sender, internal_ts FROM messages WHERE thread_id IN (%s) ORDER BY internal_ts DESC LIMIT 6"
        % ",".join("?" * len(threads)), tuple(threads))] if threads else []
    reqs = (d["fields"].get("requirements") or [])
    prep_qs = ["Tell me about yourself.", f"Why {d['org'] or 'this organisation'}?",
               "Describe a project you are proud of and your part in it."] + \
              [f"Walk me through your experience with {r['label']}." for r in reqs if r["strength"] == "required"][:4]
    return {"ok": True, "opportunity": {"id": opp_id, "title": d["title"], "org": d["org"],
                                        "stage": d["application_status"]},
            "they_ask_for": [{"skill": r["label"], "strength": r["strength"], "untrusted_quote": r["evidence"][:200]}
                             for r in reqs][:10],
            "your_evidence": (explain or {}).get("best_evidence", []),
            "gaps": (explain or {}).get("skills", {}).get("missing_required", []),
            "dated_events": [{"when": e["due"], "untrusted_evidence": e["untrusted_evidence"][:200]} for e in events],
            "emails": [{"subject": m["subject"], "from": m["sender"], "date": fmt(m["internal_ts"])} for m in mails],
            "likely_questions": prep_qs, "your_saved_answers": answers,
            "how": "Practise each likely question out loud with one concrete example from your evidence. "
                   "For gaps, prepare an honest line on how you would learn it. Save good answers with answer_bank."}

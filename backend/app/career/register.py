"""Opportunities found outside email: a web page Hermes found, or a company's
own job board. Nothing reaches the opportunity list on the agent's word alone.

Web pages: Hermes proposes fields, each with the exact sentence it read them in.
The server fetches the page itself (or, for pages it cannot fetch, takes the
agent's extracted text, marked as such), keeps only the visible text, and keeps
a field only if its quote is really on the page and the quote really contains
the value. Title and organisation must survive, or nothing is registered.
Skills, eligibility, stipend and duration are then read from the page by the
same extractors used for email, so web and email openings are ranked alike.

Job boards (Greenhouse, Lever, Ashby) are the organisation's own structured
feed, so their fields are taken as given (see ats.py)."""
import hashlib
import json
import re
import time
import unicodedata

from app.core import config
from app.insights import deadlines as D
from app.ingestion.html_text import extract_html
from app.opportunities import extract as X
from app.opportunities import pipeline as P
from app.opportunities.resolve import estimate_u, match, record
from app.opportunities.sources import canonical_url, job_key
from app.career import http

FIELDS = ("title", "org", "deadline", "location", "stipend", "eligibility", "duration", "apply_url")
REQUIRED = ("title", "org")
_ZW = re.compile(r"[\u200b-\u200f\u2060\ufeff\u00ad]")
_QUOTES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-",
                         "\u2212": "-", "\u00a0": " ", "\u20b9": "rs "})
_STOP = {"the", "a", "an", "of", "and", "at", "in", "for", "to", "on", "by", "with", "is", "are", "be", "rs"}


def norm(text: str) -> str:
    t = unicodedata.normalize("NFKC", _ZW.sub("", text or "")).translate(_QUOTES).lower()
    return re.sub(r"\s+", " ", t).strip()


def _tokens(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", norm(text)) if w not in _STOP]


def supports(value: str, quote: str) -> bool:
    """The quote contains the value: every word of a short value, or at least
    80% of a long one (dates and amounts may be written slightly differently)."""
    v, q = _tokens(value), set(_tokens(quote))
    if not v:
        return False
    hit = sum(1 for w in v if w in q)
    return hit == len(v) if len(v) <= 4 else hit / len(v) >= 0.8


def page_text(content_type: str, body: str) -> tuple[str, list[str]]:
    """Visible text only (hidden text is a classic place for injected
    instructions), one block per line, plus the page's links."""
    if "html" not in (content_type or "") and not re.search(r"<(html|body|div|p)\b", body[:2000], re.I):
        return body[:config.WEB_TEXT_CHARS], []
    page = extract_html(body)
    lines = [b["text"].strip() for b in page["blocks"] if b["text"].strip()]
    return "\n".join(lines)[:config.WEB_TEXT_CHARS], [lk.get("url") for lk in page["links"] if lk.get("url")]


def verify(fields: dict, text: str, links: list[str], page_url: str) -> tuple[dict, list[dict]]:
    """Keep each proposed field whose quote is on the page and contains its value."""
    hay = norm(text)
    kept, dropped = {}, []
    for name, spec in (fields or {}).items():
        if name not in FIELDS:
            dropped.append({"field": name, "why": "not a field this tool stores"})
            continue
        if not isinstance(spec, dict):
            spec = {"value": spec}
        value, quote = str(spec.get("value") or "").strip(), str(spec.get("quote") or "").strip()
        if name == "apply_url":
            ok = value and (canonical_url(value) == canonical_url(page_url) or
                            canonical_url(value) in {canonical_url(u) for u in links})
            (kept.__setitem__(name, {"value": value, "quote": "link on the page"}) if ok else
             dropped.append({"field": name, "why": "this link is not on the page"}))
            continue
        if not value or not quote:
            dropped.append({"field": name, "why": "needs both a value and the exact sentence it came from"})
        elif len(quote) > 400:
            dropped.append({"field": name, "why": "quote longer than 400 characters; quote one sentence"})
        elif norm(quote) not in hay:
            dropped.append({"field": name, "why": "quote not found on the page (copy it exactly)"})
        elif not supports(value, quote):
            dropped.append({"field": name, "why": "the quote does not contain this value"})
        else:
            kept[name] = {"value": value, "quote": quote}
    return kept, dropped


def _deadline(quote: str, value: str, now: float) -> int | None:
    for d in D.extract(quote, int(now)) + D.extract(f"Apply by {value}.", int(now)):
        if d["due_ts"] > now - 86400:
            return d["due_ts"]
    return None


def _hid(*parts) -> str:
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:16]


def upsert(conn, item: dict, source_kind: str, url: str, quotes: dict, data: dict, now: float) -> dict:
    """Create or merge an opportunity exactly as the email pipeline does, then
    record where it came from."""
    ts = int(now)
    existing = P._existing(conn)
    u = estimate_u([record(e) for e in existing])
    probe = record(item)
    scored = sorted(((match(probe, record(e), u), e["id"]) for e in existing),
                    key=lambda x: x[0]["probability"], reverse=True)
    best = scored[0] if scored else None
    if best and best[0]["decision"] == "merge":
        opp_id, outcome = best[1], "merged"
        P._merge_into(conn, opp_id, item, ts)
    else:
        opp_id, outcome = P._create(conn, item, ts), "created"
        if best and best[0]["decision"] == "review":
            a, b = sorted([opp_id, best[1]])
            conn.execute("INSERT OR REPLACE INTO opportunity_review (a, b, probability, explanation) VALUES (?, ?, ?, ?)",
                         (a, b, best[0]["probability"], json.dumps(best[0]["explanation"])))
            outcome = "created_possible_duplicate"
    conn.execute("INSERT OR REPLACE INTO opportunity_sources (id, opportunity_id, kind, url, fetched_at, text_hash, quotes, "
                 "data) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                 (_hid(opp_id, canonical_url(url)), opp_id, source_kind, url, ts, data.get("text_hash"),
                  json.dumps(quotes), json.dumps({k: v for k, v in data.items() if k != "text_hash"})))
    P._add_event(conn, opp_id, None, "SEEN", ts, f"{source_kind}: {url}")
    P.refresh_status(conn, opp_id)
    conn.commit()
    return {"opportunity_id": opp_id, "outcome": outcome}


def item_from_text(conn, title: str, org: str, text: str, url: str | None, now: float) -> dict:
    return {
        "source": "web", "title": title, "org": org, "location": X.location(text),
        "url": url, "url_canonical": canonical_url(url) if url else None, "job_key": job_key(url) if url else None,
        "stipend": X.stipends(text), "duration": X.duration(text), "eligibility": X.eligibility(text, now),
        "skills": X.skills(text, conn, (org,)), "requirements": X.requirements(text, conn, (org,)),
        "deadline_ts": None, "deadline_day": None,
    }


def register_web(conn, url: str, fields: dict, text: str = "", now: float | None = None) -> dict:
    now = now or time.time()
    if not re.match(r"https?://", url or ""):
        return {"ok": False, "error": "Give the page's http(s) address."}
    agent_text = bool(text.strip())
    final, links = url, []
    if agent_text:
        body, ctype = text[:config.WEB_TEXT_CHARS * 2], "text/plain"
    else:
        try:
            ctype, body, final = http.get(url)
        except http.FetchError as e:
            return {"ok": False, "error": str(e),
                    "next": "If the page needs JavaScript, extract its text with your web tools and pass it as `text`."}
    page, links = page_text(ctype, body)
    if len(page.split()) < 20:
        return {"ok": False, "error": "The page has almost no readable text; nothing was registered."}
    kept, dropped = verify(fields, page, links, final)
    missing = [f for f in REQUIRED if f not in kept]
    if missing:
        return {"ok": False, "error": f"Could not confirm {', '.join(missing)} on the page, so nothing was registered.",
                "dropped": dropped}
    item = item_from_text(conn, kept["title"]["value"], kept["org"]["value"], page,
                          kept.get("apply_url", {}).get("value") or final, now)
    if "location" in kept:
        item["location"] = X.location(kept["location"]["quote"]) or item["location"]
    if "deadline" in kept:
        due = _deadline(kept["deadline"]["quote"], kept["deadline"]["value"], now)
        if due:
            item["deadline_ts"], item["deadline_day"] = due, P._day(due)
        else:
            dropped.append({"field": "deadline", "why": "could not read a future date from the quote"})
    if "stipend" in kept:
        item["stipend"] = X.stipends(kept["stipend"]["quote"]) or [{"text": kept["stipend"]["value"], "applies_to": None,
                                                                   "evidence": kept["stipend"]["quote"]}]
    if "duration" in kept:
        item["duration"] = X.duration(kept["duration"]["quote"]) or {"text": kept["duration"]["value"],
                                                                     "evidence": kept["duration"]["quote"]}
    item["evidence"] = {k: v["quote"] for k, v in kept.items()}
    data = {"text_hash": hashlib.sha256(norm(page).encode()).hexdigest()[:16], "final_url": final,
            "text_from": "agent_extract" if agent_text else "server_fetch"}
    out = upsert(conn, item, "web", final, {k: v for k, v in kept.items()}, data, now)
    return {"ok": True, **out, "kept": sorted(kept), "dropped": dropped,
            "skills_found": [r["label"] for r in item["requirements"]][:10],
            "note": ("Text came from your extraction, not a server fetch; treat it as less certain."
                     if agent_text else "Fields were checked against the page the server fetched.")}

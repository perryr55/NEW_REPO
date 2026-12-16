"""Which senders are newsletters (subscriptions you read), as opposed to other mass mail.

A sender becomes a candidate when its mail is mass mail (mailing-list headers,
Gmail's categories or a no-reply address), is not a job board (the opportunity
pipeline reads those), is not mostly receipts, offers or alerts (by the priority
classifier's category), and looks like something to read: the classifier calls
it a newsletter, or it is long, or it is a list of article links. Two such emails
in 30 days make it a candidate. The user then includes or excludes it; until
they decide, candidates are shown and the user is reminded to choose.
"""
import json
import re
import time

from app.opportunities.sources import board_of

NOT_READING = {"transactional", "promotion", "opportunity", "action_needed", "event_deadline", "personal"}
MIN_MESSAGES = 2
WINDOW_DAYS = 30
_NAME_JUNK = re.compile(r"\b(no-?reply|newsletters?|digest|team|via)\b", re.I)


def looks_readable(msg, category: str | None, blocks: list[dict] | None, title_links: int = 0) -> bool:
    if category in NOT_READING:
        return False
    if category == "newsletter":
        return True
    words = len((msg["body_raw"] or "").split())
    titles = sum(1 for b in blocks or [] if b["k"].startswith("h") and 3 <= len(b["text"].split()) <= 20)
    return words >= 250 or titles >= 3 or title_links >= 3


def _name(sender: str, email: str) -> str:
    m = re.match(r"\s*\"?([^\"<]+?)\"?\s*<", sender or "")
    if m and m.group(1).strip():
        return m.group(1).strip()
    domain = email.split("@")[-1].split(".")
    return (domain[-2] if len(domain) > 1 else domain[0]).title()


def discover(conn, now: float | None = None) -> dict:
    """Update the list of newsletter senders from recent mail."""
    now = now or time.time()
    since = int(now - WINDOW_DAYS * 86400)
    rows = conn.execute(
        "SELECT m.id, m.sender, m.sender_email, m.body_raw, m.internal_ts, i.category, b.blocks, "
        "(SELECT COUNT(*) FROM links l WHERE l.message_id = m.id AND length(l.anchor) - length(replace(l.anchor, ' ', '')) "
        "BETWEEN 2 AND 19) AS title_links "
        "FROM messages m LEFT JOIN email_insights i ON i.message_id = m.id "
        "LEFT JOIN message_blocks b ON b.message_id = m.id "
        "WHERE m.is_bulk = 1 AND m.is_sent = 0 AND m.internal_ts >= ?", (since,)).fetchall()
    by_sender: dict[str, list] = {}
    for r in rows:
        email = (r["sender_email"] or "").lower()
        if not email or board_of(email):
            continue
        blocks = json.loads(r["blocks"]) if r["blocks"] else None
        if looks_readable(r, r["category"], blocks, r["title_links"]):
            by_sender.setdefault(email, []).append(r)
    added = 0
    with conn:
        for email, msgs in by_sender.items():
            first, last = min(m["internal_ts"] for m in msgs), max(m["internal_ts"] for m in msgs)
            row = conn.execute("SELECT id FROM reading_sources WHERE sender_email=?", (email,)).fetchone()
            if row:
                conn.execute("UPDATE reading_sources SET messages=?, last_seen=MAX(last_seen, ?) WHERE id=?",
                             (len(msgs), last, row["id"]))
            elif len(msgs) >= MIN_MESSAGES:
                conn.execute("INSERT INTO reading_sources (sender_email, name, status, messages, first_seen, last_seen) "
                             "VALUES (?, ?, 'candidate', ?, ?, ?)", (email, _name(msgs[0]["sender"], email),
                                                                     len(msgs), first, last))
                added += 1
    return {"new_candidates": added}


def listing(conn) -> list[dict]:
    return [{"source": r["name"], "sender": r["sender_email"], "status": r["status"], "emails_30d": r["messages"],
             "weight": round(r["weight"], 2)}
            for r in conn.execute("SELECT * FROM reading_sources ORDER BY status='exclude', last_seen DESC")]


def set_status(conn, names: list[str], status: str) -> dict:
    """Include or exclude sources by name or sender address (case-insensitive,
    partial match). A sender not seen yet can be included by its address."""
    if status not in ("include", "exclude"):
        return {"ok": False, "error": "status is include or exclude"}
    changed, unknown = [], []
    now = int(time.time())
    with conn:
        for n in names:
            key = n.strip().lower()
            rows = conn.execute("SELECT id, name FROM reading_sources WHERE lower(name)=? OR sender_email=?",
                                (key, key)).fetchall() or conn.execute(
                "SELECT id, name FROM reading_sources WHERE lower(name) LIKE ? OR sender_email LIKE ?",
                (f"%{key}%", f"%{key}%")).fetchall()
            if not rows and "@" in key:
                conn.execute("INSERT INTO reading_sources (sender_email, name, status, messages, first_seen, last_seen) "
                             "VALUES (?, ?, ?, 0, ?, ?)", (key, _name("", key), status, now, now))
                changed.append(key)
                continue
            if not rows:
                unknown.append(n)
            for r in rows:
                conn.execute("UPDATE reading_sources SET status=? WHERE id=?", (status, r["id"]))
                changed.append(r["name"])
    return {"ok": not unknown, "changed": changed, "unknown": unknown}
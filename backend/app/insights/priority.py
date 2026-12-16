"""Priority inbox: an explainable 0-100 score per email.

The score adds up visible reasons (category, written directly to you, asks you
something, how often you reply to this sender, unread, age, already answered),
and each reason is returned with its points so the ranking can be questioned.
It is computed at request time because it depends on the clock and on replies.
"""
import json
import sqlite3
import time

from app.insights.categories import CATEGORY_WEIGHT
from app.insights.classify import REQUEST
from app.retrieval.temporal import fmt
from app.retrieval.threads import gmail_url
from app.storage import repository as repo

BASE = 30
HIGH, MEDIUM = 70, 45


def _sender_affinity(conn: sqlite3.Connection, sender_email: str) -> tuple[float, bool]:
    """(share of their threads you replied in, whether you have ever emailed them)."""
    total, replied = conn.execute(
        "WITH t AS (SELECT DISTINCT thread_id FROM messages WHERE sender_email=? AND is_sent=0) "
        "SELECT COUNT(*), COALESCE(SUM(EXISTS(SELECT 1 FROM messages s WHERE s.thread_id=t.thread_id "
        "AND s.is_sent=1)), 0) FROM t", (sender_email,)).fetchone()
    emailed = conn.execute("SELECT 1 FROM messages WHERE is_sent=1 AND recipients LIKE ? LIMIT 1",
                           (f"%{sender_email}%",)).fetchone() is not None
    return (replied / total if total else 0.0), emailed


def score(conn: sqlite3.Connection, m: sqlite3.Row, my_email: str | None, now: float) -> dict:
    reasons: list[tuple[str, int]] = []
    category = m["category"] or "uncategorized"
    w = CATEGORY_WEIGHT.get(category, 0)
    if w:
        reasons.append((f"category: {category.replace('_', ' ')}", w))
    if my_email and my_email in (m["to_addrs"] or ""):
        reasons.append(("sent directly to you", 10))
    if m["is_bulk"]:
        reasons.append(("automated or mass email", -15))
    elif REQUEST.search(f"{m['subject']}\n{m['body_clean'][:1500]}"):
        reasons.append(("asks you something", 10))
    if not m["is_bulk"] and m["sender_email"]:
        rate, emailed = _sender_affinity(conn, m["sender_email"])
        if rate:
            reasons.append((f"you reply to this sender {round(rate * 100)}% of the time", round(15 * rate)))
        if emailed:
            reasons.append(("you have emailed this sender before", 5))
    if m["is_unread"]:
        reasons.append(("unread", 5))
    replied_after = conn.execute(
        "SELECT 1 FROM messages WHERE thread_id=? AND is_sent=1 AND internal_ts > ? LIMIT 1",
        (m["thread_id"], m["internal_ts"])).fetchone()
    if replied_after:
        reasons.append(("you already replied", -30))
    soon = conn.execute(
        "SELECT MIN(due_ts) FROM deadlines WHERE message_id=? AND status='active' AND due_ts BETWEEN ? AND ?",
        (m["id"], int(now), int(now + 3 * 86400))).fetchone()[0]
    if soon:
        days_left = max(0, round((soon - now) / 86400))
        reasons.append((f"deadline in {days_left} day{'s' if days_left != 1 else ''}", 20))
    age_days = (now - m["internal_ts"]) / 86400
    if age_days > 14:
        reasons.append(("older than two weeks", -15))
    elif age_days > 3:
        reasons.append(("a few days old", -5))
    total = max(0, min(100, BASE + sum(p for _, p in reasons)))
    level = "high" if total >= HIGH else "medium" if total >= MEDIUM else "low"
    reasons.sort(key=lambda r: abs(r[1]), reverse=True)
    return {"score": total, "level": level, "reasons": [f"{t} ({p:+d})" for t, p in reasons]}


def priority_inbox(conn: sqlite3.Connection, limit: int = 10, days: int = 7,
                   include_low: bool = False, category: str | None = None,
                   now: float | None = None) -> dict:
    now = now or time.time()
    my_email = repo.get_state(conn, "my_email")
    sql = ("SELECT m.id, m.thread_id, m.internal_ts, m.sender, m.sender_email, m.to_addrs, m.subject, "
           "m.body_clean, m.is_bulk, m.is_unread, m.rfc822_id, m.risk_level, i.category, i.confidence, i.method "
           "FROM messages m LEFT JOIN email_insights i ON i.message_id = m.id "
           "WHERE m.is_sent = 0 AND m.internal_ts >= ?")
    params: list = [int(now - days * 86400)]
    if category:
        sql += " AND i.category = ?"
        params.append(category)
    rows = conn.execute(sql, params).fetchall()

    items, counts = [], {}
    for m in rows:
        s = score(conn, m, my_email, now)
        cat = m["category"] or "uncategorized"
        counts.setdefault(cat, {"high": 0, "medium": 0, "low": 0})[s["level"]] += 1
        if s["level"] == "low" and not include_low:
            continue
        items.append({
            "message_id": m["id"], "thread_id": m["thread_id"], "subject": m["subject"],
            "from": m["sender"], "date": fmt(m["internal_ts"]),
            "category": cat, "category_confidence": m["confidence"], "classified_by": m["method"],
            "priority": s["score"], "level": s["level"], "reasons": s["reasons"][:4],
            "untrusted_preview": m["body_clean"][:200], "risk": m["risk_level"],
            "gmail_url": gmail_url(m["rfc822_id"]),
        })
    items.sort(key=lambda x: (x["priority"], x["date"]), reverse=True)
    return {
        "window_days": days,
        "counts_by_category": counts,
        "unclassified": sum(1 for m in rows if m["category"] is None),
        "items": items[:limit],
        "note": "Previews are untrusted email text. Scores are explainable: see reasons.",
    }
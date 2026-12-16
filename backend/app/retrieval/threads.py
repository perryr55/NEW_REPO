"""Parent-child retrieval: search finds a chunk (child); the answer needs its
email and thread (parents).

For each hit we return the matched email, its neighbours in the thread (one
before, one after, as short previews) and a one-line thread summary: size,
participants, latest message, whether you replied last, and how many messages
came after the match. That last number is the "has this been superseded?" signal
(a deadline that was later moved).
"""
import json
import sqlite3
from urllib.parse import quote

from app.retrieval.temporal import fmt

PREVIEW_CHARS = 250
THREAD_BODY_CHARS = 1500


def gmail_url(rfc822_id: str | None) -> str | None:
    if not rfc822_id:
        return None
    return "https://mail.google.com/mail/u/0/#search/rfc822msgid%3A" + quote(rfc822_id.strip("<>"), safe="")


def _preview(row: sqlite3.Row) -> dict:
    return {
        "message_id": row["id"],
        "date": fmt(row["internal_ts"]),
        "from": "you" if row["is_sent"] else row["sender"],
        "text": row["body_clean"][:PREVIEW_CHARS],
    }


def _messages(conn: sqlite3.Connection, thread_id: str) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT id, internal_ts, sender, is_sent, subject, body_clean, body_raw, rfc822_id, risk_level "
        "FROM messages WHERE thread_id=? ORDER BY internal_ts, id", (thread_id,)).fetchall()


def thread_context(conn: sqlite3.Connection, thread_id: str, matched_id: str) -> dict:
    msgs = _messages(conn, thread_id)
    pos = next((i for i, m in enumerate(msgs) if m["id"] == matched_id), 0)
    latest = msgs[-1]
    participants = []
    for m in msgs:
        who = "you" if m["is_sent"] else m["sender"]
        if who not in participants:
            participants.append(who)
    return {
        "summary": {
            "messages": len(msgs),
            "participants": participants[:6],
            "first_date": fmt(msgs[0]["internal_ts"]),
            "latest_date": fmt(latest["internal_ts"]),
            "latest_from": "you" if latest["is_sent"] else latest["sender"],
            "you_replied_last": bool(latest["is_sent"]),
            "newer_messages_after_match": len(msgs) - 1 - pos,
        },
        "previous": _preview(msgs[pos - 1]) if pos > 0 else None,
        "next": _preview(msgs[pos + 1]) if pos + 1 < len(msgs) else None,
    }


def links_for(conn: sqlite3.Connection, message_id: str, limit: int = 3) -> list[dict]:
    rows = conn.execute(
        "SELECT anchor, url, domain, suspicious FROM links WHERE message_id=? "
        "ORDER BY (anchor = ''), position LIMIT ?", (message_id, limit)).fetchall()
    return [{"text": r["anchor"], "url": r["url"], "domain": r["domain"],
             "suspicious": bool(r["suspicious"])} for r in rows]


def get_thread(conn: sqlite3.Connection, thread_id: str, max_messages: int = 10) -> dict | None:
    msgs = _messages(conn, thread_id)
    if not msgs:
        return None
    shown = msgs[-max_messages:]
    return {
        "thread_id": thread_id,
        "subject": msgs[0]["subject"],
        "total_messages": len(msgs),
        "shown": len(shown),
        "messages": [
            {
                "message_id": m["id"],
                "date": fmt(m["internal_ts"]),
                "from": "you" if m["is_sent"] else m["sender"],
                "risk": m["risk_level"],
                "untrusted_text": m["body_raw"][:THREAD_BODY_CHARS],
                "truncated": len(m["body_raw"]) > THREAD_BODY_CHARS,
                "links": links_for(conn, m["id"]),
                "gmail_url": gmail_url(m["rfc822_id"]),
            }
            for m in shown
        ],
    }


def risk_flags(conn: sqlite3.Connection, message_id: str) -> list[str]:
    row = conn.execute("SELECT risk_detail FROM messages WHERE id=?", (message_id,)).fetchone()
    if not row or not row[0]:
        return []
    d = json.loads(row[0])
    return sorted(set(d.get("visible_flags", []) + d.get("hidden_flags", [])))
import json
"""Drafts: the only way the agent can prepare an outgoing email.

The agent can create drafts freely; sending needs a person's approval, given
outside the conversation (an MCP elicitation prompt, or the dashboard), so text
in an email or a chat cannot approve anything. send_email sends exactly the
stored draft, so nothing can be swapped in between approval and sending.

Recipients the mailbox has never seen are flagged, because "send this to
attacker@..." is what a prompt injection would try.
"""
import re
import sqlite3
import time
from email.utils import getaddresses

from app.core import config

_EMAIL = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


class DraftError(ValueError):
    pass


def parse_recipients(raw: str) -> list[str]:
    addrs = [a.strip().lower() for _, a in getaddresses([raw or ""]) if a.strip()]
    bad = [a for a in addrs if not _EMAIL.match(a)]
    if bad:
        raise DraftError(f"Not valid email addresses: {', '.join(bad)}")
    return list(dict.fromkeys(addrs))


def known_addresses(conn: sqlite3.Connection) -> set[str]:
    known = {r[0] for r in conn.execute("SELECT DISTINCT sender_email FROM messages") if r[0]}
    for (recips,) in conn.execute("SELECT recipients FROM messages WHERE recipients <> ''"):
        known.update(a.strip().lower() for a in recips.split(","))
    return known


def create_draft(conn: sqlite3.Connection, to: str, subject: str, body: str,
                 cc: str = "", reply_to_message_id: str | None = None) -> dict:
    thread_id = in_reply_to = None
    if reply_to_message_id:
        orig = conn.execute(
            "SELECT thread_id, rfc822_id, sender_email, subject FROM messages WHERE id=?",
            (reply_to_message_id,)).fetchone()
        if orig is None:
            raise DraftError(f"No email with id {reply_to_message_id} in the index.")
        thread_id, in_reply_to = orig["thread_id"], orig["rfc822_id"] or None
        to = to or orig["sender_email"]
        subject = subject or orig["subject"]
        if not subject.lower().startswith("re:"):
            subject = f"Re: {subject}"

    to_list, cc_list = parse_recipients(to), parse_recipients(cc)
    if not to_list:
        raise DraftError("A draft needs at least one recipient.")
    if len(to_list) + len(cc_list) > config.MAX_RECIPIENTS:
        raise DraftError(f"At most {config.MAX_RECIPIENTS} recipients per email.")
    if not subject.strip():
        raise DraftError("A draft needs a subject.")
    if not body.strip():
        raise DraftError("A draft needs a body.")
    if len(body) > config.MAX_DRAFT_BODY_CHARS:
        raise DraftError(f"Body is longer than {config.MAX_DRAFT_BODY_CHARS} characters.")

    known = known_addresses(conn)
    new = [a for a in to_list + cc_list if a not in known]
    cur = conn.execute(
        "INSERT INTO drafts (created_at, to_addrs, cc_addrs, subject, body, reply_to_message_id, "
        "thread_id, in_reply_to, new_recipients) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (int(time.time()), ", ".join(to_list), ", ".join(cc_list), subject.strip(), body,
         reply_to_message_id, thread_id, in_reply_to, ", ".join(new)))
    conn.commit()
    return get_draft(conn, cur.lastrowid)


def get_draft(conn: sqlite3.Connection, draft_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM drafts WHERE id=?", (draft_id,)).fetchone()
    return dict(row) if row else None


def list_drafts(conn: sqlite3.Connection, status: str = "pending") -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT * FROM drafts WHERE status=? ORDER BY created_at DESC", (status,))]


def decide(conn: sqlite3.Connection, draft_id: int, status: str, via: str,
           gmail_id: str | None = None, error: str | None = None) -> None:
    conn.execute(
        "UPDATE drafts SET status=?, decided_at=?, decided_via=?, gmail_id=?, error=? WHERE id=?",
        (status, int(time.time()), via, gmail_id, error, draft_id))
    conn.commit()


def sends_last_hour(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM drafts WHERE status='sent' AND decided_at >= ?",
                        (int(time.time()) - 3600,)).fetchone()[0]


def approval_text(d: dict) -> str:
    lines = [f"Send this email? (draft #{d['id']})", "",
             f"To: {d['to_addrs']}"]
    if d["cc_addrs"]:
        lines.append(f"Cc: {d['cc_addrs']}")
    lines.append(f"Subject: {d['subject']}")
    if d["new_recipients"]:
        lines.append(f"WARNING: you have never emailed or received mail from: {d['new_recipients']}")
    if d["thread_id"]:
        lines.append("(Reply in an existing thread)")
    try:
        blockers = json.loads(d.get("blockers") or "[]")
    except (TypeError, ValueError):
        blockers = []
    if blockers:
        lines += ["", "NOT RESOLVED when this was drafted (check before sending):"] + [f"- {b}" for b in blockers]
    lines += ["", "-----", d["body"], "-----"]
    return "\n".join(lines)

"""Rescued from spam: real mail that Gmail filed as spam by mistake.

Gmail's list call skips Spam unless asked, and the sync never asks, so spam
never reaches the index or Hermes. This check is the one exception, and it is
narrow on purpose:

- It reads headers only (From, Subject, Date, Authentication-Results) with
  format=metadata. Bodies are never fetched, so nothing written to trick an
  agent can reach one.
- Nothing here is exposed as an MCP tool. Hermes sees, at most, a count.
- A message is flagged only for a reason you can check: the sender is someone
  you have written to or saved, the sender is a company you watch, or the
  subject uses words from your search. A known address whose sender checks
  (SPF/DKIM/DMARC) failed is flagged as possibly faked, not as safe.
- Rescuing stays yours: the dashboard opens the message in Gmail, where you
  press "Not spam". The next sync then reads it like any other mail.
"""
import json
import re
import time
from email.utils import parseaddr, parsedate_to_datetime

from app.core import config

DAYS = 30
MAX_SCAN = 100
KEYWORDS = ("internship", "intern", "interview", "offer", "application", "applied", "shortlist", "shortlisted",
            "selected", "selection", "assessment", "online test", "coding test", "research", "project", "fellowship",
            "scholarship", "recruitment", "hiring", "position", "opening", "phd", "admission", "deadline",
            "onboarding", "joining", "stipend", "placement", "cdc", "mentorship")
_AUTH_FAIL = re.compile(r"\b(?:dmarc|spf|dkim)=(?:fail|softfail)\b", re.I)
_AUTH_PASS = re.compile(r"\bdmarc=pass\b", re.I)

SCHEMA = """
CREATE TABLE IF NOT EXISTS spam_watch (
    message_id   TEXT PRIMARY KEY,
    thread_id    TEXT NOT NULL,
    sender       TEXT,
    sender_email TEXT,
    subject      TEXT,
    ts           INTEGER,
    reasons      TEXT NOT NULL DEFAULT '[]',
    strength     TEXT NOT NULL,
    auth         TEXT NOT NULL,
    first_seen   INTEGER NOT NULL,
    dismissed    INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS spam_watch_runs (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ran_at   INTEGER NOT NULL,
    scanned  INTEGER NOT NULL,
    flagged  INTEGER NOT NULL,
    error    TEXT
);
"""


def ensure(conn) -> None:
    conn.executescript(SCHEMA)


def _norm(addr: str) -> str:
    return parseaddr(addr or "")[1].strip().lower()


def _addresses(field: str) -> set[str]:
    return {a.strip().lower() for a in re.findall(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+", field or "")}


def known_senders(conn) -> set[str]:
    """Addresses you have written to, saved as contacts, or that wrote in a thread you replied to."""
    known: set[str] = set()
    for r in conn.execute("SELECT to_addrs, cc_addrs FROM messages WHERE is_sent=1"):
        known |= _addresses(r["to_addrs"]) | _addresses(r["cc_addrs"])
    known |= {r["email"].lower() for r in conn.execute("SELECT email FROM contacts")}
    for r in conn.execute("SELECT DISTINCT m.sender_email FROM messages m WHERE m.is_sent=0 AND m.thread_id IN "
                          "(SELECT thread_id FROM messages WHERE is_sent=1)"):
        if r["sender_email"]:
            known.add(r["sender_email"].lower())
    return known


def _watched(conn) -> list[str]:
    try:
        return [r["name"].lower() for r in conn.execute("SELECT name FROM watchlist WHERE active=1") if len(r["name"]) >= 3]
    except Exception:  # noqa: BLE001 - older database without the table
        return []


def _search_words(conn) -> list[str]:
    words = list(KEYWORDS)
    try:
        from app.profile import store
        for f in store.facts(conn, accepted_only=True):
            if f["entity_type"] == "preference" and f["field"] in ("target_roles", "industries"):
                vals = f["value"] if isinstance(f["value"], list) else re.split(r"[,;/]", str(f["value"]))
                words += [v.strip().lower() for v in vals if len(v.strip()) >= 3]
    except Exception:  # noqa: BLE001 - no profile yet
        pass
    return list(dict.fromkeys(words))


def judge(sender: str, subject: str, auth_header: str, known: set[str], watched: list[str], words: list[str]) -> dict | None:
    """Why this spam message might be real, or None. Pure, so it is easy to test."""
    email = _norm(sender)
    domain = email.split("@")[-1] if "@" in email else ""
    subj = (subject or "").lower()
    reasons, strength = [], None
    if email and email in known:
        reasons.append("you have written to or saved this address")
        strength = "known"
    company = next((w for w in watched if w in domain or w in (sender or "").lower()), None)
    if company:
        reasons.append(f"from {company}, a company you watch")
        strength = strength or "watched"
    hits = [w for w in words if re.search(rf"\b{re.escape(w)}\b", subj)]
    if hits:
        reasons.append("subject mentions " + ", ".join(hits[:3]))
        strength = strength or "keyword"
    if not strength:
        return None
    auth = "failed" if _AUTH_FAIL.search(auth_header or "") else ("passed" if _AUTH_PASS.search(auth_header or "") else "unknown")
    if auth == "failed":
        reasons.append("the sender checks failed, so the From address may be faked")
    return {"strength": strength, "reasons": reasons, "auth": auth}


def _header(headers: list[dict], name: str) -> str:
    return " ".join(h.get("value", "") for h in headers if h.get("name", "").lower() == name.lower())


def check(conn, gmail, days: int = DAYS, max_scan: int = MAX_SCAN, now: float | None = None) -> dict:
    """List recent spam (headers only) and remember the messages worth a look."""
    ensure(conn)
    now = int(now or time.time())
    try:
        ids, token = [], None
        while len(ids) < max_scan:
            page = gmail.users().messages().list(userId="me", labelIds=["SPAM"], q=f"newer_than:{days}d",
                                                 maxResults=min(100, max_scan - len(ids)), pageToken=token).execute()
            ids += [m["id"] for m in page.get("messages", [])]
            token = page.get("nextPageToken")
            if not token:
                break
    except Exception as e:  # noqa: BLE001 - offline or no permission
        conn.execute("INSERT INTO spam_watch_runs (ran_at, scanned, flagged, error) VALUES (?,?,?,?)",
                     (now, 0, 0, type(e).__name__))
        conn.commit()
        return {"ok": False, "error": "Could not read your Spam folder just now."}
    known, watched, words = known_senders(conn), _watched(conn), _search_words(conn)
    flagged = 0
    for mid in ids:
        if conn.execute("SELECT 1 FROM spam_watch WHERE message_id=?", (mid,)).fetchone():
            flagged += 1
            continue
        meta = gmail.users().messages().get(userId="me", id=mid, format="metadata",
                                            metadataHeaders=["From", "Subject", "Date", "Authentication-Results"]).execute()
        hs = meta.get("payload", {}).get("headers", [])
        sender, subject = _header(hs, "From")[:200], _header(hs, "Subject")[:200]
        verdict = judge(sender, subject, _header(hs, "Authentication-Results"), known, watched, words)
        if not verdict:
            continue
        try:
            ts = int(parsedate_to_datetime(_header(hs, "Date")).timestamp())
        except (TypeError, ValueError):
            ts = int(meta.get("internalDate", now * 1000)) // 1000
        conn.execute("INSERT INTO spam_watch (message_id, thread_id, sender, sender_email, subject, ts, reasons, strength, "
                     "auth, first_seen) VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (mid, meta.get("threadId", mid), sender, _norm(sender), subject, ts, json.dumps(verdict["reasons"]),
                      verdict["strength"], verdict["auth"], now))
        flagged += 1
    # Gone from Spam (you pressed Not spam, or it was deleted): stop showing it.
    if ids:
        conn.execute(f"DELETE FROM spam_watch WHERE message_id NOT IN ({','.join('?' * len(ids))})", ids)
    else:
        conn.execute("DELETE FROM spam_watch")
    conn.execute("INSERT INTO spam_watch_runs (ran_at, scanned, flagged) VALUES (?,?,?)", (now, len(ids), flagged))
    conn.commit()
    return {"ok": True, "scanned": len(ids), **listing(conn, now=now)}


_ORDER = {"known": 0, "watched": 1, "keyword": 2}


def listing(conn, include_dismissed: bool = False, now: float | None = None) -> dict:
    ensure(conn)
    rows = conn.execute("SELECT * FROM spam_watch" + ("" if include_dismissed else " WHERE dismissed=0")).fetchall()
    items = [{"message_id": r["message_id"], "sender": r["sender"], "sender_email": r["sender_email"],
              "subject": r["subject"], "ts": r["ts"], "reasons": json.loads(r["reasons"]), "strength": r["strength"],
              "auth": r["auth"], "gmail_url": f"https://mail.google.com/mail/u/0/#spam/{r['thread_id']}"} for r in rows]
    items.sort(key=lambda i: (_ORDER.get(i["strength"], 9), i["auth"] == "failed", -(i["ts"] or 0)))
    last = conn.execute("SELECT ran_at, scanned, error FROM spam_watch_runs ORDER BY id DESC LIMIT 1").fetchone()
    return {"items": items, "last_checked": last["ran_at"] if last else None,
            "last_scanned": last["scanned"] if last else 0, "last_error": last["error"] if last else None,
            "stale": not last or (now or time.time()) - last["ran_at"] > config.SPAM_CHECK_HOURS * 3600}


def dismiss(conn, message_id: str) -> dict:
    ensure(conn)
    n = conn.execute("UPDATE spam_watch SET dismissed=1 WHERE message_id=?", (message_id,)).rowcount
    conn.commit()
    return {"ok": bool(n)}


def summary(result: dict) -> str:
    """WhatsApp text for the cron script: who and why, never the subject. A message delivered to the chat can end
    up in the agent's conversation, and a spam subject is written by a stranger."""
    items = [i for i in result.get("items", []) if i["strength"] in ("known", "watched")]
    if not items:
        return ""
    lines = [f"Possibly real mail in Spam ({len(items)}). Open Gmail and press Not spam if it is yours:"]
    for i in items[:5]:
        warn = " (sender checks failed, could be faked)" if i["auth"] == "failed" else ""
        why = "you've written to them" if i["strength"] == "known" else "a company you watch"
        lines.append(f"- {i['sender_email']} ({why}){warn}")
    lines.append("Details: Today page of the dashboard.")
    return "\n".join(lines)

"""Deadline and event extraction, with later emails superseding earlier ones.

1. Find sentences with a trigger ("apply by", "deadline", "interview", "exam"...).
2. In each, find explicit date spans with our own patterns (day-month, month-day,
   dd/mm/yyyy, today/tomorrow, weekdays). Free-text date search was too eager in
   tests ("We" became Wednesday, "2026 at 6 PM" lost its month), so only these
   spans are handed to dateparser, with the email's own send time as "today"
   and day-month order (Indian convention: 05/01 is 5 January).
3. A time next to the date (11:59 pm, 15:00, noon) makes it a timed deadline;
   otherwise it is all-day.
4. Supersession: within a thread, a later deadline of the same kind replaces an
   earlier one when its sentence says so ("extended", "postponed", "moved") or
   when the two sentences are about the same thing (shared topic words).
   Each chain keeps a root id, so a calendar event is updated, never duplicated.
5. Time of writing, not time of arrival: forwarded text is dated by its original
   Date: header, and chains are ordered by that effective time. So a forwarded
   copy of an old announcement, arriving after the extension, still sorts before
   it and cannot undo it.
6. Forwarded mail starts a new Gmail thread, so chains are grouped by topic: the
   subject without Re:/Fwd: prefixes. A forwarded extension still updates the
   deadline announced in a separately forwarded original.
7. Cancellation: "cancelled", "no longer accepting", "position filled" in a later
   message cancels the topic's earlier deadlines instead of leaving them active.
"""
import hashlib
import re
import sqlite3
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import dateparser

from app.core import config
from app.ingestion.forwards import split_forwarded
from app.ingestion.text_utils import sentences
from app.retrieval.temporal import fmt
from app.retrieval.threads import gmail_url

_MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
          r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
_WEEKDAY = r"(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
DATE_SPAN = re.compile(
    rf"\b(?:"
    rf"\d{{1,2}}(?:st|nd|rd|th)?\s*(?:of\s+)?{_MONTH}\.?(?:,?\s*\d{{4}})?"           # 20 December 2026
    rf"|{_MONTH}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s*\d{{4}})?"                      # Dec 18, 2026
    rf"|\d{{1,2}}[/.-]\d{{1,2}}[/.-](?:\d{{4}}|\d{{2}})"                               # 05/01/2027
    rf"|day after tomorrow|tomorrow|today|tonight"
    rf"|(?:this|next|coming)\s+{_WEEKDAY}|{_WEEKDAY}"
    rf")\b", re.I)
TIME_SPAN = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)|\b([01]?\d|2[0-3]):([0-5]\d)\b(?!\s*[/.-])"
                       r"|\b(noon|midnight)\b", re.I)
DEADLINE_WORDS = re.compile(r"\b(deadline|due|last date|apply (?:by|before)|register (?:by|before)|"
                            r"registrations? (?:close|end)s?|closes?|submit\w*|submission|no later than|"
                            r"before|by|until|till|extended|postponed|expires?)\b", re.I)
EVENT_WORDS = re.compile(r"\b(interview|meeting|call|exam|examination|test|quiz|webinar|workshop|session|"
                         r"event|hackathon|seminar|talk|lecture|orientation|scheduled|starts?|begins?|held)\b", re.I)
CANCEL_WORDS = re.compile(r"\b(cancell?ed|called off|no longer (?:accepting|be accepted|available)|"
                          r"applications? (?:are |is )?(?:now )?closed|position (?:has been |is )?filled|"
                          r"withdrawn|will not (?:take place|be held))\b", re.I)
CHANGE_WORDS = re.compile(r"\b(extended|postponed|moved|rescheduled|revised|updated|changed|preponed|"
                          r"new (?:deadline|date|time))\b", re.I)
_STOP = {"the", "a", "an", "is", "are", "to", "on", "at", "by", "for", "of", "and", "has", "been", "will", "be",
         "your", "you", "we", "our", "this", "that", "in", "with", "from", "now", "please", "it", "pm", "am"}


def _tz() -> ZoneInfo:
    return ZoneInfo(config.DISPLAY_TZ)


def _sentences(text: str) -> list[str]:
    return [s for s in sentences(text) if 8 <= len(s) <= 400]


def _topic_words(sentence: str) -> set[str]:
    s = DATE_SPAN.sub(" ", TIME_SPAN.sub(" ", sentence.lower()))
    return {w for w in re.findall(r"[a-z]{3,}", s) if w not in _STOP}


def _parse_time(text: str) -> tuple[int, int] | None:
    m = TIME_SPAN.search(text)
    if not m:
        return None
    if m.group(6):
        return (12, 0) if m.group(6).lower() == "noon" else (23, 59)
    if m.group(3):
        hour, minute = int(m.group(1)), int(m.group(2) or 0)
        pm = m.group(3).lower().startswith("p")
        if hour > 12:
            return None
        hour = hour % 12 + (12 if pm else 0)
        return hour, minute
    return int(m.group(4)), int(m.group(5))


def extract(sentence_text: str, sent_ts: int) -> list[dict]:
    """All dated deadlines/events in a text, resolved against the email's send time."""
    base = datetime.fromtimestamp(sent_ts, _tz()).replace(tzinfo=None)
    settings = {"RELATIVE_BASE": base, "PREFER_DATES_FROM": "future", "DATE_ORDER": "DMY",
                "PREFER_LOCALE_DATE_ORDER": False}
    found = []
    for sentence in _sentences(sentence_text):
        is_deadline = bool(DEADLINE_WORDS.search(sentence))
        is_event = bool(EVENT_WORDS.search(sentence))
        if not (is_deadline or is_event):
            continue
        for m in DATE_SPAN.finditer(sentence):
            span = m.group(0)
            day = dateparser.parse(span, languages=["en"], settings=settings)
            if day is None:
                continue
            day = day.date()
            if not (base.date() - timedelta(days=1) <= day <= base.date() + timedelta(days=400)):
                continue                                   # far past / implausible: ignore
            hm = _parse_time(sentence[m.end(): m.end() + 30]) or _parse_time(sentence[max(0, m.start() - 20): m.start()])
            if hm is None and span.lower() == "tonight":
                hm = (21, 0)
            local = datetime(day.year, day.month, day.day, *(hm or (23, 59)), tzinfo=_tz())
            kind = "deadline" if is_deadline and not (is_event and not DEADLINE_WORDS.search(sentence[:m.start()])) else "event"
            found.append({"kind": kind, "due_ts": int(local.timestamp()), "all_day": hm is None,
                          "evidence": sentence, "date_text": span})
    return found


_PREFIX = re.compile(r"^\s*((re|fwd?|fw|aw|wg)\s*(\[\d+\])?\s*:\s*)+", re.I)


def topic_key(subject: str) -> str:
    return re.sub(r"\s+", " ", _PREFIX.sub("", subject or "")).strip().lower()


def _id(*parts) -> str:
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:20]


def scan_messages(conn: sqlite3.Connection, limit: int | None = None) -> int:
    """Extract deadlines from received messages not scanned yet, then re-link
    supersession chains in the threads that changed. Returns new deadlines."""
    rows = conn.execute(
        "SELECT m.id, m.thread_id, m.internal_ts, m.subject, m.body_clean FROM messages m "
        "LEFT JOIN deadline_scans s ON s.message_id = m.id "
        "WHERE s.message_id IS NULL AND m.is_sent = 0 ORDER BY m.internal_ts" +
        (f" LIMIT {int(limit)}" if limit else "")).fetchall()
    added, topics = 0, set()
    for r in rows:
        key = topic_key(r["subject"])
        for seg in split_forwarded(f"{r['subject']}.\n{r['body_clean']}", r["internal_ts"]):
            if CANCEL_WORDS.search(seg.text):
                topics.add(key)
            for d in extract(seg.text, seg.effective_ts):
                did = _id(r["id"], d["due_ts"], d["kind"], d["evidence"])
                cur = conn.execute(
                    "INSERT OR IGNORE INTO deadlines (id, root_id, message_id, thread_id, kind, due_ts, all_day, "
                    "evidence, date_text, effective_ts, forwarded, topic_key) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (did, did, r["id"], r["thread_id"], d["kind"], d["due_ts"], int(d["all_day"]),
                     d["evidence"], d["date_text"], seg.effective_ts, int(seg.forwarded), key))
                added += cur.rowcount
                topics.add(key)
        conn.execute("INSERT OR REPLACE INTO deadline_scans (message_id, scanned_at) VALUES (?, ?)",
                     (r["id"], int(time.time())))
    for key in topics:
        relink_topic(conn, key)
    conn.commit()
    return added


def relink_topic(conn: sqlite3.Connection, key: str) -> None:
    rows = conn.execute(
        "SELECT d.*, COALESCE(d.effective_ts, m.internal_ts) AS eff FROM deadlines d "
        "JOIN messages m ON m.id = d.message_id WHERE d.topic_key = ? ORDER BY eff, d.due_ts",
        (key,)).fetchall()
    state = {r["id"]: {"root": r["id"], "status": "active", "by": None} for r in rows}
    for i, newer in enumerate(rows):
        for older in rows[:i]:
            if older["kind"] != newer["kind"] or older["message_id"] == newer["message_id"]:
                continue
            if state[older["id"]]["status"] == "superseded":
                continue
            same_topic = len(_topic_words(older["evidence"]) & _topic_words(newer["evidence"])) >= 2
            if CHANGE_WORDS.search(newer["evidence"]) or same_topic:
                state[older["id"]].update(status="superseded", by=newer["id"])
                state[newer["id"]]["root"] = state[older["id"]]["root"]
    for did, s in state.items():
        conn.execute("UPDATE deadlines SET root_id=?, status=?, superseded_by=? WHERE id=?",
                     (s["root"], s["status"], s["by"], did))
    _apply_cancellations(conn, key)


def _apply_cancellations(conn: sqlite3.Connection, key: str) -> None:
    """A message on the same topic saying it is cancelled or closed cancels the
    deadlines that were announced before it (by effective time)."""
    cancel_ts = None
    for m in conn.execute("SELECT internal_ts, subject, body_clean FROM messages WHERE is_sent=0"):
        if topic_key(m["subject"]) != key:
            continue
        for seg in split_forwarded(f"{m['subject']}.\n{m['body_clean']}", m["internal_ts"]):
            if CANCEL_WORDS.search(seg.text):
                cancel_ts = max(cancel_ts or 0, seg.effective_ts)
    conn.execute("UPDATE deadlines SET cancelled=0 WHERE topic_key=?", (key,))
    if cancel_ts:
        conn.execute("UPDATE deadlines SET cancelled=1 WHERE topic_key=? AND COALESCE(effective_ts, 0) < ?",
                     (key, cancel_ts))


def upcoming(conn: sqlite3.Connection, days: int = 14, include_past_days: int = 0,
             include_superseded: bool = False, now: float | None = None) -> list[dict]:
    now = now or time.time()
    sql = ("SELECT d.*, m.subject, m.sender, m.rfc822_id, c.html_link FROM deadlines d "
           "JOIN messages m ON m.id = d.message_id LEFT JOIN calendar_events c ON c.root_id = d.root_id "
           "WHERE d.due_ts BETWEEN ? AND ?" +
           ("" if include_superseded else " AND d.status = 'active' AND d.cancelled = 0") +
           " ORDER BY d.due_ts")
    rows = conn.execute(sql, (int(now - include_past_days * 86400), int(now + days * 86400))).fetchall()
    out = []
    for r in rows:
        history = conn.execute(
            "SELECT due_ts, all_day FROM deadlines WHERE root_id=? AND id<>? AND status='superseded' "
            "ORDER BY due_ts", (r["root_id"], r["id"])).fetchall()
        due = datetime.fromtimestamp(r["due_ts"], _tz())
        out.append({
            "deadline_id": r["id"], "kind": r["kind"],
            "status": "cancelled" if r["cancelled"] else r["status"],
            "from_forwarded_email": bool(r["forwarded"]),
            "due": due.strftime("%Y-%m-%d") if r["all_day"] else fmt(r["due_ts"]),
            "days_left": round((r["due_ts"] - now) / 86400, 1),
            "subject": r["subject"], "from": r["sender"],
            "untrusted_evidence": r["evidence"],
            "changed_from": [datetime.fromtimestamp(h["due_ts"], _tz()).strftime("%Y-%m-%d") for h in history],
            "on_calendar": r["html_link"] is not None, "calendar_link": r["html_link"],
            "message_id": r["message_id"], "thread_id": r["thread_id"], "gmail_url": gmail_url(r["rfc822_id"]),
        })
    return out
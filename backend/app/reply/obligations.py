"""Reply Desk: obligations read from the user's own mail.

Two queues: what you owe others (requests made to you, things you said you
would do) and what others owe you (things they said they would do, questions
you asked). Each obligation keeps its sentence, its message and a due time
when the sentence states one. State comes from what happened next in the
thread, never from a guess that something was done:

  open      nobody has written in the thread since
  replied   the owner wrote again in the thread (may be done; the user confirms)
  cancelled a later message withdraws it ("no longer needed", "cancelled")
  done / not_done / ignored   the user said so (overrides everything else)

Rule-based speech-act cues, not a language model: precise on common
phrasings, and Hermes can correct any item with the obligations tool."""
import hashlib
import re
import time
from datetime import datetime, timedelta
from email.utils import getaddresses
from zoneinfo import ZoneInfo

import dateparser

from app.core import config
from app.retrieval.temporal import fmt

DAY = 86400
_ASK = re.compile(r"\b(could you|can you|would you|will you|please|kindly|let (?:us|me) know|would (?:also )?like to know|"
                  r"we need you to|you(?:'re| are) requested to|request you to|share|send|confirm|submit|fill (?:in|out)|"
                  r"complete|update us|reply)\b", re.I)
_AND_ASK = re.compile(r",?\s+and\s+(?=(?:also\s+)?(?:let|confirm|send|share|tell|attach|provide|fill|submit|update)\b)", re.I)
_NOT_ASK = re.compile(r"\bplease (?:find|see|note|feel free|do not hesitate|don'?t hesitate|ignore if)\b|"
                      r"\b(?:attached|enclosed) (?:please find|is|are)\b|\bfeel free to\b", re.I)
_YOU_WILL = re.compile(r"\b(?:I(?:'ll|’ll| will| shall)|I am going to|let me)\s+(?!be\b|have\b|need\b|try\b|also\b)"
                       r"[^.?!\n]{4,140}", re.I)
_OTHER_WILL = re.compile(r"\b((?i:we)|[A-Z][a-z]+(?: [A-Z][a-z]+)?|(?i:the (?:team|committee|hr|recruiter|professor)))"
                         r"(?:'ll|’ll| will| shall)\s+(?i:get back|confirm|send|share|let you know|update|reply|revert|"
                         r"inform|follow up|review|circulate|schedule|arrange)[^.?!\n]{0,120}")
_FILE = re.compile(r"\b(cv|resume|résumé|transcript|grade ?card|marksheet|document|attach\w*|pdf|form|report|slides?|"
                   r"presentation|deck|portfolio|certificate|brochure|file|sheet|spreadsheet|excel|photos?|photographs?)\b", re.I)
# A file is only asked for when something has to reach them: "prepare a pricing sheet" is work, "share the sheet" is a file.
_HANDOVER = re.compile(r"\b(send|share|attach\w*|submit|upload|forward|provide|email|mail|fill|sign|enclose)\b", re.I)
# Times are asked for when they want a slot from you, not whenever a meeting is mentioned
# ("share the sheet before the meeting" is not a scheduling question).
_TIME = re.compile(r"\b(availability|are you (?:free|available)|when (?:can|are|would|could|will) you|time ?slots?|"
                   r"what time|which (?:time|day|slot)s?|(?:convenient|suitable|good) time|suits? you|"
                   r"(?:schedule|reschedule|book|arrange|set up|fix)\s+(?:a|an|the|your)?\s*(?:quick |short )?(?:call|meeting|chat|interview|slot|time)|"
                   r"(?:hop on|have|join|jump on) (?:a|an) (?:quick |short )?(?:call|chat|meeting))\b", re.I)
_CANCEL = re.compile(r"\b(no longer (?:required|needed|necessary)|not (?:required|needed) any ?more|cancel+ed|called off|"
                     r"please ignore|disregard|withdrawn|sent in error)\b", re.I)
_QUOTE_CUT = re.compile(r"\n\s*(?:On .{5,120}wrote:|-{2,}\s*Original Message|From: .+\nSent: )", re.I)
_DATE_SPAN = re.compile(
    r"\b(today|tonight|tomorrow|eod|end of (?:the )?day|end of (?:the )?week|next week|"
    r"(?:(?:on|by|before|this|next|coming)\s+)?(?:mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|sat(?:ur)?|sun)(?:day)?|"
    r"\d{1,2}(?:st|nd|rd|th)?\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*|"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2}(?:st|nd|rd|th)?)\b", re.I)


def _tz():
    return ZoneInfo(config.DISPLAY_TZ)


def body_of(text: str) -> str:
    """The message's own words, without the quoted earlier message."""
    return _QUOTE_CUT.split(text or "", maxsplit=1)[0][:4000]


_LIST_LINE = re.compile(r"^\s*(?:[-*•]|\d+[.)]|[a-z][.)])\s+", re.I)


def unwrap(text: str) -> str:
    """Join lines that a mail client hard-wrapped mid-sentence, so "quotations from at\nleast three vendors"
    is one sentence. Blank lines and list items still start a new sentence."""
    lines, out = (text or "").split("\n"), []
    for line in lines:
        prev = out[-1] if out else ""
        if out and prev.strip() and line.strip() and not _LIST_LINE.match(line) and not re.search(r"[.?!:;]\s*$", prev):
            out[-1] = prev.rstrip() + " " + line.strip()
        else:
            out.append(line)
    return "\n".join(out)


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.findall(r"[^.?!\n]+[.?!]?", unwrap(text)) if 8 <= len(s.strip()) <= 300]


def due_from(sentence: str, sent_ts: int) -> int | None:
    m = _DATE_SPAN.search(sentence)
    if not m:
        return None
    span = m.group(1).lower()
    base = datetime.fromtimestamp(sent_ts, _tz())
    if span in ("eod", "end of day", "end of the day", "today", "tonight"):
        d = base.replace(hour=18 if span != "tonight" else 22, minute=0, second=0)
        return int(max(d.timestamp(), sent_ts))
    if span == "tomorrow":
        return int((base + timedelta(days=1)).replace(hour=18, minute=0, second=0).timestamp())
    if span in ("next week", "end of week", "end of the week"):
        days = 7 - base.weekday() if span == "next week" else 4 - base.weekday()
        return int((base + timedelta(days=max(days, 0))).replace(hour=18, minute=0, second=0).timestamp())
    clean = re.sub(r"^(on|by|before|this|coming)\s+", "", span)
    clean = re.sub(r"^next\s+", "", clean)
    day = dateparser.parse(clean, languages=["en"], settings={"RELATIVE_BASE": base.replace(tzinfo=None),
                                                             "PREFER_DATES_FROM": "future", "DATE_ORDER": "DMY"})
    if not day or not (base.date() - timedelta(days=1) <= day.date() <= base.date() + timedelta(days=120)):
        return None
    return int(datetime(day.year, day.month, day.day, 18, 0, tzinfo=_tz()).timestamp())


def kind_of(sentence: str) -> str:
    if _FILE.search(sentence) and _HANDOVER.search(sentence):
        return "file"
    if _TIME.search(sentence):
        return "time"
    if sentence.rstrip().endswith("?"):
        return "question"
    return "action"


def _oid(message_id: str, sentence: str) -> str:
    return hashlib.sha1(f"{message_id}|{sentence}".encode()).hexdigest()[:12]


def _name(sender: str) -> str:
    return (sender or "").split("<")[0].strip().strip('"') or (sender or "")


def extract(msg) -> list[dict]:
    """Obligations stated in one message (a sqlite Row or dict)."""
    text = body_of(msg["body_clean"])
    out = []
    sent = bool(msg["is_sent"])
    parts = []
    for s in sentences(text):
        split = [x.strip() for x in _AND_ASK.split(s) if len(x.strip()) >= 8] if not sent and _ASK.search(s) else [s]
        if not sent and _NOT_ASK.search(s):
            split = [s]
        parts += [(x, s) for x in split]
    for s, whole in parts:
        if sent:
            if _YOU_WILL.search(s):
                out.append({"direction": "i_owe", "owner": "you", "said_by": "you", "how": "you promised"})
            elif (m := _OTHER_WILL.search(s)) and m.group(1).lower() not in ("i", "you"):
                out.append({"direction": "owed_to_me", "owner": m.group(1), "said_by": "you", "how": "you said they would"})
            elif s.endswith("?") and len(s) > 15:
                out.append({"direction": "owed_to_me", "owner": "them", "said_by": "you", "how": "you asked"})
            else:
                continue
        else:
            if (m := _OTHER_WILL.search(s)) and m.group(1).lower() not in ("you",):
                who = _name(msg["sender"]) if m.group(1).lower() in ("we", "i") else m.group(1)
                out.append({"direction": "owed_to_me", "owner": who, "said_by": _name(msg["sender"]), "how": "they promised"})
            elif (_ASK.search(s) or (s.endswith("?") and re.search(r"\byou(r)?\b", s, re.I))) and not _NOT_ASK.search(s):
                out.append({"direction": "i_owe", "owner": "you", "said_by": _name(msg["sender"]), "how": "they asked"})
            else:
                continue
        out[-1].update({"id": _oid(msg["id"], s), "sentence": s, "kind": kind_of(s), "message_id": msg["id"],
                        "thread_id": msg["thread_id"], "subject": msg["subject"], "ts": msg["internal_ts"],
                        "due_ts": due_from(s, msg["internal_ts"]) or due_from(whole, msg["internal_ts"])})
    return out[:6]


def _state(conn, ob: dict, later: list, overrides: dict) -> tuple[str, str | None]:
    if ob["id"] in overrides:
        o = overrides[ob["id"]]
        return o["state"], f"You said so{': ' + o['note'] if o['note'] else ''}"
    words = {w for w in re.findall(r"[a-z]{4,}", ob["sentence"].lower())}
    for m in later:
        body = body_of(m["body_clean"])
        c = _CANCEL.search(body)
        if c:
            near = body[max(0, c.start() - 160): c.end() + 160].lower()
            if len(words & set(re.findall(r"[a-z]{4,}", near))) >= 1:
                return "cancelled", body[max(0, c.start() - 80): c.end() + 60].strip()
    owner_you = ob["direction"] == "i_owe"
    for m in later:
        if bool(m["is_sent"]) == owner_you:
            if owner_you and ob["kind"] == "file":
                has_file = conn.execute("SELECT 1 FROM attachments WHERE message_id=?", (m["id"],)).fetchone()
                if not has_file:
                    return "open", "You replied, but without an attachment"
            return "replied", f"{'You' if owner_you else _name(m['sender'])} wrote again on {fmt(m['internal_ts'])}"
    return "open", None


def collect(conn, days: int = 30, now: float | None = None, include_closed: bool = False) -> dict:
    now = now or time.time()
    rows = conn.execute("SELECT id, thread_id, subject, body_clean, internal_ts, is_sent, sender, to_addrs FROM messages "
                        "WHERE internal_ts>=? AND is_bulk=0 ORDER BY internal_ts", (int(now - days * DAY),)).fetchall()
    by_thread: dict[str, list] = {}
    for r in rows:
        by_thread.setdefault(r["thread_id"], []).append(r)
    overrides = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM obligation_overrides")}
    owe, owed = [], []
    for msgs in by_thread.values():
        for i, m in enumerate(msgs):
            for ob in extract(m):
                state, why = _state(conn, ob, msgs[i + 1:], overrides)
                if not include_closed and state in ("done", "cancelled", "ignored"):
                    continue
                if not m["is_sent"] and ob["direction"] == "i_owe":
                    ob["to"] = _name(m["sender"])
                elif m["is_sent"]:
                    ob["to"] = ", ".join(n or a for n, a in getaddresses([m["to_addrs"] or ""]))[:80]
                ob.update({"state": state, "state_why": why, "when": fmt(ob["ts"]), "days_ago": int((now - ob["ts"]) // DAY),
                           "due": fmt(ob["due_ts"]) if ob["due_ts"] else None,
                           "overdue": bool(ob["due_ts"] and ob["due_ts"] < now and state == "open")})
                (owe if ob["direction"] == "i_owe" else owed).append(ob)
    key = lambda o: (o["state"] != "open", not o["overdue"], o["due_ts"] or 9e12, -o["ts"])  # noqa: E731
    return {"i_owe": sorted(owe, key=key), "owed_to_me": sorted(owed, key=key)}


def set_state(conn, obligation_id: str, state: str, note: str = "") -> dict:
    if state not in ("done", "not_done", "cancelled", "ignored", "open"):
        return {"ok": False, "error": "state is done, not_done, cancelled, ignored or open"}
    if state == "open":
        conn.execute("DELETE FROM obligation_overrides WHERE id=?", (obligation_id,))
    else:
        conn.execute("INSERT OR REPLACE INTO obligation_overrides (id, state, note, at) VALUES (?, ?, ?, ?)",
                     (obligation_id, state, (note or "")[:300], int(time.time())))
    conn.commit()
    return {"ok": True, "id": obligation_id, "state": state}

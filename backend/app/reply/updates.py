"""Later messages that change earlier ones: moved, cancelled, reopened,
revised, withdrawn. Received time, the time a statement was written (a
forward keeps its original date) and the time it takes effect differ; this
pairs each change with the earlier sentence it most likely changes, so the
user (or Hermes, with its own reading) can act on it. Dates moved within
deadlines are handled by the deadlines module already."""
import re
import time

from app.reply.obligations import DAY, body_of, sentences
from app.retrieval.temporal import fmt

CUES = [
    ("moved", re.compile(r"\b(reschedul\w+|moved to|postponed|preponed|shifted to|pushed to|instead of|changed to|new (?:time|date|venue))\b", re.I)),
    ("cancelled", re.compile(r"\b(cancel+ed|called off|no longer (?:required|needed|necessary)|not (?:required|needed) any ?more|please ignore|disregard)\b", re.I)),
    ("withdrawn", re.compile(r"\b(withdrawn|rescinded|retracted|sent in error|by mistake|erroneous(?:ly)?)\b", re.I)),
    ("revised", re.compile(r"\b(revised|updated|corrected|correction|new version|latest version|amended)\b", re.I)),
    ("mode", re.compile(r"\b(online|on-?site|in person|offline|virtual|zoom|google meet|teams)\b", re.I)),
]


def _overlap(a: str, b: str) -> int:
    wa = {w for w in re.findall(r"[a-z]{4,}", a.lower())}
    return len(wa & {w for w in re.findall(r"[a-z]{4,}", b.lower())})


def changes(conn, days: int = 30, now: float | None = None) -> list[dict]:
    now = now or time.time()
    rows = conn.execute("SELECT id, thread_id, subject, body_clean, internal_ts, sender, is_sent FROM messages "
                        "WHERE is_bulk=0 AND thread_id IN (SELECT thread_id FROM messages WHERE internal_ts>=?) "
                        "ORDER BY thread_id, internal_ts", (int(now - days * DAY),)).fetchall()
    out, by = [], {}
    for r in rows:
        by.setdefault(r["thread_id"], []).append(r)
    for msgs in by.values():
        for i, m in enumerate(msgs[1:], start=1):
            for s in sentences(body_of(m["body_clean"])):
                for kind, rx in CUES:
                    if not rx.search(s):
                        continue
                    earlier = [(_overlap(s, e), e, p) for p in msgs[:i] for e in sentences(body_of(p["body_clean"]))]
                    score, before, prev = max(earlier, key=lambda x: x[0], default=(0, None, None))
                    if kind == "mode" and score < 2:
                        continue
                    if kind == "revised" and not re.search(r"\b(cv|resume|schedule|agenda|brochure|document|version|time|date|venue)\b", s, re.I):
                        continue
                    out.append({"thread_id": m["thread_id"], "subject": m["subject"], "kind": kind,
                                "now_says": s, "earlier": before if score >= 1 else None,
                                "earlier_date": fmt(prev["internal_ts"]) if prev is not None and score >= 1 else None,
                                "date": fmt(m["internal_ts"]), "from": "you" if m["is_sent"] else (m["sender"] or "").split("<")[0].strip(),
                                "message_id": m["id"]})
                    break
    return sorted(out, key=lambda c: c["date"], reverse=True)[:30]

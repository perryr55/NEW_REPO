"""When to follow up, learned from how fast each person usually answers you.

For every email you sent that got an answer, the delay is measured. A
person's typical delay is their median (in log-hours), pulled towards
everyone's median when they have few replies (empirical-Bayes shrinkage:
estimate = (n * their_mean + k * global_mean) / (n + k)). A thread is "due"
once it has waited past twice that typical delay in working days, or the day
after a date your own email named. After two unanswered follow-ups the
thread rests: no more nudges."""
import math
import re
import statistics
import time
from datetime import datetime, timedelta
from email.utils import getaddresses
from zoneinfo import ZoneInfo

from app.core import config
from app.reply.obligations import DAY, body_of, due_from
from app.retrieval.temporal import fmt

SHRINK_K = 3                 # how many replies' worth of weight the global prior gets
DEFAULT_HOURS = 48.0         # prior when there is no history at all
_ASKS = re.compile(r"\?|\b(please|could you|can you|let me know|would you|kindly|confirm|update me)\b", re.I)


def _addrs(s: str) -> set[str]:
    return {a.lower() for _, a in getaddresses([s or ""]) if "@" in a}


def delays(conn, since_days: int = 365) -> dict[str, list[float]]:
    """email -> hours they took to answer you, from your own threads."""
    out: dict[str, list[float]] = {}
    rows = conn.execute("SELECT thread_id, internal_ts, is_sent, sender_email, to_addrs FROM messages WHERE internal_ts>=? "
                        "AND is_bulk=0 ORDER BY thread_id, internal_ts", (int(time.time() - since_days * DAY),)).fetchall()
    pending: dict[str, tuple[int, set]] = {}
    for r in rows:
        t = r["thread_id"]
        if r["is_sent"]:
            pending[t] = (r["internal_ts"], _addrs(r["to_addrs"]))
        elif t in pending and (r["sender_email"] or "").lower() in pending[t][1]:
            hours = max(0.1, (r["internal_ts"] - pending[t][0]) / 3600)
            out.setdefault(r["sender_email"].lower(), []).append(hours)
            del pending[t]
    return out


def typical(hours_by_person: dict[str, list[float]]) -> tuple[float, dict[str, dict]]:
    all_logs = [math.log(h) for hs in hours_by_person.values() for h in hs]
    mu0 = statistics.median(all_logs) if all_logs else math.log(DEFAULT_HOURS)
    est = {}
    for who, hs in hours_by_person.items():
        logs = [math.log(h) for h in hs]
        shrunk = (len(logs) * statistics.fmean(logs) + SHRINK_K * mu0) / (len(logs) + SHRINK_K)
        q = statistics.quantiles(hs, n=4) if len(hs) >= 4 else None
        est[who] = {"replies": len(hs), "typical_hours": round(math.exp(shrunk), 1),
                    "iqr_hours": [round(q[0], 1), round(q[2], 1)] if q else None}
    return math.exp(mu0), est


def add_working_hours(ts: float, hours: float) -> float:
    tz = ZoneInfo(config.DISPLAY_TZ)
    d = datetime.fromtimestamp(ts, tz)
    left = hours
    while left > 0:
        step = min(left, 24.0)
        d += timedelta(hours=step)
        if d.weekday() < 5:
            left -= step
    return d.timestamp()


def followups(conn, now: float | None = None, days: int = 30) -> dict:
    now = now or time.time()
    prior, est = typical(delays(conn))
    out = []
    threads = conn.execute(
        "SELECT m.* FROM messages m JOIN (SELECT thread_id, MAX(internal_ts) AS ts FROM messages WHERE is_bulk=0 GROUP BY thread_id) l "
        "ON l.thread_id=m.thread_id AND l.ts=m.internal_ts WHERE m.is_sent=1 AND m.internal_ts>=?", (int(now - days * DAY),)).fetchall()
    for m in threads:
        body = body_of(m["body_clean"])
        if not _ASKS.search(body):
            continue
        tos = _addrs(m["to_addrs"])
        who = next(iter(tos), "")
        e = est.get(who)
        typical_h = e["typical_hours"] if e else round(prior, 1)
        unanswered = 0
        for r in conn.execute("SELECT is_sent FROM messages WHERE thread_id=? ORDER BY internal_ts DESC", (m["thread_id"],)):
            if not r["is_sent"]:
                break
            unanswered += 1
        named = None
        for s in re.findall(r"[^.?!\n]+[.?!]?", body):
            named = named or due_from(s, m["internal_ts"])
        due = add_working_hours(m["internal_ts"], max(24.0, min(2 * typical_h, 14 * 24)))
        if named:
            due = min(due, named + DAY)
        waited = (now - m["internal_ts"]) / 3600
        status = "rest" if unanswered >= 3 else "due" if now >= due else "not_yet"
        why = (f"{e['replies']} earlier replies from them, usually within {typical_h:g} h" if e else
               f"No history with them; everyone's typical reply is {typical_h:g} h")
        if named:
            why += f"; your email named {fmt(named)[:10]}"
        if status == "rest":
            why = f"{unanswered - 1} follow-ups already unanswered: let the thread rest"
        out.append({"thread_id": m["thread_id"], "message_id": m["id"], "subject": m["subject"], "to": m["to_addrs"],
                    "sent": fmt(m["internal_ts"]), "waited_hours": round(waited, 1), "typical_hours": typical_h,
                    "follow_up_at": fmt(int(due)), "status": status, "follow_ups_sent": max(0, unanswered - 1), "why": why})
    order = {"due": 0, "not_yet": 1, "rest": 2}
    return {"items": sorted(out, key=lambda x: (order[x["status"]], -x["waited_hours"])),
            "people": dict(sorted(est.items(), key=lambda kv: -kv[1]["replies"])[:20]), "prior_hours": round(prior, 1)}

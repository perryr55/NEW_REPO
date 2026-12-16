"""Time handling for retrieval.

- Date filters: after / before, as YYYY-MM-DD in the display time zone.
- Recency: only when the query asks for it ("latest", "updated", "this week"...),
  a mild boost that halves every 30 days. Most questions ("the Goldman JD") should
  not prefer new mail, so recency is off unless the words ask for it.
- Within a thread, the newest message may supersede the one that matched (a
  deadline moved). threads.py reports how many messages came after the match.
"""
import math
import re
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo

from app.core import config

HALF_LIFE_DAYS = 30
MAX_BOOST = 0.3
_RECENCY_WORDS = re.compile(
    r"\b(latest|recent|recently|newest|new|current|currently|updated|update|now|today|"
    r"yesterday|this (week|month)|last (week|few days)|still|changed|moved|postponed|extended)\b", re.I)


def _tz() -> ZoneInfo:
    return ZoneInfo(config.DISPLAY_TZ)


def day_start(day: str) -> int:
    d = datetime.strptime(day, "%Y-%m-%d").date()
    return int(datetime.combine(d, dtime.min, _tz()).timestamp())


def day_end(day: str) -> int:
    d = datetime.strptime(day, "%Y-%m-%d").date()
    return int(datetime.combine(d, dtime.max, _tz()).timestamp())


def fmt(ts: int) -> str:
    return datetime.fromtimestamp(ts, _tz()).strftime("%Y-%m-%d %H:%M %Z")


def wants_recent(query: str) -> bool:
    return bool(_RECENCY_WORDS.search(query))


def recency_boost(ts: int, now: float) -> float:
    """Multiplier in [1, 1 + MAX_BOOST]: 1.3 for today, 1.15 at 30 days, ~1 after a year."""
    age_days = max(0.0, (now - ts) / 86400)
    return 1.0 + MAX_BOOST * math.pow(0.5, age_days / HALF_LIFE_DAYS)
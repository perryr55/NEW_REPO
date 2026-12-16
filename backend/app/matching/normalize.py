"""Shared normalisers for matching: degrees, date windows, money, years of study.

Used on both sides (posting and profile) so that "B.Tech", "BE" and "Bachelor
of Technology", or "B.Com (Hons)" and "Bachelor of Commerce", compare equal.
Fields of study are in fields.py (ISCED-F); professional qualifications in
qualifications.py. An unrecognised value makes a criterion "unknown", never a guess.
"""
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from app.core import config

# Degree names as Indian universities write them (UGC nomenclature), with level
# and length. years=None where the same name runs 3 or 4 years (BA, B.Sc, B.Com
# under NEP 2020): the user is asked instead of assumed. "joint" degrees count
# as each of their parts. field: the default field when the CV names no major.
DEGREES = [  # (canonical, level, years, joint, field, aliases) - longest aliases are tried first
    ("dual", "dual", 5, ("btech", "mtech"), None,
     ["dual degree", "integrated m.tech", "integrated mtech", "idd", "integrated dual degree"]),
    ("integrated_msc", "dual", 5, ("bsc", "msc"), None, ["integrated m.sc", "integrated msc", "int. m.sc", "5-year m.sc"]),
    ("integrated_ma", "dual", 5, ("ba", "ma"), None, ["integrated m.a", "integrated ma"]),
    ("integrated_mba", "dual", 5, ("bba", "mba"), "041", ["integrated mba", "ipm", "integrated programme in management"]),
    ("ba_llb", "dual", 5, ("ba", "llb"), "0421", ["ba llb", "b.a. llb", "b.a. ll.b", "ba ll.b"]),
    ("bba_llb", "dual", 5, ("bba", "llb"), "0421", ["bba llb", "b.b.a. llb", "bba ll.b"]),
    ("bcom_llb", "dual", 5, ("bcom", "llb"), "0421", ["b.com llb", "bcom llb"]),
    ("btech", "ug", 4, (), None, ["b.tech", "btech", "b. tech", "bachelor of technology", "b.e.", "bachelor of engineering", "BE"]),
    ("barch", "ug", 5, (), "0731", ["b.arch", "barch", "bachelor of architecture"]),
    ("bpharm", "ug", 4, (), "0916", ["b.pharm", "bpharm", "bachelor of pharmacy"]),
    ("mbbs", "ug", 5, (), "0912", ["mbbs"]),
    ("bds", "ug", 5, (), "0911", ["bds"]),
    ("bdes", "ug", 4, (), "0212", ["b.des", "bdes", "bachelor of design"]),
    ("bfa", "ug", 4, (), "0213", ["bfa", "b.f.a", "bachelor of fine arts"]),
    ("bstat", "ug", 3, (), "0542", ["b.stat", "bstat", "b. stat"]),
    ("bmath", "ug", 3, (), "0541", ["b.math", "bmath"]),
    ("bsc", "ug", None, (), None, ["b.sc", "bsc", "b. sc", "b.s.", "bs", "bachelor of science"]),
    ("bcom", "ug", None, (), "041", ["b.com", "bcom", "b. com", "bachelor of commerce"]),
    ("ba", "ug", None, (), None, ["b.a.", "b.a", "bachelor of arts", "BA"]),
    ("bba", "ug", None, (), "041", ["bba", "b.b.a", "bachelor of business administration"]),
    ("bms", "ug", None, (), "041", ["bms", "b.m.s", "bachelor of management studies"]),
    ("baf", "ug", 3, (), "0411", ["baf", "b.a.f", "bachelor of accounting and finance"]),
    ("bbi", "ug", 3, (), "0412", ["bbi", "bachelor of banking and insurance"]),
    ("bca", "ug", None, (), "0613", ["bca", "b.c.a", "bachelor of computer applications"]),
    ("bvoc", "ug", 3, (), None, ["b.voc", "bvoc", "bachelor of vocation"]),
    ("bhm", "ug", 4, (), "1013", ["bhm", "bhmct", "bachelor of hotel management"]),
    ("llb", "ug", 3, (), "0421", ["ll.b", "llb", "bachelor of laws"]),
    ("bed", "ug", 2, (), "011", ["b.ed", "bachelor of education"]),
    ("mtech", "pg", 2, (), None, ["m.tech", "mtech", "m. tech", "master of technology", "m.e.", "ms by research", "m.s. by research"]),
    ("msc", "pg", 2, (), None, ["m.sc", "msc", "m. sc", "master of science", "m.s."]),
    ("mstat", "pg", 2, (), "0542", ["m.stat", "mstat"]),
    ("mcom", "pg", 2, (), "041", ["m.com", "mcom", "master of commerce"]),
    ("ma", "pg", 2, (), None, ["m.a.", "m.a", "master of arts", "MA"]),
    ("mba", "pg", 2, (), "041", ["mba", "pgdm", "pgp", "pgdbm", "master of business administration"]),
    ("mca", "pg", 2, (), "0613", ["mca", "m.c.a", "master of computer applications"]),
    ("mdes", "pg", 2, (), "0212", ["m.des", "mdes", "master of design"]),
    ("mpharm", "pg", 2, (), "0916", ["m.pharm", "mpharm"]),
    ("llm", "pg", None, (), "0421", ["ll.m", "llm", "master of laws"]),
    ("march", "pg", 2, (), "0731", ["m.arch"]),
    ("mphil", "pg", None, (), None, ["m.phil", "mphil"]),
    ("phd", "phd", None, (), None, ["ph.d", "phd", "doctoral", "doctorate"]),
    ("ug_any", "ug", None, (), None, ["undergraduate", "undergraduates", "bachelor's", "bachelors", "ug students", "ug"]),
    ("pg_any", "pg", None, (), None, ["postgraduate", "postgraduates", "post-graduate", "master's", "masters", "pg students", "pg"]),
]
CASE_SENSITIVE_DEGREES = {"BE", "BA", "MA"}
_DEG = {d[0]: d for d in DEGREES}

MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_RANGE = re.compile(rf"\b{_MONTH}\s*(\d{{4}})?\s*(?:-|–|to|till|until|through)\s*{_MONTH}\s*(\d{{4}})?", re.I)
_SEASON = re.compile(r"\b(summer|winter)\b(?:\s*(?:internship\s*)?(\d{4}))?", re.I)
_START = re.compile(rf"\b(?:starting|start(?:s|ing)? (?:in|from)|from|joining (?:in|from)?)\s*{_MONTH}\s*(\d{{4}})?", re.I)
SUMMER, WINTER = (5, 7), (12, 1)


def _tz():
    return ZoneInfo(config.DISPLAY_TZ)


def _alias_scan(text: str, table: list[tuple[str, list[str]]], case_sensitive=frozenset()) -> list[str]:
    found, taken = [], []
    pairs = sorted(((a, key) for key, aliases in table for a in aliases), key=lambda x: -len(x[0]))
    for alias, key in pairs:
        flags = 0 if alias in case_sensitive else re.I
        for m in re.finditer(rf"(?<![\w&.]){re.escape(alias)}(?![\w&])", text, flags):
            if any(m.start() < y and x < m.end() for x, y in taken):
                continue
            taken.append(m.span())
            if key not in found:
                found.append(key)
    return found


def degrees_in(text: str) -> list[str]:
    return _alias_scan(text, [(d[0], d[5]) for d in DEGREES], CASE_SENSITIVE_DEGREES)


def degree_info(key: str) -> dict:
    d = _DEG.get(key)
    if not d:
        return {"degree": key, "class": None, "years": None, "joint": (), "field": None}
    return {"degree": d[0], "class": d[1], "years": d[2], "joint": d[3], "field": d[4]}


def canonical_degree(text: str | None) -> dict | None:
    found = degrees_in(text or "")
    return degree_info(found[0]) if found else None


def degree_meets(mine: dict, wanted: list[str]) -> bool:
    """A posting's degree list against the user's degree. Joint degrees count as
    each part (Dual Degree meets B.Tech or M.Tech); "UG"/"PG" match by level."""
    names = {mine["degree"], *mine.get("joint", ())}
    levels = {mine["class"]} | ({"ug", "pg"} if mine["class"] == "dual" else set())
    return bool(names & set(wanted)) or ("ug_any" in wanted and "ug" in levels) or ("pg_any" in wanted and "pg" in levels)


def _ym(month: str, year: str | None, ref: datetime) -> tuple[int, int]:
    m = MONTHS[month[:3].lower()]
    if year:
        return int(year), m
    return (ref.year if m >= ref.month - 1 else ref.year + 1), m


def window(text: str | None, ref_ts: float | None = None) -> dict | None:
    """A date window like "May-July 2027", "summer 2027" or "starting June", as
    {"start": "YYYY-MM", "end": "YYYY-MM" or None, "text": ...}."""
    if not text:
        return None
    ref = datetime.fromtimestamp(ref_ts or datetime.now().timestamp(), _tz())
    m = _RANGE.search(text)
    if m:
        y2 = m.group(4) or m.group(2)
        end = _ym(m.group(3), y2, ref)
        start_year = m.group(2) or (str(end[0] - 1) if MONTHS[m.group(1)[:3].lower()] > end[1] else str(end[0]))
        start = _ym(m.group(1), start_year, ref)
        return {"start": f"{start[0]}-{start[1]:02d}", "end": f"{end[0]}-{end[1]:02d}", "text": m.group(0)}
    m = _SEASON.search(text)
    if m:
        a, b = SUMMER if m.group(1).lower() == "summer" else WINTER
        year = int(m.group(2)) if m.group(2) else (ref.year if ref.month <= a else ref.year + 1)
        end_year = year + 1 if b < a else year
        return {"start": f"{year}-{a:02d}", "end": f"{end_year}-{b:02d}", "text": m.group(0)}
    m = _START.search(text)
    if m:
        y, mo = _ym(m.group(1), m.group(2), ref)
        return {"start": f"{y}-{mo:02d}", "end": None, "text": m.group(0)}
    return None


def months_between(start: str, end: str) -> int:
    (y1, m1), (y2, m2) = map(int, start.split("-")), map(int, end.split("-"))
    return (y2 - y1) * 12 + (m2 - m1) + 1


def duration_months(text: str | None) -> float | None:
    if not text:
        return None
    m = re.search(r"(\d{1,2})\s*(?:-|–|to)?\s*(\d{1,2})?\s*(weeks?|months?)", text, re.I)
    if not m:
        return None
    n = float(m.group(2) or m.group(1))
    return round(n / 4.33, 1) if m.group(3).lower().startswith("week") else n


_AMOUNT = re.compile(r"(₹|rs\.?|inr|\$|usd)?\s?(\d[\d,]*(?:\.\d+)?)\s*(k|lakhs?|l|lpa)?\b", re.I)


def monthly_inr(stipend_text: str) -> float | None:
    """Monthly amount in rupees, or None if the currency is not rupees or unclear."""
    m = _AMOUNT.search(stipend_text)
    if not m:
        return None
    cur = (m.group(1) or "").lower()
    if cur in ("$", "usd"):
        return None
    amount = float(m.group(2).replace(",", ""))
    mult = (m.group(3) or "").lower()
    low = stipend_text.lower()
    if mult == "k":
        amount *= 1000
    elif mult.startswith("l"):
        amount *= 100000
    if mult == "lpa" or re.search(r"per annum|/\s*annum|a year|per year|/\s*year|\blpa\b", low):
        return round(amount / 12)
    if re.search(r"per week|/\s*week|a week", low):
        return round(amount * 4.33)
    return round(amount)


def stipend_class(applies_to: str | None) -> str | None:
    if not applies_to:
        return None
    found = canonical_degree(applies_to)
    if found and found["class"]:
        return found["class"]
    a = applies_to.lower()
    if re.search(r"ph\.?d", a):
        return "phd"
    if re.search(r"post|\bpg\b|master", a):
        return "pg"
    if re.search(r"under|\bug\b|bachelor", a):
        return "ug"
    return None


def study_year_now(grad_year: int, programme_years: int, at_ts: float) -> int:
    """Year of study at a moment (Indian academic year starts in July)."""
    d = datetime.fromtimestamp(at_ts, _tz())
    ay_end = d.year + 1 if d.month >= 7 else d.year
    return programme_years - (grad_year - ay_end)


_ORDINAL = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4,
            "fifth": 5, "5th": 5}


def study_year_phrase(phrase: str, programme_years: int) -> int | None:
    """"pre-final" / "final" / "3rd" year, or "sem6" (6th semester = year 3)."""
    p = phrase.lower().replace("-", "").replace(" ", "")
    if p.startswith("sem"):
        return (int(p[3:]) + 1) // 2
    if p in ("prefinal", "penultimate"):
        return programme_years - 1
    if p == "final":
        return programme_years
    return _ORDINAL.get(p)
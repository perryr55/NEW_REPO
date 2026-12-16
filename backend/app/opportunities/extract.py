"""Opportunity extraction: what kind of message, which postings, which fields.

Every field is returned with the sentence it came from, or left out: an
unknown is better than a guess. Values that depend on who you are (a stipend for
undergraduates and a different one for postgraduates) are kept with their
qualifier instead of being collapsed into one number.
"""
import re

from app.ingestion.text_utils import sentences
from app.opportunities import lexicon as LX
from app.matching import fields as F
from app.matching import qualifications as Q
from app.matching.normalize import degrees_in, window
from app.opportunities.sources import canonical_url, job_key
from app.skills.link import scan_all
from app.skills.taxonomy import label

KIND_PATTERNS = [
    ("not_opportunity", re.compile(r"\b(stipend|salary|payment|reimbursement)\b.{0,30}\b(credited|processed|paid|disbursed)\b|"
                                   r"\bpayslip\b", re.I)),
    ("closed", re.compile(r"\b(no longer (?:accepting|be accepted|available)|applications? (?:are |is )?(?:now )?closed|"
                          r"position (?:has been |is )?filled|recruitment (?:has been |is )?cancell?ed|"
                          r"(?:drive|opening|internship) (?:has been |is )?cancell?ed|withdrawn)\b", re.I)),
    ("offer", re.compile(r"\b(offer letter|pleased to offer|we are delighted to offer|you have been selected for the)\b", re.I)),
    ("rejected", re.compile(r"\b(regret to inform|not (?:been )?(?:selected|shortlisted)|unable to move forward|"
                            r"will not be moving forward|decided to proceed with other)\b", re.I)),
    ("shortlisted", re.compile(r"\b(you have been shortlisted|shortlisted for|selected for (?:the )?(?:interview|next round)|"
                               r"invite you (?:for|to) (?:an |the )?interview)\b", re.I)),
    ("applied", re.compile(r"\b(thank you for applying|application (?:has been )?(?:received|submitted)|"
                           r"we (?:have )?received your application)\b", re.I)),
    ("reopened", re.compile(r"\b(re-?opened|applications? (?:are )?open again)\b", re.I)),
]
POSTING = re.compile(rf"\b(hiring|we are looking for|applications? (?:are )?(?:now )?open|apply (?:now|by|before|here|at)|"
                     rf"invit\w+ [\w\s-]{{0,40}}(?:to apply|applications|researchers|students|interns)|"
                     rf"join (?:her|his|our|the|my) (?:lab|team|group)|"
                     rf"invit\w+ applications|call for applications|opening for|opportunit\w+|stipend|"
                     rf"{LX.ROLE_WORDS})\b", re.I)

_STIPEND = re.compile(
    r"(?P<cur>₹|rs\.?|inr|\$|usd)\s?(?P<amt>\d[\d,]*(?:\.\d+)?)\s*(?P<mult>k|lakh|lakhs|l)?\b"
    r"(?:\s*(?P<per>(?:per|/|a)\s*(?:month|mo|annum|year|week)|monthly|pm\b|lpa))?"
    r"|(?P<amt2>\d+(?:\.\d+)?)\s*(?P<lpa>lpa|lakhs? per annum)", re.I)
_QUALIFIER = re.compile(r"\b(undergraduates?|ug|b\.?\s?tech|bachelor'?s?|postgraduates?|pg|m\.?\s?tech|master'?s?|"
                        r"ms|mba|ph\.?d|dual degree|integrated|b\.?\s?com|bba|bms|b\.?\s?sc|b\.?a\.?|bca|mca|m\.?\s?com|"
                        r"m\.?\s?sc|m\.?a\.?)\b", re.I)
_DURATION = re.compile(r"\b(\d{1,2})\s*(?:-|–|to)?\s*(\d{1,2})?\s*(weeks?|months?)\b", re.I)
_ELIG = re.compile(r"\b(eligib\w*|open to|batch|graduat\w*|year students|cgpa|gpa|cpi|pursuing|branch\w*|stream|discipline|"
                   r"b\.?\s?tech|m\.?\s?tech|dual degree|undergraduates?|postgraduates?|students|candidates|applicants|"
                   r"freshers?|experience|backlogs?|marks|aggregate|percent(?:age)?|10th|12th|class (?:x|xii)|"
                   r"qualified|cleared|semester|pass[\s-]?outs?|degree)\b|%", re.I)
_GRAD_CONTEXT = re.compile(r"\b(batch|graduat\w*|pass(?:ing)?[\s-]?outs?|class of)\b", re.I)
_YEAR = re.compile(r"\b(20[2-3]\d)\b")
_GRAD_EARLIER = re.compile(r"\b20[2-3]\d\s*(?:or|and|&)\s*(?:earlier|before|prior)\b", re.I)
_GRAD_LATER = re.compile(r"\b20[2-3]\d\s*(?:(?:or|and|&)\s*(?:later|after|beyond)|onwards)\b", re.I)
_ORD = r"(?:pre-?final|penultimate|final|first|1st|2nd|second|3rd|third|4th|fourth|5th|fifth)"
_STUDY_YEAR = re.compile(rf"\b({_ORD}(?:\s*(?:,|or|and|/|&)\s*{_ORD})*)[\s-]years?\b", re.I)
_SEMESTER = re.compile(r"\b([1-9]|10)(?:st|nd|rd|th)[\s-]sem(?:ester)?\b", re.I)
_CGPA = re.compile(r"\b(?:cgpa|gpa|cpi)\D{0,15}?(\d(?:\.\d{1,2})?)(?:\s*(?:/|out of)\s*(10|4)\b)?", re.I)
_PERCENT = re.compile(r"(\d{2}(?:\.\d{1,2})?)\s?(?:%|percent\b)", re.I)
_MARKS_CONTEXT = re.compile(r"\b(marks|aggregate|throughout|academics?|10th|12th|class (?:x|xii)\b|ssc|hsc|graduation|"
                            r"cgpa|gpa|score|percentage)\b|%\s*(?:and|or) above", re.I)
_SCOPES = [("throughout", re.compile(r"\b(throughout|all (?:academics|exams|levels)|in all)\b", re.I)),
           ("10th", re.compile(r"\b(10th|class x\b|ssc|secondary school)", re.I)),
           ("12th", re.compile(r"\b(12th|class xii|hsc|higher secondary)", re.I)),
           ("graduation", re.compile(r"\b(graduation|ug|aggregate|degree|cgpa|gpa|current)\b", re.I))]
_BACKLOG_NONE = re.compile(r"\bno (?:active |current |standing |live |pending )?(?:backlogs?|arrears|kts?)\b", re.I)
_BACKLOG_MAX = re.compile(r"\b(?:maximum|max\.?|not more than|up to|upto|at most)\s*(\d)\s*(?:active )?(?:backlogs?|arrears)", re.I)
_EXPERIENCE = re.compile(r"\b(\d{1,2}(?:\.\d)?)\s*\+?\s*(?:-|–|to)?\s*(\d{1,2})?\s*\+?\s*years?['’]?\s*(?:of\s+)?"
                         r"(?:relevant\s+|work\s+|professional\s+|industry\s+|full[\s-]time\s+)*(?:work\s+)?experience", re.I)
_FRESHERS = re.compile(r"\bfreshers?\b|\bfresh graduates?\b|\bno (?:prior )?experience (?:is )?(?:required|needed)\b", re.I)
_NEEDS_STUDENT = re.compile(r"\b(currently (?:pursuing|enrolled|studying)|must be (?:a )?(?:current(?:ly)? )?(?:enrolled )?students?|"
                            r"enrolled in an? (?:full[\s-]time )?(?:degree|programme|program|course))\b", re.I)
_NEEDS_GRADUATE = re.compile(r"\b(graduates? only|(?:must have|should have|who have) completed (?:their|your|a|the) "
                             r"(?:degree|graduation)|already graduated|pass[\s-]?outs?)\b", re.I)
_QUAL_CONTEXT = re.compile(r"\b(cleared|passed|qualified|pursuing|candidates?|level|inter(?:mediate)?|final|foundation|"
                           r"preferred|required|must|students|aspirants|certifi\w+|chartered|charterholders?|"
                           r"registered|eligib\w*|open to|plus|executive|professional|part)\b", re.I)
_ROLE = re.compile(rf"\b((?:[A-Z][\w&/+.-]*\s){{0,5}}{LX.ROLE_WORDS})\b", re.I)
_ORG_AFTER = re.compile(r"\b(?:at|with|join|from)\s+((?:[A-Z][\w&.'-]*\s?){1,4})")
_SUBJECT_NOISE = re.compile(r"^\s*((re|fwd?|fw)\s*:\s*)+|\b(invitation|hiring|apply now|urgent|reminder|"
                            r"applications? open|last date|opportunity)\b\s*[:|–-]?\s*", re.I)


def message_kind(text: str) -> str | None:
    """posting / closed / applied / shortlisted / rejected / offer / reopened /
    not_opportunity, or None if nothing opportunity-like is said."""
    for kind, rx in KIND_PATTERNS:
        if rx.search(text):
            return kind
    return "posting" if POSTING.search(text) else None


def stipends(text: str) -> list[dict]:
    out = []
    for sent in sentences(text):
        clauses = re.split(r";|,(?!\d)|\bwhile\b|\bwhereas\b", sent, flags=re.I)
        for clause in clauses:
            for m in _STIPEND.finditer(clause):
                q = _QUALIFIER.search(clause)
                out.append({"text": m.group(0).strip(), "applies_to": q.group(0).lower() if q else None,
                            "evidence": sent})
    return out


_REQUIRED = re.compile(r"\b(must|required|requirements?|mandatory|essential|need to have|should have|"
                       r"proficien\w+|strong (?:knowledge|skills?|background)|expertise)\b", re.I)
_DESIRABLE = re.compile(r"\b(preferred|a plus|plus point|bonus|good to have|nice to have|desirable|advantage|"
                        r"ideally|familiarity)\b", re.I)


def requirements(text: str, conn=None, ignore: tuple = ()) -> list[dict]:
    """Skills a posting asks for, linked with the same vocabulary as CVs, each with
    how strongly it is asked for (required / desirable / mentioned) and its sentence.
    `ignore` blanks out names such as the organisation ("Beta AI" is not the skill AI)
    for scanning only; the sentence is kept as written."""
    names = [n for n in ignore if n and len(n) >= 3]
    out = {}
    rank = {"required": 3, "desirable": 2, "mentioned": 1}
    for sent in sentences(text):
        masked = sent
        for name in names:
            masked = re.sub(re.escape(name), lambda m: " " * len(m.group(0)), masked, flags=re.I)
        strength = "desirable" if _DESIRABLE.search(sent) else "required" if _REQUIRED.search(sent) else "mentioned"
        for m in scan_all(masked, conn):
            prev = out.get(m["skill_id"])
            if prev is None or rank[strength] > rank[prev["strength"]]:
                out[m["skill_id"]] = {"skill_id": m["skill_id"], "label": label(conn, m["skill_id"]),
                                      "as_written": sent[m["start"]:m["end"]], "strength": strength,
                                      "evidence": sent[:300]}
    return list(out.values())


def skills(text: str, conn=None, ignore: tuple = ()) -> list[str]:
    """Concept ids of the skills mentioned (used for entity resolution)."""
    return sorted({r["skill_id"] for r in requirements(text, conn, ignore)})

def location(text: str) -> dict | None:
    low = text.lower()
    remote = bool(re.search(r"\b(remote|work from home|wfh)\b", low))
    hybrid = bool(re.search(r"\bhybrid\b", low))
    cities = []
    for c in LX.CITIES:
        if re.search(rf"\b{re.escape(c)}\b", low):
            canon = LX.CITY_ALIASES.get(c, c)
            if canon not in cities:
                cities.append(canon)
    if not cities and not remote and not hybrid:
        return None
    return {"cities": cities, "remote": remote, "hybrid": hybrid}


def _marks(sents: list[str]) -> list[dict]:
    out = []
    for s in sents:
        if not _MARKS_CONTEXT.search(s):
            continue
        for clause in re.split(r";|\.\s", s):
            for m in _PERCENT.finditer(clause):
                value = float(m.group(1))
                if not 33 <= value <= 100:
                    continue
                scopes = [name for name, rx in _SCOPES if rx.search(clause)] or ["graduation"]
                if "throughout" in scopes:
                    scopes = ["10th", "12th", "graduation"]
                for sc in scopes:
                    if not any(x["scope"] == sc for x in out):
                        out.append({"scope": sc, "min_percent": value})
    return out


def qualifications(text: str) -> list[dict]:
    """Professional qualifications a posting asks for. All mentions in one
    sentence form one any-of group ("CA Inter or CFA Level I cleared"); a group
    in a "preferred" sentence is a plus, not a gate."""
    out = []
    for s in sentences(text):
        if not _QUAL_CONTEXT.search(s):
            continue
        found = Q.mentions(s)
        if not found:
            continue
        cleared = bool(re.search(r"\b(cleared|passed|qualified|completed|charterholders?)\b", s, re.I))
        group = []
        for f in found:
            need = "cleared" if f["status"] == "cleared" or cleared else "pursuing"
            item = {"qid": f["qid"], "stage": f["stage"], "need": need, "label": Q.label(f["qid"], f["stage"])}
            if item not in group:
                group.append(item)
        out.append({"any_of": group, "required": not _DESIRABLE.search(s), "evidence": s[:300]})
    return out


def eligibility(text: str, ref_ts: float | None = None) -> dict | None:
    """Who can apply, as stated: graduation years (or earlier/later), year of
    study or semester, CGPA (with its scale) and percentages (10th, 12th,
    graduation), backlogs, degrees, fields of study (ISCED-F codes, or any field),
    professional qualifications, experience, whether current students or
    graduates only, and the date window."""
    sents = [s for s in sentences(text) if _ELIG.search(s) or degrees_in(s)]
    when = window(text, ref_ts)
    quals = qualifications(text)
    if not sents and not when and not quals:
        return None
    joined = " ".join(sents)
    grad_sents = [s for s in sents if _GRAD_CONTEXT.search(s)]
    years = sorted({int(y) for s in grad_sents for y in _YEAR.findall(s)})
    rule = "or_earlier" if any(_GRAD_EARLIER.search(s) for s in grad_sents) else \
        "or_later" if any(_GRAD_LATER.search(s) for s in grad_sents) else "exact"
    cg = _CGPA.search(joined)
    cgpa = None
    if cg:
        value = float(cg.group(1))
        scale = float(cg.group(2)) if cg.group(2) else (4.0 if value <= 4 else 10.0)
        cgpa = {"value": value, "scale": scale} if value <= scale else None
    fields, all_fields, degrees = [], False, []
    for s in sents:
        found, everyone = F.fields_in(s)
        all_fields = all_fields or everyone
        fields += [c for c in found if c not in fields]
        degrees += [d for d in degrees_in(s) if d not in degrees]
    backlogs = None
    m = _BACKLOG_MAX.search(joined)
    if m:
        backlogs = int(m.group(1))
    elif _BACKLOG_NONE.search(joined):
        backlogs = 0
    exp = _EXPERIENCE.search(joined)
    min_exp = float(exp.group(1)) if exp else (0.0 if _FRESHERS.search(joined) else None)
    career = "student" if _NEEDS_STUDENT.search(joined) else "graduate" if _NEEDS_GRADUATE.search(joined) else None
    study = sorted({o.lower() for m in _STUDY_YEAR.finditer(joined) for o in re.findall(_ORD, m.group(1), re.I)} |
                   {f"sem{m.group(1)}" for m in _SEMESTER.finditer(joined)})
    return {"graduation_years": years, "graduation_rule": rule, "study_years": study,
            "min_cgpa": cgpa, "marks": _marks(sents), "max_backlogs": backlogs,
            "degrees": degrees, "fields": [] if all_fields else fields, "all_fields": all_fields,
            "qualifications": quals, "min_experience_years": min_exp, "career": career,
            "window": when, "evidence": sents[:5]}

def duration(text: str) -> dict | None:
    for s in sentences(text):
        if re.search(r"\b(internship|duration|for|period|tenure)\b", s, re.I):
            m = _DURATION.search(s)
            if m:
                return {"text": m.group(0), "evidence": s}
    return None


def clean_subject(subject: str) -> str:
    s = subject
    for _ in range(3):
        s = _SUBJECT_NOISE.sub("", s).strip(" :|–-")
    return s


def role_title(subject: str, text: str) -> tuple[str | None, str | None]:
    for source in (clean_subject(subject), *sentences(text)[:8]):
        m = _ROLE.search(source)
        if m:
            return m.group(1).strip(), source
    return None, None


def organisation(text: str, sender_name: str, sender_is_person: bool) -> tuple[str | None, str | None]:
    for s in sentences(text)[:8]:
        m = _ORG_AFTER.search(s)
        if m and not re.match(r"(The|Our|Your|This|We|Us)\b", m.group(1)):
            return m.group(1).strip(" .,"), s
    if sender_name and not sender_is_person:
        return sender_name, f"From: {sender_name}"
    return None, None


def apply_link(links: list[dict]) -> dict | None:
    if not links:
        return None
    for l in links:
        if job_key(l["url"]):
            return l
    for l in links:
        if re.search(r"\b(apply|register|application|portal|form)\b", l.get("anchor") or "", re.I):
            return l
    return None


def digest_items(body_raw: str, links: list[dict]) -> list[dict]:
    """A job-board alert lists several postings. Each job link is one item: its
    anchor text is the title, and the next lines give company and location."""
    lines = [l.strip() for l in body_raw.splitlines()]
    items, seen = [], set()
    for link in links:
        key = job_key(link["url"])
        if not key or key in seen:
            continue
        seen.add(key)
        title = (link.get("anchor") or "").strip()
        context = []
        if title:
            for i, line in enumerate(lines):
                if title and title in line:
                    context = [x for x in lines[i + 1:i + 4] if x][:2]
                    break
        org = loc = None
        if context:
            parts = re.split(r"\s+[·•|-]\s+", context[0])
            org = parts[0] if parts else None
            loc_text = parts[1] if len(parts) > 1 else (context[1] if len(context) > 1 else "")
            loc = location(loc_text) if loc_text else None
        items.append({"title": title or None, "org": org, "location": loc, "url": link["url"],
                      "url_canonical": canonical_url(link["url"]), "job_key": key,
                      "evidence": " | ".join([title] + context)})
    return items
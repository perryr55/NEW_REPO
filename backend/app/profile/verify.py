"""Fact-level verification of a CV extraction.

Every claim the model extracted becomes one fact with its own status, so one bad
claim is set aside without losing the rest:
  source_matched  quoted from the CV, inside the right project/experience
  unverified      not supported as stated; kept out of use, with the reason and a fix
Checks, per claim:
  - the quote is in the CV (after normalising spacing, case, ligatures);
  - a claim about a project or job is quoted from that entity's own region, so a
    metric from project B cannot be credited to project A;
  - numbers keep their units ("23%", "1.6", "40 stocks") and appear in that region;
  - team wording ("we", "our team", "team of 4") is recorded as attribution: team;
  - scalars (CGPA, graduation year) must contain the value in their quote.
Skills need not use the CV's wording, and may come from any field. A skill is
  named     when its quote mentions it or anything under it (the quote names
            PyTorch, so "machine learning" is supported via PyTorch; "led the
            market research" supports "perform market research");
  inferred  when the quote's meaning is close to the skill (bge-m3 cosine, an
            uncalibrated threshold): kept and counted at half weight for the
            background, but not claimable in a letter until the user confirms;
  unverified otherwise.
A skill may name the project or job it was used in ("used_in"); its quote must
then come from that entity. Separately, the whole CV is scanned for known skills
(curated names and ESCO labels), so skills inside project descriptions count
even if the model did not list them.
"""
import bisect
import hashlib
import json
import re

from app.matching import qualifications as Q
from app.profile.sections import entity_regions, section_at, sections
from app.profile.textmap import NormText, normalise
from app.skills import taxonomy
from app.skills.link import SUPPORT_COS, assertion, resolve, scan_all, support

SCALARS = {"name": str, "email": str, "github_username": str, "linkedin_url": str, "degree": str,
           "field_of_study": str, "institute": str, "graduation_year": int, "current_year": int, "cgpa": float,
           "cgpa_scale": float, "programme_years": int, "percentage": float, "class10_percent": float,
           "class12_percent": float, "active_backlogs": int, "status": str, "work_experience_years": float}
NUMERIC = {"graduation_year", "current_year", "cgpa", "cgpa_scale", "programme_years", "percentage",
           "class10_percent", "class12_percent", "active_backlogs", "work_experience_years"}
ALIASES = {"branch": "field_of_study", "major": "field_of_study", "specialisation": "field_of_study",
           "specialization": "field_of_study", "stream": "field_of_study"}
STATUSES = {"student", "graduate", "working"}
EXPERIENCE_KINDS = {"job", "internship", "articleship", "research", "position", "volunteering", "competition", "freelance"}
_NUM_UNIT = re.compile(r"(\d+(?:[.,]\d+)?)\s*(%|x\b|×|ms\b|db\b|k\b|lakh|crore|cr\b|bps|hrs?\b|hours?|days?|stocks|users)?", re.I)
_TEAM = re.compile(r"\b(?:we|our team|team of|as a team|jointly|together with|co-?authored|co-?developed|group project)\b", re.I)

EXTRACTION_GUIDE = {
    "shape": {
        "candidate": {f: {"value": "...", "evidence": "exact words from the CV"} for f in sorted(SCALARS)},
        "skills": [{"name": "skill, in any standard wording", "evidence": "CV words that show it",
                    "used_in": "project or job name it was used in, or null"}],
        "projects": [{"name": "as in the CV", "description": "1-2 sentences", "evidence": "CV words for the description",
                      "tech": ["tools used in this project"], "outcomes": ["results, CV wording and numbers"],
                      "link": "url or null"}],
        "experience": [{"org": "...", "role": "...", "period": "...", "highlights": ["..."], "evidence": "...",
                        "kind": "job | internship | articleship | research | position | volunteering | "
                                "competition | freelance"}],
        "achievements": [{"text": "...", "evidence": "..."}],
        "qualifications": [{"text": "CV words, e.g. 'CFA Level I Candidate' or 'CA Intermediate (cleared)'",
                            "evidence": "..."}],
    },
    "rules": [
        "Copy evidence word for word from the CV text.",
        "Put each outcome, tech and highlight under the project or job it is written under.",
        "Leave out what the CV does not state. Never infer CGPA, years, or results.",
        "Skills may use standard names from any field (PostgreSQL for 'Postgre SQL', market research, "
        "stakeholder management, machine learning for PyTorch work); their evidence must be CV words that show them. "
        "Include skills shown by project and job descriptions, not only the skills section, with used_in set.",
        "Preferences (roles, locations, stipend, availability) are never in a CV: do not fill them.",
        "field_of_study is the major or branch (Accounting and Finance, Economics, Electrical Engineering).",
        "Marks: cgpa with cgpa_scale; percentage for a graduation aggregate; class10_percent and class12_percent "
        "only if the CV states them. Never convert between CGPA and percentage.",
        "status: student, graduate or working, only if the CV makes it clear.",
        "experience includes internships, articleship, research, positions of responsibility, volunteering and "
        "competitions, each with its kind.",
    ],
}


def _fid(*parts) -> str:
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:16]


class CV:
    def __init__(self, text: str, page_starts: list[int] | None = None):
        self.text = text
        self.nt = NormText(text)
        self.secs = sections(text)
        self.page_starts = page_starts or [0]

    def page(self, pos: int | None) -> int | None:
        return None if pos is None else bisect.bisect_right(self.page_starts, pos)

    def sentence(self, a: int, b: int) -> str:
        left = max(self.text.rfind(c, 0, a) for c in ".\n•;")
        right = [i for i in (self.text.find(c, b) for c in ".\n•;") if i != -1]
        return self.text[left + 1: min(right) if right else len(self.text)].strip()

    def in_region(self, quote: str, region) -> tuple[int, int] | None:
        hits = self.nt.find_all(quote)
        if region:
            hits = [h for h in hits if region[0] <= h[0] < region[1]]
        return hits[0] if hits else None

    def region_text(self, region) -> str:
        return self.text[region[0]:region[1]] if region else ""


def _fact(cv, etype, ekey, field, value, evidence, span, status, reason=None, method=None, attribution=None):
    return {"id": _fid(etype, ekey, field, json.dumps(value, sort_keys=True, default=str)), "entity_type": etype,
            "entity_key": ekey, "field": field, "value": value, "evidence": evidence,
            "span_start": span[0] if span else None, "span_end": span[1] if span else None,
            "page": cv.page(span[0]) if span else None, "status": status, "reason": reason, "method": method,
            "attribution": attribution, "source": "cv"}


def _where(cv: CV, quote: str, regions: dict) -> str | None:
    """If a quote is in the CV but outside its entity, say where it is."""
    hits = cv.nt.find_all(quote)
    if not hits:
        return None
    a = hits[0][0]
    for (etype, key), reg in regions.items():
        if reg and reg[0] <= a < reg[1]:
            return f"it is written under {etype} '{key}'"
    return f"it is in the '{section_at(cv.secs, a).kind}' section"


def _numbers_ok(claim: str, region_norm: str) -> list[str]:
    missing = []
    for num, unit in _NUM_UNIT.findall(claim):
        variants = [num] if not unit else [f"{num}{unit.lower()}", f"{num} {unit.lower()}"]
        if not any(v in region_norm for v in variants):
            missing.append(f"{num}{unit}")
    return missing


def _claim(cv, etype, key, field, text, region, regions, evidence=None):
    """Outcome, highlight or description: quote in region, or its numbers in region."""
    quote = evidence or text
    span = cv.in_region(quote, region)
    if span:
        sent = cv.sentence(*span)
        return _fact(cv, etype, key, field, text, quote, span, "source_matched", method="quote_in_region",
                     attribution="team" if _TEAM.search(sent) else None)
    where = _where(cv, quote, regions)
    if where:
        return _fact(cv, etype, key, field, text, quote, None, "unverified",
                     reason=f"The quote is in the CV but not under this {etype}: {where}.")
    nums = _NUM_UNIT.findall(text)
    if nums and region:
        missing = _numbers_ok(text, normalise(cv.region_text(region)))
        if not missing:
            return _fact(cv, etype, key, field, text, quote, region, "source_matched", method="numbers_in_region",
                         attribution="team" if _TEAM.search(cv.region_text(region)) else None)
        return _fact(cv, etype, key, field, text, quote, None, "unverified",
                     reason=f"Numbers not found under this {etype}: {missing}.")
    return _fact(cv, etype, key, field, text, quote, None, "unverified", reason="Quote not found in the CV.")


def _tech_supported(cv, tech, region, conn=None) -> tuple[bool, str | None]:
    if not region:
        return False, None
    rtext = cv.region_text(region)
    if normalise(tech) in normalise(rtext):
        return True, "named_in_region"
    wanted = {l["skill_id"] for l in resolve(tech, conn=conn) if l.get("skill_id") and l["decision"] == "auto"}
    found = {m["skill_id"] for m in scan_all(rtext, conn)}
    return (True, "same_concept_in_region") if wanted & found else (False, None)


def verify_extraction(cv: CV, data: dict, conn=None, embedder=None) -> tuple[list[dict], list[str]]:
    facts, problems = [], []
    allowed = {"candidate", "skills", "projects", "experience", "achievements", "qualifications"}
    for k in data:
        if k not in allowed:
            problems.append(f"Unknown section '{k}' ignored. Allowed: {sorted(allowed)}.")

    for field, item in (data.get("candidate") or {}).items():
        field = ALIASES.get(field, field)
        if field not in SCALARS:
            problems.append(f"candidate.{field}: unknown field ignored")
            continue
        if not isinstance(item, dict) or item.get("value") in (None, ""):
            continue
        try:
            value = SCALARS[field](item["value"])
        except (TypeError, ValueError):
            facts.append(_fact(cv, "candidate", "me", field, item["value"], item.get("evidence"), None, "unverified",
                               reason=f"'{item['value']}' is not a valid {SCALARS[field].__name__}."))
            continue
        if field == "status" and str(value).lower() not in STATUSES:
            facts.append(_fact(cv, "candidate", "me", field, value, item.get("evidence"), None, "unverified",
                               reason=f"status is one of {sorted(STATUSES)}."))
            continue
        if field == "status":
            value = str(value).lower()
        ev = item.get("evidence") or str(value)
        hits = cv.nt.find_all(ev)
        shown = str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)
        if not hits:
            facts.append(_fact(cv, "candidate", "me", field, value, ev, None, "unverified", reason="Quote not found in the CV."))
        elif (field in NUMERIC or field in {"name", "email"}) and normalise(shown) not in normalise(ev):
            facts.append(_fact(cv, "candidate", "me", field, value, ev, None, "unverified",
                               reason=f"The value {shown} is not in its quote."))
        else:
            facts.append(_fact(cv, "candidate", "me", field, value, ev, hits[0], "source_matched", method="quote"))

    projects = [p for p in data.get("projects") or [] if isinstance(p, dict) and p.get("name")]
    jobs = [j for j in data.get("experience") or [] if isinstance(j, dict) and j.get("org")]
    p_regions = entity_regions(cv.nt, cv.secs, "projects", [p["name"] for p in projects])
    j_regions = entity_regions(cv.nt, cv.secs, ("experience", "responsibilities", "achievements", "publications"),
                               [j["org"] for j in jobs],
                               leads={j["org"]: j.get("role") for j in jobs if j.get("role")})
    regions = {**{("project", k): v for k, v in p_regions.items()}, **{("experience", k): v for k, v in j_regions.items()}}

    for p in projects:
        name, region = p["name"], p_regions.get(p["name"])
        if not region:
            facts.append(_fact(cv, "project", name, "name", name, name, None, "unverified",
                               reason="This project name is not in the CV."))
            continue
        facts.append(_fact(cv, "project", name, "name", name, name, region, "source_matched", method="name_in_cv"))
        if p.get("description"):
            facts.append(_claim(cv, "project", name, "description", p["description"], region, regions, p.get("evidence")))
        for t in p.get("tech") or []:
            ok, how = _tech_supported(cv, t, region, conn)
            if ok:
                facts.append(_fact(cv, "project", name, "tech", t, t, region, "source_matched", method=how))
            else:
                where = _where(cv, t, regions)
                facts.append(_fact(cv, "project", name, "tech", t, t, None, "unverified",
                                   reason=f"Not mentioned under this project{'; ' + where if where else ''}."))
        for o in p.get("outcomes") or []:
            facts.append(_claim(cv, "project", name, "outcome", o, region, regions))
        if p.get("link"):
            ok = bool(cv.nt.find_all(p["link"]))
            facts.append(_fact(cv, "project", name, "link", p["link"], p["link"], None,
                               "source_matched" if ok else "unverified", reason=None if ok else "Link not in the CV."))

    for j in jobs:
        org, region = j["org"], j_regions.get(j["org"])
        if not region:
            facts.append(_fact(cv, "experience", org, "org", org, org, None, "unverified",
                               reason="This organisation is not in the CV."))
            continue
        facts.append(_fact(cv, "experience", org, "org", org, org, region, "source_matched", method="name_in_cv"))
        kind = str(j.get("kind") or "").lower()
        if kind in EXPERIENCE_KINDS:
            facts.append(_fact(cv, "experience", org, "kind", kind, None, region, "source_matched", method="label"))
        for field in ("role", "period"):
            if j.get(field):
                span = cv.in_region(j[field], region)
                facts.append(_fact(cv, "experience", org, field, j[field], j[field], span,
                                   "source_matched" if span else "unverified",
                                   reason=None if span else f"{field} not found with this job."))
        for h in j.get("highlights") or []:
            facts.append(_claim(cv, "experience", org, "highlight", h, region, regions))

    for a in data.get("achievements") or []:
        if isinstance(a, dict) and a.get("text"):
            ev = a.get("evidence") or a["text"]
            hits = cv.nt.find_all(ev)
            facts.append(_fact(cv, "achievement", a["text"], "text", a["text"], ev, hits[0] if hits else None,
                               "source_matched" if hits else "unverified",
                               reason=None if hits else "Quote not found in the CV.",
                               attribution="team" if hits and _TEAM.search(cv.sentence(*hits[0])) else None))

    for q in data.get("qualifications") or []:
        if isinstance(q, dict) and q.get("text"):
            ev = q.get("evidence") or q["text"]
            hits = cv.nt.find_all(ev)
            parsed = Q.parse(ev) or Q.parse(q["text"])
            if not parsed:
                facts.append(_fact(cv, "qualification", q["text"], "qualification", {"raw": q["text"]}, ev, None,
                                   "unverified", reason="Not a recognised professional qualification; add it in your "
                                                        "own words with update_profile if it matters."))
                continue
            facts.append(_fact(cv, "qualification", parsed["qid"], "qualification", parsed, ev, hits[0] if hits else None,
                               "source_matched" if hits else "unverified",
                               reason=None if hits else "Quote not found in the CV."))

    for s in data.get("skills") or []:
        if not isinstance(s, dict) or not s.get("name"):
            continue
        facts.append(_skill_fact(cv, s["name"], s.get("evidence") or s["name"], regions, conn, embedder,
                                 s.get("used_in")))
    return facts, problems


def entity_at(cv: CV, pos: int, regions: dict) -> tuple[str, str]:
    for (etype, key), reg in regions.items():
        if reg and reg[0] <= pos < reg[1]:
            return etype, key
    return "section", section_at(cv.secs, pos).kind


def _skill_fact(cv, name, evidence, regions, conn=None, embedder=None, used_in=None):
    hits = cv.nt.find_all(evidence)
    if used_in:
        region = next((r for (t, k), r in regions.items() if k.lower() == str(used_in).lower()), None)
        inside = [h for h in hits if region and region[0] <= h[0] < region[1]]
        if hits and not inside:
            return _fact(cv, "skill", name, "skill", {"name": name, "used_in": used_in}, evidence, None, "unverified",
                         reason=f"The quote is not under '{used_in}'.")
        hits = inside or hits
    if not hits:
        return _fact(cv, "skill", name, "skill", {"name": name}, evidence, None, "unverified",
                     reason="Quote not found in the CV.")
    span = hits[0]
    sect = section_at(cv.secs, span[0]).kind
    claim = assertion(cv.sentence(*span), sect)
    in_quote = {m["skill_id"]: m["raw"] for m in scan_all(evidence, conn)}
    links = resolve(name, evidence, conn, embedder)
    etype, ekey = entity_at(cv, span[0], regions)
    value = {"name": name, "assertion": claim, "section": sect, "entity_type": etype, "entity_key": ekey}
    targets = [l for l in links if l.get("skill_id") and l["decision"] in ("auto", "review")]
    supported, inferred = [], []
    for l in targets:
        sid = l["skill_id"]
        if sid in in_quote:
            supported.append({"skill_id": sid, "via": in_quote[sid], "link": l["method"]})
            continue
        via = [raw for qid, raw in in_quote.items() if sid in taxonomy.ancestors(conn, qid)]
        if via and l["decision"] == "auto":
            supported.append({"skill_id": sid, "via": ", ".join(via), "link": l["method"]})
            continue
        cos = support(conn, embedder, evidence, sid)
        if cos is not None and cos >= SUPPORT_COS:
            inferred.append({"skill_id": sid, "via": f"meaning of the quote (cosine {cos:.2f})", "link": l["method"]})
    if supported:
        value.update(links=supported, claimable=all(x["link"] != "suggested" for x in supported))
        method = "named" if all(x["skill_id"] in in_quote for x in supported) else "derived"
        return _fact(cv, "skill", name, "skill", value, evidence, span, "source_matched", method=method)
    if inferred:
        value.update(links=inferred, claimable=False)
        return _fact(cv, "skill", name, "skill", value, evidence, span, "source_matched", method="inferred")
    value["links"] = []
    value["link_review"] = links[0]
    if not targets and normalise(name) in normalise(evidence):
        return _fact(cv, "skill", name, "skill", value, evidence, span, "source_matched", method="unlinked")
    labels = ", ".join(taxonomy.label(conn, l["skill_id"]) for l in targets) or name
    return _fact(cv, "skill", name, "skill", value, evidence, None, "unverified",
                 reason=f"The quote does not show {labels}. Quote the CV words that show it, or confirm it in review.")


def scan_mentions(cv: CV, facts: list[dict], conn=None) -> list[dict]:
    """Every known skill in the CV text (curated names and ESCO labels), tied to
    its section and, inside projects/experience, to the entity it sits under.
    These need no model."""
    regions = regions_from(facts)
    out = []
    for m in scan_all(cv.text, conn):
        if section_at(cv.secs, m["start"]).kind == "header" and m.get("vocab") == "esco":
            continue
        sect = section_at(cv.secs, m["start"])
        etype, ekey = entity_at(cv, m["start"], regions)
        sent = cv.sentence(m["start"], m["end"])
        out.append({"id": _fid("scan", m["start"], m["skill_id"]), "entity_type": etype, "entity_key": ekey,
                    "raw": m["raw"], "context": sent[:300], "start": m["start"], "skill_id": m["skill_id"],
                    "assertion": assertion(sent, sect.kind), "decision": "auto",
                    "method": "scan" if m.get("vocab") != "esco" else "esco_scan", "source": "cv"})
    return out


def regions_from(facts: list[dict]) -> dict:
    return {(f["entity_type"], f["entity_key"]): (f["span_start"], f["span_end"]) for f in facts
            if f["field"] in ("name", "org") and f["status"] == "source_matched" and f["span_start"] is not None}
"""Can the user apply? Each criterion is checked on its own.

  pass        both sides stated and they agree
  fail        both sides stated and they disagree
  unknown     the posting has a rule but the profile lacks the fact (or the two
              cannot be compared, e.g. CGPA against a percentage): ask
  not_stated  the posting says nothing: counts as pass, shown as such
Overall: any fail -> ineligible; else any unknown -> needs_verification;
else eligible. Skills are deliberately not a gate (see fit.py): postings list
"required" skills loosely, and gating on them would hide good matches.

Criteria: graduation batch (exact, or earlier / later), current student or
graduate, year of study, academic score (CGPA on the same scale, or a
percentage; never converted), 10th and 12th marks, backlogs, degree, field of
study (ISCED-F), professional qualifications, work experience, dates, and a
stipend floor only if the user made it a hard limit.
"""
from app.matching import fields as F
from app.matching import normalize as N
from app.matching import qualifications as Q


def _c(criterion, state, posting=None, you=None, question=None, note=None):
    out = {"criterion": criterion, "state": state}
    for k, v in (("posting", posting), ("you", you), ("question", question), ("note", note)):
        if v not in (None, "", []):
            out[k] = v
    return out


def relevant_stipends(stipends: list[dict], degree_class: str | None) -> list[dict]:
    rel = []
    for s in stipends or []:
        cls = N.stipend_class(s.get("applies_to"))
        if cls is None or degree_class is None or cls == degree_class or (degree_class == "dual" and cls in ("ug", "pg")):
            rel.append({**s, "monthly_inr": N.monthly_inr(s["text"])})
    return rel


def _combine(states: list[str]) -> str:
    return "pass" if "pass" in states else "unknown" if "unknown" in states else "fail"


def _batch(e, p) -> dict:
    years, rule = e.get("graduation_years") or [], e.get("graduation_rule", "exact")
    grad = p.cand.get("graduation_year")
    if not years:
        return _c("graduation batch", "not_stated")
    shown = f"{years[0]} or earlier" if rule == "or_earlier" else f"{years[-1]} or later" if rule == "or_later" else \
        f"batches {years}"
    if grad is None:
        return _c("graduation batch", "unknown", shown, question="Your graduation year (expected, or the year you finished)?")
    ok = grad <= max(years) if rule == "or_earlier" else grad >= min(years) if rule == "or_later" else grad in years
    return _c("graduation batch", "pass" if ok else "fail", shown, grad)


def _career(e, p, ts) -> dict:
    need = e.get("career")
    if not need:
        return _c("current student or graduate", "not_stated")
    mine = p.status_at(ts)
    if mine is None:
        return _c("current student or graduate", "unknown", f"{need}s only",
                  question="Are you currently a student, a graduate, or working?")
    ok = mine == "student" if need == "student" else mine in ("graduate", "working")
    return _c("current student or graduate", "pass" if ok else "fail", f"{need}s only", mine)


def _study_year(e, p, ts) -> dict:
    phrases = e.get("study_years") or []
    grad = p.cand.get("graduation_year")
    if not phrases:
        return _c("year of study", "not_stated")
    shown = ", ".join(f"semester {x[3:]}" if x.startswith("sem") else f"{x} year" for x in phrases)
    if grad is None or not p.programme_years:
        return _c("year of study", "unknown", shown, question=(
            "Your graduation year (expected)?" if grad is None else
            "Is your degree a 3-, 4- or 5-year programme?"))
    now = N.study_year_now(grad, p.programme_years, ts)
    if now > p.programme_years:
        return _c("year of study", "fail", shown, "already graduated when it was posted")
    allowed = {N.study_year_phrase(x, p.programme_years) for x in phrases} - {None}
    return _c("year of study", "pass" if now in allowed else "fail", shown,
              f"year {now} of {p.programme_years} when it was posted")


def _score(e, p) -> dict:
    """CGPA and/or percentage for the degree; either one passing is enough."""
    cg = e.get("min_cgpa")
    pct = next((m["min_percent"] for m in e.get("marks") or [] if m["scope"] == "graduation"), None)
    if cg is None and pct is None:
        return _c("academic score", "not_stated")
    asks = [f"CGPA {cg['value']:g}/{cg['scale']:g}" for _ in [cg] if cg] + [f"{pct:g}%" for _ in [pct] if pct]
    shown = " or ".join(asks)
    states, yours, note = [], [], None
    cgpa = p.cand.get("cgpa")
    scale = p.cand.get("cgpa_scale") or (10.0 if cgpa and cgpa > 4 else 4.0 if cgpa else None)
    if cg is not None:
        if cgpa is None:
            states.append("unknown")
        elif scale != cg["scale"]:
            states.append("unknown")
            note = "CGPA scales differ; they are not converted."
        else:
            states.append("pass" if cgpa >= cg["value"] else "fail")
        if cgpa is not None:
            yours.append(f"CGPA {cgpa:g}/{scale:g}")
    if pct is not None:
        mine = p.cand.get("percentage")
        states.append("unknown" if mine is None else "pass" if mine >= pct else "fail")
        if mine is not None:
            yours.append(f"{mine:g}%")
        elif cgpa is not None:
            note = "CGPA is not converted to a percentage: use the percentage on your marksheet or your university's rule."
    state = _combine(states)
    q = None
    if state == "unknown":
        q = ("Your aggregate percentage for your degree (as on your marksheet)?" if pct is not None and
             p.cand.get("percentage") is None else "Your CGPA, and is it out of 10 or 4?")
    return _c("academic score", state, shown, ", ".join(yours) or None, q, note)


def _school(e, p, scope) -> dict | None:
    need = next((m["min_percent"] for m in e.get("marks") or [] if m["scope"] == scope), None)
    if need is None:
        return None
    mine = p.cand.get(f"class{scope[:2]}_percent")
    if mine is None:
        return _c(f"{scope} marks", "unknown", f"{need:g}%", question=f"Your {scope} (class {scope[:2]}) percentage?")
    return _c(f"{scope} marks", "pass" if mine >= need else "fail", f"{need:g}%", f"{mine:g}%")


def _backlogs(e, p) -> dict | None:
    limit = e.get("max_backlogs")
    if limit is None:
        return None
    mine = p.cand.get("active_backlogs")
    if mine is None:
        return _c("backlogs", "unknown", f"at most {limit}", question="How many active backlogs do you have (0 if none)?")
    return _c("backlogs", "pass" if mine <= limit else "fail", f"at most {limit}", mine)


def _degree(e, p) -> dict:
    degrees = e.get("degrees") or []
    if not degrees:
        return _c("degree", "not_stated")
    if not p.degree:
        return _c("degree", "unknown", ", ".join(degrees), question="Which degree are you doing or did you finish?")
    return _c("degree", "pass" if N.degree_meets(p.degree, degrees) else "fail", ", ".join(degrees), p.degree["degree"])


def _field(e, p) -> dict:
    if e.get("all_fields"):
        return _c("field of study", "pass", "any field", p.field_text)
    wanted = e.get("fields") or []
    if not wanted:
        return _c("field of study", "not_stated")
    shown = ", ".join(F.label(c) for c in wanted)
    if not p.fields:
        hint = f" Is it closest to '{F.label(p.field_suggestion)}'?" if p.field_suggestion else ""
        return _c("field of study", "unknown", shown, p.field_text,
                  question=f"Your major or field of study, in common words?{hint}" if not p.field_text else
                  f"I could not place '{p.field_text}'.{hint} Which field is it?")
    state = F.covers(wanted, p.fields)
    note = "Your field is broader than what the posting asks; check that your subjects fit." if state == "unknown" else None
    return _c("field of study", state, shown, ", ".join(F.label(c) for c in p.fields), note=note,
              question="Your specialisation within your degree (e.g. Accounting, Finance, Marketing)?"
              if state == "unknown" else None)


def _qualifications(e, p) -> list[dict]:
    out = []
    for g in e.get("qualifications") or []:
        if not g.get("required"):
            continue
        shown = " or ".join(f"{x['label']} ({x['need']})" for x in g["any_of"])
        if p.quals is None:
            out.append(_c("professional qualification", "unknown", shown, question=(
                "Do you hold or are you pursuing any professional qualification (CA, CS, CMA, CFA, FRM, ACCA...)? "
                "Give the stage and whether cleared, or say none.")))
            continue
        state = _combine([Q.meets(p.quals, need) for need in g["any_of"]])
        yours = ", ".join(Q.label(q["qid"], q.get("stage")) + (f" ({q['status']})" if q.get("status") else "")
                          for q in p.quals) or "none"
        out.append(_c("professional qualification", state, shown, yours,
                      question="Have you cleared it, or are you pursuing it?" if state == "unknown" else None))
    return out


def _experience(e, p) -> dict | None:
    need = e.get("min_experience_years")
    if not need:
        return None
    mine = p.cand.get("work_experience_years")
    if mine is None:
        return _c("work experience", "unknown", f"{need:g}+ years",
                  question="How many years of full-time work experience do you have (0 if none)?")
    return _c("work experience", "pass" if mine >= need else "fail", f"{need:g}+ years", f"{mine:g} years")


def _dates(fields, e, p) -> dict:
    w = e.get("window")
    if not w:
        return _c("dates", "not_stated")
    if not p.availability:
        return _c("dates", "unknown", w["text"], question="When are you available (e.g. May-July 2027)?")
    a = p.availability
    a_end = a["end"] or a["start"]
    if w["end"] is None:
        return _c("dates", "pass" if a["start"] <= w["start"] <= a_end else "fail", w["text"], a["text"])
    lo, hi = max(w["start"], a["start"]), min(w["end"], a_end)
    overlap = N.months_between(lo, hi) if lo <= hi else 0
    need = N.months_between(w["start"], w["end"])
    dur = N.duration_months((fields.get("duration") or {}).get("text"))
    need = min(need, round(dur)) if dur else need
    state = "pass" if overlap >= need else "fail" if overlap == 0 else "unknown"
    return _c("dates", state, w["text"], a["text"], note=f"{overlap} of {need} month(s) overlap" if state == "unknown" else None)


def _stipend(fields, p) -> dict | None:
    minimum, hard = p.prefs.get("min_stipend_inr_month"), p.prefs.get("stipend_is_hard")
    if not (minimum and hard):
        return None
    rel = relevant_stipends(fields.get("stipend"), (p.degree or {}).get("class"))
    amounts = [s["monthly_inr"] for s in rel if s["monthly_inr"]]
    if not amounts:
        return _c("stipend (your hard minimum)", "unknown", ", ".join(s["text"] for s in rel) or "not stated",
                  f">= ₹{minimum}/month")
    return _c("stipend (your hard minimum)", "pass" if max(amounts) >= minimum else "fail",
              f"₹{max(amounts)}/month", f">= ₹{minimum}/month")


def check(fields: dict, posted_ts: float, p) -> dict:
    e = fields.get("eligibility") or {}
    out = [_batch(e, p), _career(e, p, posted_ts), _study_year(e, p, posted_ts), _score(e, p),
           _school(e, p, "10th"), _school(e, p, "12th"), _backlogs(e, p), _degree(e, p), _field(e, p),
           *_qualifications(e, p), _experience(e, p), _dates(fields, e, p), _stipend(fields, p)]
    out = [c for c in out if c is not None]
    states = {c["state"] for c in out}
    overall = "ineligible" if "fail" in states else "needs_verification" if "unknown" in states else "eligible"
    return {"state": overall, "criteria": out,
            "to_verify": list(dict.fromkeys(c["question"] for c in out if c["state"] == "unknown" and c.get("question"))),
            "evidence": e.get("evidence") or []}
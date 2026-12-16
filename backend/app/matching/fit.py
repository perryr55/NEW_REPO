"""How well does the user fit? Four components, each 0-1, combined with the
weights in config.MATCH_WEIGHTS (starting values, not learned).

skills       each requirement weighted required 1.0 / desirable 0.5 / mentioned
             0.25, credited from the user's evidence score for that skill
             (narrower skills already count for broader ones: PyTorch work
             covers "machine learning"). credit = min(1, score / 0.8), so one
             real project gives full credit and a skills-list entry partial
             credit. A sibling skill of the same kind (TensorFlow for a PyTorch
             requirement) earns 0.3 and is labelled "related, not the same".
             Preferred professional qualifications ("CA Inter preferred") count
             here as desirable items; required ones are an eligibility gate.
evidence     for each project, job, internship, articleship, position of
             responsibility, competition or achievement: share of the
             requirements its skills cover, averaged with the bge-m3 similarity
             of its text to the posting's (cosine 0.3-0.7 mapped to 0-1,
             uncalibrated). Mean of the best two; they are what to cite in a
             cover letter. Not only projects, so a commerce or arts profile
             built on articleship, case competitions or a society role counts.
interest     posting title vs the user's target roles/industries (the higher of
             word overlap and meaning) and vs the closest ESCO occupations.
preferences  location or remote, stipend (soft minimum), duration vs availability:
             1 match, 0 mismatch, 0.5 unknown, averaged.
A component with no data counts as 0.5 (neutral), so a thin posting is neither
inflated nor buried, and `completeness` says how many components had data.
"""
import re

import numpy as np
from rapidfuzz import fuzz

from app.core import config
from app.matching import normalize as N
from app.matching import qualifications as Q
from app.matching.eligibility import relevant_stipends
from app.opportunities.lexicon import CITY_ALIASES
from app.skills import taxonomy

STRENGTH_W = {"required": 1.0, "desirable": 0.5, "mentioned": 0.25}
FULL_CREDIT_AT = 0.8
RELATED_CREDIT = 0.3
MIN_CITE = 0.1           # a project scoring below this is not suggested for a letter
_HARD = re.compile(r"\b(must|mandatory)\b", re.I)


def _scale(cos: float) -> float:
    return float(min(1.0, max(0.0, (cos - 0.3) / 0.4)))


def _siblings(conn, sid: str, p) -> list[str]:
    mine = taxonomy.parents(conn, sid)
    if not mine:
        return []
    kind = taxonomy.kind(conn, sid)
    return [c for c in p.direct if c != sid and taxonomy.kind(conn, c) == kind and taxonomy.parents(conn, c) & mine]


def skills(conn, reqs: list[dict], p, quals: list[dict] = ()) -> dict:
    preferred = [g for g in quals or [] if not g.get("required")]
    if not reqs and not preferred:
        return {"score": None}
    total = got = 0.0
    matched, related, missing_required, missing_other, hard_gaps = [], [], [], [], []
    for g in preferred:
        w = STRENGTH_W["desirable"]
        total += w
        names = " or ".join(x["label"] for x in g["any_of"])
        if any(Q.meets(p.quals or [], need) == "pass" for need in g["any_of"]):
            got += w
            matched.append({"skill": names, "strength": "desirable", "credit": 1.0, "claimable": True,
                            "kind": "qualification"})
        else:
            missing_other.append({"skill": names, "strength": "desirable", "posting_says": g["evidence"],
                                  "kind": "qualification"})
    for r in reqs:
        sid, w = r["skill_id"], STRENGTH_W.get(r["strength"], 0.25)
        total += w
        credit = min(1.0, p.scores.get(sid, 0.0) / FULL_CREDIT_AT)
        if credit > 0:
            got += w * credit
            matched.append({"skill": r["label"], "strength": r["strength"], "credit": round(credit, 2),
                            "claimable": sid in p.claimable, "your_evidence": p.detail.get(sid, [])[:2]})
            continue
        sibs = _siblings(conn, sid, p)
        if sibs:
            best = max(sibs, key=lambda c: p.scores.get(c, 0.0))
            c = RELATED_CREDIT * min(1.0, p.scores.get(best, 0.0) / FULL_CREDIT_AT)
            got += w * c
            related.append({"skill": r["label"], "strength": r["strength"], "you_have": taxonomy.label(conn, best),
                            "credit": round(c, 2), "note": "related, not the same"})
            continue
        entry = {"skill": r["label"], "strength": r["strength"], "posting_says": r.get("evidence")}
        if r["strength"] == "required":
            missing_required.append(entry)
            if _HARD.search(r.get("evidence") or ""):
                hard_gaps.append(r["label"])
        else:
            missing_other.append(entry)
    return {"score": got / total, "matched": matched, "related": related, "missing_required": missing_required,
            "missing_other": missing_other, "hard_gaps": hard_gaps}


def evidence(conn, reqs: list[dict], p, posting_vec, entity_vecs: dict) -> dict:
    if not p.entities:
        return {"score": None}
    weights = {r["skill_id"]: STRENGTH_W.get(r["strength"], 0.25) for r in reqs}
    total = sum(weights.values())
    scored = []
    for ent in p.entities:
        covered = [sid for sid in weights if sid in ent["concepts"] or
                   any(sid in taxonomy.ancestors(conn, c) for c in ent["concepts"])]
        overlap = sum(weights[s] for s in covered) / total if total else None
        vec = entity_vecs.get((ent["type"], ent["name"]))
        sim = _scale(float(np.dot(posting_vec, vec))) if posting_vec is not None and vec is not None else None
        parts = [x for x in (overlap, sim) if x is not None]
        if not parts:
            continue
        scored.append({"name": ent["name"], "type": ent["type"], "kind": ent.get("kind", ent["type"]),
                       "score": round(sum(parts) / len(parts), 3),
                       "covers": [taxonomy.label(conn, s) for s in covered],
                       "similarity": None if sim is None else round(sim, 2)})
    if not scored:
        return {"score": None}
    scored.sort(key=lambda x: -x["score"])
    best = scored[:2]
    return {"score": sum(b["score"] for b in best) / len(best), "best": [b for b in best if b["score"] >= MIN_CITE]}


def interest(title: str, org: str, p, title_vec, role_vecs: list) -> dict:
    roles = [str(r) for r in (p.prefs.get("target_roles") or []) + (p.prefs.get("industries") or [])]
    if not roles and not p.occupations:
        return {"score": None}
    text = f"{title or ''} {org or ''}".strip()
    role_sim = max((fuzz.token_set_ratio(text.lower(), r.lower()) / 100 for r in roles), default=0.0)
    if title_vec is not None and role_vecs:
        role_sim = max(role_sim, max(_scale(float(np.dot(title_vec, v))) for v in role_vecs))
    occ_sim = max((fuzz.token_set_ratio(text.lower(), o.lower()) / 100 * 0.7 for o in p.occupations), default=0.0)
    return {"score": max(role_sim, occ_sim), "role_similarity": round(role_sim, 2),
            "occupation_similarity": round(occ_sim, 2)}


def preferences(fields: dict, location: dict | None, p) -> dict:
    subs, notes = {}, []
    wanted = [CITY_ALIASES.get(str(c).lower().strip(), str(c).lower().strip()) for c in p.prefs.get("locations") or []]
    remote_ok = bool(p.prefs.get("remote_ok")) or "remote" in wanted
    if wanted or remote_ok:
        if not location:
            subs["location"] = 0.5
        elif (location.get("remote") and remote_ok) or set(location.get("cities") or []) & set(wanted):
            subs["location"] = 1.0
        else:
            subs["location"] = 0.0
            notes.append(f"location {', '.join(location.get('cities') or ['?'])} is not in your list")
    minimum = p.prefs.get("min_stipend_inr_month")
    if minimum and not p.prefs.get("stipend_is_hard"):
        amounts = [s["monthly_inr"] for s in relevant_stipends(fields.get("stipend"), (p.degree or {}).get("class"))
                   if s["monthly_inr"]]
        if not amounts:
            subs["stipend"] = 0.5
        elif max(amounts) >= minimum:
            subs["stipend"] = 1.0
        else:
            subs["stipend"] = 0.3
            notes.append(f"stipend ₹{max(amounts)}/month is below your minimum ₹{minimum} (soft)")
    dur = N.duration_months((fields.get("duration") or {}).get("text"))
    if p.availability and p.availability.get("end"):
        avail = N.months_between(p.availability["start"], p.availability["end"])
        subs["duration"] = 0.5 if dur is None else 1.0 if dur <= avail else 0.0
        if dur is not None and dur > avail:
            notes.append(f"lasts about {dur:g} months; you are available for {avail}")
    if not subs:
        return {"score": None}
    return {"score": sum(subs.values()) / len(subs), "parts": subs, "trade_offs": notes}


def combine(components: dict) -> dict:
    w = config.MATCH_WEIGHTS
    present = [k for k in w if components[k].get("score") is not None]
    total = sum(w[k] * (components[k]["score"] if k in present else 0.5) for k in w)
    fit = round(100 * total)
    band = next(name for cut, name in config.MATCH_BANDS if fit >= cut)
    return {"fit": fit, "band": band, "completeness": f"{len(present)} of {len(w)} components had data",
            "component_scores": {k: (round(components[k]["score"], 2) if k in present else None) for k in w}}
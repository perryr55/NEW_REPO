"""Background profile: from individual skills to areas, and to occupations.

1. Areas. Each piece of evidence (a skill used in a project, listed in a skills
   section, found in a repository...) gets a weight by how strong that kind of
   evidence is. It counts for the skill and, with a decay per step, for every
   broader concept: curated domains (PyTorch -> deep learning -> machine
   learning -> AI) and ESCO skill groups (perform market research ->
   "analysing and evaluating information and data"). Within one project or job
   only the strongest piece counts per concept, so ten tools in one project are
   not ten projects. A concept's score combines independent pieces:
   1 - product(1 - w). Levels: strong >= 0.9 from at least two pieces,
   working >= 0.6, exposure > 0.
2. Occupations (needs ESCO). Each ESCO occupation lists essential and optional
   skills. Its score is the share of those skills the evidence covers, each
   weighted by how specific it is (inverse document frequency over all
   occupations, so "communicate" counts little and "perform market research"
   counts a lot). The result reads "closest to: management consultant", with
   matched and missing essential skills. This is how a consulting or product
   background appears without anyone writing it down.
All scores are heuristics (uncalibrated): evidence of use, not mastery.
Skills linked only by meaning (inferred/suggested) count at half weight.
"""
from collections import defaultdict

from app.skills import esco, taxonomy

WEIGHTS = {
    ("experience", "used"): 1.0, ("project", "used"): 0.8, ("achievement", "used"): 0.6,
    ("section", "used"): 0.5, ("github", "used"): 0.6, ("skill", "used"): 0.5,
    ("section", "listed"): 0.3, ("skill", "listed"): 0.3, ("user", "stated"): 0.3,
    ("section", "coursework"): 0.25, ("skill", "coursework"): 0.25,
}
GITHUB_CONTRIBUTION = {"owner": 0.6, "committer": 0.6, "team_stated": 0.5, "not_found": 0.3, "unknown": 0.3}
DECAY = 0.9
LEVELS = [(0.9, "strong"), (0.6, "working"), (0.0, "exposure")]
MIN_OCCUPATION_MATCHES = 2          # skills matched in total, of which at least one essential


def level(score: float, pieces: int = 2) -> str:
    if score <= 0:
        return "none"
    name = next(n for cut, n in LEVELS if score >= cut)
    return "working" if name == "strong" and pieces < 2 else name


def weight(item: dict) -> float:
    if item["assertion"] in ("interest", "negated"):
        return 0.0
    if item.get("source") == "github":
        w = GITHUB_CONTRIBUTION.get(item.get("contribution", "unknown"), 0.3)
    elif item.get("source") == "user":
        w = WEIGHTS[("user", "stated")]
    else:
        kind = "section" if item["entity_type"] in ("section", "candidate") else item["entity_type"]
        w = WEIGHTS.get((kind, item["assertion"]), 0.2)
    return w * item.get("factor", 1.0)


def build(items: list[dict], conn=None) -> dict:
    """items: {skill_id, entity_type, entity_key, assertion, source, raw, [contribution], [factor]}"""
    best = defaultdict(dict)           # concept -> evidence key -> (weight, item, via)
    interests = {}
    for it in items:
        sid = it.get("skill_id")
        if not sid:
            continue
        if it["assertion"] == "interest":
            interests[sid] = taxonomy.label(conn, sid)
            continue
        w = weight(it)
        if w <= 0:
            continue
        key = (it["entity_type"], it["entity_key"], it.get("source"))
        via = taxonomy.label(conn, sid)
        for cid, hops in [(sid, 0), *taxonomy.ancestors(conn, sid).items()]:
            wd = w * DECAY ** hops
            if wd > best[cid].get(key, (0,))[0]:
                best[cid][key] = (wd, it, via)
    scores, areas, skills = {}, [], []
    for cid, pieces in best.items():
        prod = 1.0
        for w, _, _ in pieces.values():
            prod *= 1 - w
        scores[cid] = round(1 - prod, 3)
        if taxonomy.hidden(conn, cid):
            continue
        evidence = sorted(pieces.values(), key=lambda x: -x[0])[:4]
        row = {"id": cid, "label": taxonomy.label(conn, cid), "score": scores[cid],
               "level": level(scores[cid], len(pieces)), "pieces": len(pieces),
               "evidence": [{"where": _where(it), "via": via, "how": it["assertion"]} for _, it, via in evidence]}
        (areas if taxonomy.is_area(conn, cid) else skills).append(row)
    areas.sort(key=lambda r: -r["score"])
    skills.sort(key=lambda r: -r["score"])
    shown = {r["label"] for r in areas + skills}
    detail = {cid: [{"where": _where(it), "via": via, "how": it["assertion"], "source": it.get("source"),
                     "factor": it.get("factor", 1.0), "contribution": it.get("contribution")}
                    for _, it, via in sorted(p.values(), key=lambda x: -x[0])[:3]]
              for cid, p in best.items()}
    return {"areas": areas[:25], "skills": skills[:40], "scores": scores, "detail": detail, 
            "occupations": occupations(conn, scores) if conn is not None and esco.available(conn) else [],
            "interests": sorted(set(interests.values()) - shown),
            "note": "Scores are heuristic evidence strength (uncalibrated); they show use, not mastery."}


def occupations(conn, scores: dict, top: int = 5) -> list[dict]:
    idx = esco.occupation_index(conn)
    idf = idx["idf"]
    ranked = []
    for occ, links in idx["occ"].items():
        total = covered = 0.0
        matched, missing, essential_hits = [], [], 0
        for sid, rel in links:
            w = idf.get(sid, 1.0) * (1.0 if rel == "essential" else 0.5)
            total += w
            u = scores.get(sid, 0.0)
            if u > 0:
                covered += w * u
                matched.append((w * u, sid))
                essential_hits += rel == "essential"
            elif rel == "essential":
                missing.append((w, sid))
        if len(matched) >= MIN_OCCUPATION_MATCHES and essential_hits and total:
            ranked.append((covered / total, occ, matched, missing))
    ranked.sort(key=lambda x: -x[0])
    out = []
    for score, occ, matched, missing in ranked[:top]:
        out.append({"occupation": taxonomy.label(conn, occ), "id": occ, "fit": round(score, 3),
                    "matched": [taxonomy.label(conn, s) for _, s in sorted(matched, reverse=True)[:6]],
                    "missing_essential": [taxonomy.label(conn, s) for _, s in sorted(missing, reverse=True)[:6]]})
    return out


def _where(it: dict) -> str:
    if it.get("source") == "github":
        return f"GitHub repo of {it['entity_key']}"
    if it.get("source") == "user":
        return "you said so"
    if it["entity_type"] in ("project", "experience", "achievement"):
        return f"{it['entity_type']}: {it['entity_key']}"
    return f"{it['entity_key']} section"
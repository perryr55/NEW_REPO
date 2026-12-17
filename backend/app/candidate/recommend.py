"""Which CV to send, and what it is missing.

Two scores, kept apart:
  candidate fit  the posting against everything verified about you (all CVs)
  document fit   the posting against what ONE CV version actually shows

Both use the same matching code (eligibility rules, skills, evidence, interest,
preferences); the document score simply sees only that CV's facts. The gap
between them is a representation gap: experience you have but the chosen CV
does not show. That is different from a genuine gap (no CV shows it), and the
two are reported separately, so "you lack X" is never said when another CV of
yours proves X.

Suggested additions are chosen greedily to maximise weighted requirement
coverage, a facility-location objective

    F(S) = sum_i w_i * max_{c in CV + S} cov(c, i)

which is monotone and submodular, so greedy selection is within (1 - 1/e) of
the best possible set for the same number of additions (Nemhauser et al.,
1978). cov(c, i) is 1.0 when a verified skill mention in claim c is the
requirement, 0.7 when it is a narrower skill, otherwise scaled bge-m3 cosine at
most 0.6. A redundancy penalty keeps near-copies of bullets already in the CV
out. Only bullets from your other CVs are suggested: nothing is invented, and
the user edits and approves the CV themselves.
"""
import json

import numpy as np

from app.candidate import categories as C
from app.candidate import views
from app.candidate.vault import allowed, label
from app.matching import profile as P
from app.matching import service as S
from app.skills import taxonomy

GREEDY_K = 3
MIN_GAIN = 0.02
REDUNDANCY = 0.3
CHAR_BUDGET = 600


def _credits(res: dict) -> dict[str, float]:
    out = {}
    for m in res["skills"]["matched"]:
        out[m["skill"]] = m.get("credit", 1.0)
    for m in res["skills"]["related"]:
        out.setdefault(m["skill"], m.get("credit", 0.3))
    return out


def _score(conn, r, prof, embedder) -> dict:
    vecs = S._vectors(conn, prof, embedder) if embedder is not None else {"entities": {}, "roles": [], "ok": False}
    f = json.loads(r["fields"])
    pv = S._embed(embedder, [S._posting_text(r, f), f"{r['title'] or ''} {r['org'] or ''}"]) if vecs["ok"] else None
    return S.compute(conn, r, prof, vecs, pv[0] if pv is not None else None, pv[1] if pv is not None else None)


def _coverage(conn, claim, req, cvec, rvec) -> float:
    sids = {s[0] for s in conn.execute("SELECT DISTINCT skill_id FROM skill_mentions WHERE document_id=? AND skill_id IS NOT NULL "
                                        "AND start BETWEEN ? AND ?", (claim["document_id"], claim["span_start"], claim["span_end"]))}
    if req["skill_id"] in sids:
        return 1.0
    if any(req["skill_id"] in taxonomy.ancestors(conn, s) for s in sids):
        return 0.7
    if cvec is not None and rvec is not None:
        return round(0.6 * max(0.0, min(1.0, (float(cvec @ rvec) - 0.5) / 0.35)), 3)
    return 0.0


def recommend(conn, opportunity_id: str, embedder=None, task: str = "jobs", variant_id: int | None = None) -> dict:
    r = conn.execute("SELECT * FROM opportunities WHERE id=?", (opportunity_id,)).fetchone()
    if r is None:
        return {"ok": False, "error": f"Unknown opportunity {opportunity_id}."}
    full_prof = P.build(conn, embedder)
    if full_prof is None:
        return {"ok": False, "error": "No profile yet: add a CV first."}
    full = _score(conn, r, full_prof, embedder)
    fields = json.loads(r["fields"])
    reqs = fields.get("requirements") or []
    weights = {q["label"]: {"required": 1.0, "desirable": 0.5}.get(q["strength"], 0.25) for q in reqs}
    full_cr = _credits(full)
    posting_dist = None
    if embedder is not None:
        pv = S._embed(embedder, [S._posting_text(r, fields)])
        if pv is not None:
            posting_dist = C.distribution(pv[0], embedder)
    cvs = []
    for v in conn.execute("SELECT * FROM cv_variants WHERE archived=0"):
        doc = conn.execute("SELECT id FROM cv_documents WHERE variant_id=? AND state='active'", (v["id"],)).fetchone()
        if doc is None:
            continue
        ok_task = allowed(conn, v["id"], task)
        prof = P.build(conn, embedder, docs={doc["id"]})
        if prof is None:
            continue
        res = _score(conn, r, prof, embedder)
        cr = _credits(res)
        cov = sum(weights[k] * min(1.0, cr.get(k, 0.0)) for k in weights) / sum(weights.values()) if weights else None
        angle = None
        meta = conn.execute("SELECT meta FROM cv_views WHERE level='document' AND owner_id=?", (str(doc["id"]),)).fetchone()
        if posting_dist and meta:
            emph = {e["category"]: e["share"] for e in json.loads(meta["meta"]).get("emphasis") or []}
            keys = sorted(set(posting_dist) | set(emph))
            a = np.array([posting_dist.get(k, 0.0) for k in keys])
            b = np.array([emph.get(k, 0.0) for k in keys])
            angle = round(float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b) or 1)), 3)
        cvs.append({"variant_id": v["id"], "document_id": doc["id"], "cv": label(conn, doc["id"]), "fit": res["fit"],
                    "band": res["band"], "eligibility": res["eligibility"]["state"], "requirement_coverage": None if cov is None else round(cov, 3),
                    "field_match": angle, "allowed_for_task": ok_task, "credits": cr})
    if not cvs:
        return {"ok": True, "candidate_fit": full["fit"], "cvs": [], "note": "No CV is filed yet. File a CV in the vault first."}
    usable = [c for c in cvs if c["allowed_for_task"]] or cvs
    usable.sort(key=lambda c: (-c["fit"], -(c["field_match"] or 0)))
    chosen = next((c for c in cvs if c["variant_id"] == variant_id), None) if variant_id else usable[0]
    rep_gaps, genuine = [], []
    for q in reqs:
        have, shown = full_cr.get(q["label"], 0.0), chosen["credits"].get(q["label"], 0.0)
        if have >= 0.3 and shown + 0.2 < have:
            others = [c["cv"] for c in cvs if c["credits"].get(q["label"], 0.0) >= have - 0.05 and c is not chosen]
            rep_gaps.append({"requirement": q["label"], "strength": q["strength"], "you_have": round(have, 2),
                             "this_cv_shows": round(shown, 2), "shown_in": others})
        elif have < 0.3:
            genuine.append({"requirement": q["label"], "strength": q["strength"]})
    additions = _greedy(conn, chosen, [q for q in reqs if q["label"] in {g["requirement"] for g in rep_gaps}], weights, embedder)
    for c in cvs:
        c.pop("credits")
    why = (f"{chosen['cv']} shows the most of what this posting asks for (fit {chosen['fit']} of your {full['fit']} overall)."
           if chosen is usable[0] else f"You chose {chosen['cv']}.")
    return {"ok": True, "opportunity": {"id": r["id"], "title": r["title"], "org": r["org"]},
            "candidate_fit": full["fit"], "candidate_band": full["band"], "eligibility": full["eligibility"]["state"],
            "posting_fields": [{"category": k, "label": C.label(k), "share": s}
                               for k, s in sorted((posting_dist or {}).items(), key=lambda kv: -kv[1])[:3]],
            "cvs": cvs, "recommended": chosen["cv"], "recommended_document_id": chosen["document_id"], "why": why,
            "representation_gaps": rep_gaps, "genuine_gaps": genuine, "suggested_additions": additions,
            "note": "Fits are heuristics. Representation gaps are things you have shown in another CV, not missing skills."}


def _greedy(conn, chosen: dict, gap_reqs: list[dict], weights: dict, embedder) -> list[dict]:
    if not gap_reqs:
        return []
    live = views.live_claims(conn)
    mine = [c for c in live if c["document_id"] == chosen["document_id"]]
    mine_keys = {(c["entity_id"], c["norm_hash"]) for c in mine}
    pool = [c for c in live if c["document_id"] != chosen["document_id"] and (c["entity_id"], c["norm_hash"]) not in mine_keys
            and c["claim_kind"] not in ("tool", "credential", "interest")]
    vecs = views.load(conn, "claim", [c["id"] for c in mine + pool])
    rvecs = {}
    if embedder is not None:
        try:
            rv = embedder.embed([q["label"] for q in gap_reqs])
            rvecs = {q["label"]: rv[i] for i, q in enumerate(gap_reqs)}
        except Exception:  # noqa: BLE001
            rvecs = {}
    cov = {c["id"]: {q["label"]: _coverage(conn, c, q, vecs.get(c["id"]), rvecs.get(q["label"])) for q in gap_reqs}
           for c in mine + pool}
    best = {q["label"]: max((cov[c["id"]][q["label"]] for c in mine), default=0.0) for q in gap_reqs}
    total_w = sum(weights[q["label"]] for q in gap_reqs)
    picked, used = [], 0
    for _ in range(GREEDY_K):
        def gain(c):
            g = sum(weights[q] * max(0.0, cov[c["id"]][q] - best[q]) for q in best) / total_w
            v = vecs.get(c["id"])
            red = max((float(v @ vecs[m["id"]]) for m in mine + [p["_row"] for p in picked] if m["id"] in vecs), default=0.0) \
                if v is not None else 0.0
            return g - REDUNDANCY * max(0.0, red - 0.8)
        cands = [c for c in pool if c["id"] not in {p["_row"]["id"] for p in picked} and used + len(c["original_text"]) <= CHAR_BUDGET]
        if not cands:
            break
        top = max(cands, key=gain)
        g = gain(top)
        if g < MIN_GAIN:
            break
        adds = [q for q in best if cov[top["id"]][q] > best[q] + 0.05]
        for q in best:
            best[q] = max(best[q], cov[top["id"]][q])
        used += len(top["original_text"])
        ent = conn.execute("SELECT name FROM cand_entities WHERE id=?", (top["entity_id"],)).fetchone() if top["entity_id"] else None
        picked.append({"_row": top, "quote": top["original_text"], "project_or_role": ent["name"] if ent else None,
                       "from_cv": label(conn, top["document_id"]), "adds": adds, "gain": round(g, 3)})
    covered = sum(weights[q] * best[q] for q in best) / total_w
    for p in picked:
        p.pop("_row")
    if picked:
        picked[-1]["coverage_after"] = round(covered, 3)
    return picked

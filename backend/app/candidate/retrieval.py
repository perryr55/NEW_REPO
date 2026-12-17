"""candidate_evidence: search what you have done, across all your CVs.

Four routes, each good at something different, fused by rank:
  keyword   BM25 over claims and their context headers (SQLite FTS5): exact
            names, numbers, acronyms ("CFA", "moot court", "545,000")
  claim     bge-m3 cosine to each claim vector: same meaning, other words
  entity    cosine to whole projects / roles (entity views), then their best
            claim: finds the right project when no single bullet says it all
  graph     skills named in the question -> knowledge-graph paths to claims,
            including more specific skills you have (inference, labelled)

Fusion is Reciprocal Rank Fusion (k = 60). Then:
  - collapse: the same bullet in three CVs is one result listing the three CVs;
  - diversity: Maximal Marginal Relevance (lambda = 0.7) so one project does not
    fill every slot;
  - parent expansion: each claim comes with its project or role and the CV
    versions that contain it (claim -> entity -> CV);
  - confidence: high when routes agree on the top result, low otherwise, with a
    hint instead of weak evidence dressed up as an answer.

Only original_text is quotable; context is returned separately and marked as
written by code.
"""
import json

import numpy as np

from app.candidate import graph, views
from app.candidate.vault import label
from app.retrieval.sparse import query_terms, to_fts_query
from app.skills.link import resolve, scan_all

RRF_K = 60
LAMBDA = 0.7


def _scope(conn, variant_id=None, include_history=False) -> set[str]:
    """Claim ids that may be returned: active versions (and carried entities),
    or every version when looking at history."""
    if include_history:
        sql, args = "SELECT c.id FROM cv_chunks c JOIN cv_documents d ON d.id=c.document_id WHERE c.level='claim' AND d.variant_id IS NOT NULL", []
        if variant_id:
            sql, args = sql + " AND d.variant_id=?", [variant_id]
        return {r[0] for r in conn.execute(sql, args)}
    live = views.live_claims(conn)
    if variant_id:
        docs = {r[0] for r in conn.execute("SELECT id FROM cv_documents WHERE variant_id=?", (variant_id,))}
        live = [r for r in live if r["document_id"] in docs]
    return {r["id"] for r in live}


def _rank(ids_scores: list[tuple[str, float]]) -> dict[str, int]:
    return {cid: i + 1 for i, (cid, _) in enumerate(sorted(ids_scores, key=lambda x: -x[1]))}


def search(conn, query: str, embedder=None, k: int = 8, variant_id: int | None = None, include_history: bool = False) -> dict:
    scope = _scope(conn, variant_id, include_history)
    if not scope:
        return {"ok": True, "results": [], "note": "No CV evidence yet: add a CV and file it."}
    routes: dict[str, dict[str, int]] = {}
    terms = query_terms(query)
    if terms:
        rows = conn.execute("SELECT chunk_id, bm25(cv_chunks_fts, 0.0, 0.5, 1.0) AS s FROM cv_chunks_fts "
                            "WHERE cv_chunks_fts MATCH ? ORDER BY s LIMIT 60", (to_fts_query(terms),)).fetchall()
        routes["keyword"] = _rank([(r["chunk_id"], -r["s"]) for r in rows if r["chunk_id"] in scope])
    qv = None
    if embedder is not None:
        try:
            qv = np.asarray(embedder.embed([query]), dtype=np.float32)[0]
        except Exception:  # noqa: BLE001 - meaning search is optional
            qv = None
    claim_vecs = views.load(conn, "claim", list(scope))
    if qv is not None and claim_vecs:
        routes["claim"] = _rank([(cid, float(v @ qv)) for cid, v in claim_vecs.items()][:10_000])
        ent_vecs = views.load(conn, "entity")
        top_ents = sorted(ent_vecs.items(), key=lambda kv: -float(kv[1] @ qv))[:5]
        best = []
        for eid, ev in top_ents:
            members = [r["id"] for r in conn.execute(
                "SELECT c.id FROM cv_chunks c JOIN cand_members m ON m.document_id=c.document_id AND m.entity_type=c.entity_type "
                "AND m.entity_key=c.entity_key WHERE m.entity_id=? AND c.level='claim'", (eid,)) if r["id"] in claim_vecs]
            if members:
                cbest = max(members, key=lambda c: float(claim_vecs[c] @ qv))
                best.append((cbest, float(ev @ qv)))
        routes["entity"] = _rank(best)
    sids = {m["skill_id"] for m in scan_all(query, conn)}
    if not sids:
        sids = {lk["skill_id"] for lk in resolve(query, conn=conn) if lk.get("decision") == "auto" and lk.get("skill_id")}
    paths = {}
    if sids:
        for p in graph.evidence_paths(conn, sorted(sids)):
            if p["claim_id"] in scope:
                paths.setdefault(p["claim_id"], p)
        routes["graph"] = _rank([(cid, p["score"]) for cid, p in paths.items()])
    fused: dict[str, float] = {}
    for ranks in routes.values():
        for cid, rk in ranks.items():
            fused[cid] = fused.get(cid, 0.0) + 1.0 / (RRF_K + rk)
    if not fused:
        return {"ok": True, "results": [], "routes": list(routes), "confidence": "none",
                "hint": "Nothing in your CVs matches. Try other words, or this may be a genuine gap."}
    rows = {r["id"]: r for r in conn.execute(
        f"SELECT c.*, m.entity_id FROM cv_chunks c LEFT JOIN cand_members m ON m.document_id=c.document_id "
        f"AND m.entity_type=c.entity_type AND m.entity_key=c.entity_key WHERE c.id IN ({','.join('?' * len(fused))})", list(fused))}
    groups: dict[tuple, list[str]] = {}
    for cid in sorted(fused, key=lambda c: -fused[c]):
        r = rows[cid]
        groups.setdefault((r["entity_id"] or f"loose:{r['document_id']}:{r['section_kind']}", r["norm_hash"]), []).append(cid)
    reps = [(ids[0], max(fused[i] for i in ids), ids) for ids in groups.values()]
    reps.sort(key=lambda x: -x[1])
    picked = []
    while reps and len(picked) < k:
        if qv is None or not picked:
            picked.append(reps.pop(0))
            continue
        def mmr(item):
            v = claim_vecs.get(item[0])
            if v is None:
                return item[1]
            red = max((float(v @ claim_vecs[p[0]]) for p in picked if p[0] in claim_vecs), default=0.0)
            return LAMBDA * item[1] * 60 - (1 - LAMBDA) * red
        best = max(reps, key=mmr)
        reps.remove(best)
        picked.append(best)
    results = []
    for cid, score, ids in picked:
        r = rows[cid]
        ent = conn.execute("SELECT name, etype FROM cand_entities WHERE id=?", (r["entity_id"],)).fetchone() if r["entity_id"] else None
        docs = sorted({rows[i]["document_id"] for i in ids})
        results.append({
            "claim_id": cid, "quote": r["original_text"], "kind": r["claim_kind"],
            "project_or_role": ent["name"] if ent else None, "entity_type": ent["etype"] if ent else None,
            "in_cvs": [label(conn, d) for d in docs], "section": r["section_heading"],
            "found_by": [name for name, ranks in routes.items() if any(i in ranks for i in ids)],
            "graph_path": paths[cid]["path"] if cid in paths else None,
            "inferred": bool(paths.get(cid, {}).get("inference")) and len([n for n, rk in routes.items() if cid in rk]) == 1,
            "context_written_by_code": r["context_text"], "score": round(score, 4)})
    top = results[0]
    confidence = "high" if len(top["found_by"]) >= 2 else "medium" if len(routes) == 1 else "low"
    return {"ok": True, "results": results, "routes": list(routes), "confidence": confidence,
            "hint": None if confidence != "low" else "Only one route found the top result; check it, or rephrase.",
            "note": "Quote only 'quote'. 'context_written_by_code' explains where it sits and is never a quote."}


def entity_card(conn, entity_id: str) -> dict:
    e = conn.execute("SELECT * FROM cand_entities WHERE id=?", (entity_id,)).fetchone()
    if e is None:
        return {"ok": False, "error": f"No entity {entity_id}."}
    members = conn.execute("SELECT * FROM cand_members WHERE entity_id=?", (entity_id,)).fetchall()
    claims, seen = [], set()
    for m in members:
        for c in conn.execute("SELECT * FROM cv_chunks WHERE document_id=? AND level='claim' AND entity_type=? AND entity_key=?",
                              (m["document_id"], m["entity_type"], m["entity_key"])):
            if c["norm_hash"] in seen:
                continue
            seen.add(c["norm_hash"])
            claims.append({"quote": c["original_text"], "kind": c["claim_kind"], "cv": label(conn, c["document_id"])})
    meta = conn.execute("SELECT meta FROM cv_views WHERE level='entity' AND owner_id=?", (entity_id,)).fetchone()
    return {"ok": True, "entity_id": entity_id, "name": e["name"], "kind": e["etype"], "withdrawn": bool(e["withdrawn"]),
            "names_used": sorted({m["entity_key"] for m in members}),
            "in_cvs": sorted({label(conn, m["document_id"]) for m in members}),
            "how_linked": [{"cv": label(conn, m["document_id"]), "name": m["entity_key"], "method": m["method"],
                            "probability": m["score"]} for m in members],
            "claims": claims, "fields": json.loads(meta["meta"]).get("domains") if meta else None}

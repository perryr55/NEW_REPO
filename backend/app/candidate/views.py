"""Multi-view representation of the candidate, all from bge-m3 (no training).

One vector for a whole person blurs a finance project, a research paper and a
debating prize together, and the specialised signal is lost. So the same person
is kept at several levels, each built from the level below:

  claim      one bullet with its context header        (embedded)
  entity     one canonical project / role, across CVs  (mean of its distinct claims)
  document   one CV version: what this CV emphasises   (mean of its distinct claims)
  domain     the person seen through one field         (attention pooling, below)
  candidate  the whole person                          (mean of entities + loose claims)

Domain views use attention pooling over claims with each field's description as
the query, so the "finance view" is a weighted mix of the claims that read most
like finance:

    a_i = softmax_i( cos(c_i, p_d) / tau ),   v_d = sum_i a_i c_i,   tau = 0.05

and the domain's strength is the mean of its five highest cosines, so a domain
with no real evidence is not inflated by the softmax.

Incremental: a claim's vector is cached by the hash of its embedded text. The
context header names the CV variant but not the version number, so an unchanged
bullet in version 4 reuses version 3's vector instead of being embedded again.
"""
import hashlib
import json
import time

import numpy as np

from app.candidate import categories as C
from app.candidate.chunking import embed_text
from app.retrieval.embeddings import from_blob, normalise, to_blob

TAU = 0.05
BATCH = 32


def _h(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()


def _put(conn, level: str, owner: str, model: str, vec, meta: dict) -> None:
    conn.execute("INSERT OR REPLACE INTO cv_views (level, owner_id, model, vec, meta, updated_at) VALUES (?,?,?,?,?,?)",
                 (level, str(owner), model, to_blob(vec), json.dumps(meta), int(time.time())))


def load(conn, level: str, owners=None) -> dict[str, np.ndarray]:
    sql, args = "SELECT owner_id, vec FROM cv_views WHERE level=?", [level]
    if owners is not None:
        owners = [str(o) for o in owners]
        if not owners:
            return {}
        sql += f" AND owner_id IN ({','.join('?' * len(owners))})"
        args += owners
    return {r["owner_id"]: from_blob(r["vec"]) for r in conn.execute(sql, args)}


def embed_claims(conn, doc_id: int, embedder) -> dict:
    """Vectors for one version's claims; unchanged text reuses the cache."""
    model = getattr(embedder, "model", "default")
    rows = conn.execute("SELECT * FROM cv_chunks WHERE document_id=? AND level IN ('claim','entity')", (doc_id,)).fetchall()
    texts = {r["id"]: embed_text(r) for r in rows}
    hashes = {cid: _h(f"{model}|{t}") for cid, t in texts.items()}
    cached = {r["text_hash"]: r["vec"] for r in conn.execute(
        f"SELECT text_hash, vec FROM cv_embed_cache WHERE text_hash IN ({','.join('?' * len(hashes))})",
        list(hashes.values()))} if hashes else {}
    todo = [cid for cid in texts if hashes[cid] not in cached]
    for i in range(0, len(todo), BATCH):
        part = todo[i:i + BATCH]
        vecs = normalise(np.asarray(embedder.embed([texts[c] for c in part]), dtype=np.float32))
        for cid, v in zip(part, vecs):
            conn.execute("INSERT OR REPLACE INTO cv_embed_cache (text_hash, model, vec, created_at) VALUES (?,?,?,?)",
                         (hashes[cid], model, to_blob(v), int(time.time())))
            cached[hashes[cid]] = to_blob(v)
    by_id = {r["id"]: r for r in rows}
    for cid in texts:
        r = by_id[cid]
        _put(conn, "claim" if r["level"] == "claim" else "occurrence", cid, model, from_blob(cached[hashes[cid]]),
             {"document_id": doc_id, "entity_key": r["entity_key"], "entity_type": r["entity_type"],
              "kind": r["claim_kind"], "norm_hash": r["norm_hash"]})
    return {"claims": len(texts), "embedded": len(todo), "reused": len(texts) - len(todo)}


def _mean(vs: list[np.ndarray]):
    return normalise(np.mean(np.stack(vs), axis=0))[0] if vs else None


def live_claims(conn, include_carried: bool = True) -> list:
    """Claims of active versions (and carried entities), one per distinct text
    per canonical entity, so a bullet repeated in four CVs counts once."""
    from app.candidate.vault import carried
    rows = conn.execute("SELECT c.*, m.entity_id FROM cv_chunks c JOIN cv_documents d ON d.id=c.document_id "
                        "LEFT JOIN cand_members m ON m.document_id=c.document_id AND m.entity_type=c.entity_type "
                        "AND m.entity_key=c.entity_key WHERE c.level='claim' AND d.state='active'").fetchall()
    if include_carried:
        for doc, keys in carried(conn).items():
            for et, ek in keys:
                rows += conn.execute("SELECT c.*, m.entity_id FROM cv_chunks c LEFT JOIN cand_members m ON "
                                     "m.document_id=c.document_id AND m.entity_type=c.entity_type AND m.entity_key=c.entity_key "
                                     "WHERE c.document_id=? AND c.level='claim' AND c.entity_type=? AND c.entity_key=?",
                                     (doc, et, ek)).fetchall()
    withdrawn = {r[0] for r in conn.execute("SELECT id FROM cand_entities WHERE withdrawn=1")}
    seen, out = set(), []
    for r in rows:
        if r["entity_id"] in withdrawn:
            continue
        key = (r["entity_id"] or f"loose:{r['section_kind']}", r["norm_hash"])
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


def refresh(conn, embedder) -> dict:
    """Rebuild entity, document, domain and candidate views from claim vectors."""
    model = getattr(embedder, "model", "default")
    claims = live_claims(conn)
    vec = load(conn, "claim", [r["id"] for r in claims])
    claims = [r for r in claims if r["id"] in vec]
    conn.execute("DELETE FROM cv_views WHERE level IN ('entity','document','domain','candidate')")
    by_entity: dict[str, list] = {}
    for r in claims:
        if r["entity_id"]:
            by_entity.setdefault(r["entity_id"], []).append(vec[r["id"]])
    occ = load(conn, "occurrence")
    for eid in [r[0] for r in conn.execute("SELECT id FROM cand_entities WHERE withdrawn=0")]:
        vs = by_entity.get(eid)
        if not vs:      # an entity with no bullet of its own: use its block's vector
            vs = [occ[c["id"]] for c in conn.execute(
                "SELECT c.id FROM cv_chunks c JOIN cand_members m ON m.document_id=c.document_id AND m.entity_type=c.entity_type "
                "AND m.entity_key=c.entity_key WHERE c.level='entity' AND m.entity_id=?", (eid,)) if c["id"] in occ]
        if vs:
            ev = _mean(vs)
            doms = [d for d in top_emphasis(C.distribution(ev, embedder), 2) if d["share"] >= 0.2]
            _put(conn, "entity", eid, model, ev, {"claims": len(vs), "domains": doms})
    for d in [r[0] for r in conn.execute("SELECT id FROM cv_documents WHERE variant_id IS NOT NULL")]:
        own = {}
        for r in conn.execute("SELECT id, norm_hash FROM cv_chunks WHERE document_id=? AND level='claim'", (d,)):
            own.setdefault(r["norm_hash"], r["id"])
        dv = load(conn, "claim", list(own.values()))
        if dv:
            v = _mean(list(dv.values()))
            _put(conn, "document", d, model, v, {"claims": len(dv), "emphasis": top_emphasis(C.distribution(v, embedder))})
    if not claims:
        return {"claims": 0}
    M = np.stack([vec[r["id"]] for r in claims])
    keys, protos = C.prototypes(embedder)
    sims = M @ protos.T                                  # claims x domains
    for j, key in enumerate(keys):
        col = sims[:, j]
        a = np.exp((col - col.max()) / TAU)
        a /= a.sum()
        strength = float(np.mean(np.sort(col)[-5:]))
        top = [claims[i]["id"] for i in np.argsort(-col)[:3]]
        _put(conn, "domain", key, model, normalise(a @ M)[0], {"strength": round(strength, 3), "top_claims": top})
    ents = load(conn, "entity")
    loose = [vec[r["id"]] for r in claims if not r["entity_id"]]
    cand = _mean(list(ents.values()) + loose)
    if cand is not None:
        _put(conn, "candidate", "me", model, cand, {"entities": len(ents), "loose_claims": len(loose),
                                                    "emphasis": top_emphasis(C.distribution(cand, embedder))})
    return {"claims": len(claims), "entities": len(ents)}


def top_emphasis(dist: dict, k: int = 4) -> list[dict]:
    return [{"category": c, "label": C.label(c), "share": s} for c, s in sorted(dist.items(), key=lambda kv: -kv[1])[:k]]


def domains(conn) -> list[dict]:
    """The person through each field, strongest first, with the claims that carry it."""
    out = []
    for r in conn.execute("SELECT owner_id, meta FROM cv_views WHERE level='domain'"):
        m = json.loads(r["meta"])
        out.append({"category": r["owner_id"], "label": C.label(r["owner_id"]), "strength": m["strength"],
                    "top_claims": m["top_claims"]})
    return sorted(out, key=lambda x: -x["strength"])

"""After a CV version is filed and its facts are verified, bring everything else
in line, in this order:

  1. contextual chunks      (chunking.py)   document > section > entity > claim
  2. claim vectors          (views.py)      cached: unchanged bullets are not re-embedded
  3. entity resolution      (resolve.py)    link projects/roles to canonical entities
  4. version diff           (changes.py)    added / modified / removed vs the parent
  5. which facts are used   (vault.py)      park the old version, carry what was left out
  6. multi-view vectors     (views.py)      entity, document, domain, candidate
  7. conflicts              (changes.py)    metrics and proficiency, checked by code
  8. knowledge graph        (graph.py)      nodes and edges; retract what no longer holds

Every step is deterministic except the embeddings; without Ollama, steps 2 and
6 are skipped and resolution falls back to names, shared things and dates.
"""
import json

from app.candidate import categories as C
from app.candidate import changes, chunking, graph, resolve, vault, views


def refresh(conn, doc_id: int, embedder=None) -> dict:
    doc = conn.execute("SELECT d.*, v.name AS vname, v.category, v.custom_label FROM cv_documents d "
                       "LEFT JOIN cv_variants v ON v.id=d.variant_id WHERE d.id=?", (doc_id,)).fetchone()
    if doc is None:
        return {"ok": False, "error": f"No CV document {doc_id}."}
    if doc["variant_id"] is None:
        return {"ok": True, "needs_filing": True,
                "note": "Not filed yet: ask the user which CV this is and its category, then call cvs(action='file')."}
    report = {"ok": True, "cv": vault.label(conn, doc_id)}
    facts = [dict(r) | {"value": json.loads(r["value"]) if r["value"] else None}
             for r in conn.execute("SELECT * FROM profile_facts WHERE document_id=?", (doc_id,))]
    with conn:
        rows = chunking.build(dict(doc), facts, f"{doc['vname']} ({C.label(doc['category'], doc['custom_label'])})")
        chunking.save(conn, doc_id, rows)
        report["chunks"] = {lv: sum(1 for r in rows if r["level"] == lv) for lv in ("section", "entity", "claim")}
        if embedder is not None:
            try:
                report["embeddings"] = views.embed_claims(conn, doc_id, embedder)
            except Exception as e:  # noqa: BLE001 - Ollama down: keep going without vectors
                report["embeddings"] = {"error": str(e)[:120]}
                embedder = None
        report["resolution"] = resolve.resolve_document(conn, doc_id, views.load(conn, "occurrence"))
        report["changes"] = changes.diff(conn, doc_id)
        vault.sync_activity(conn)
        if embedder is not None:
            report["views"] = views.refresh(conn, embedder)
        report["conflicts"] = changes.detect(conn)
        report["graph"] = graph.rebuild(conn)
    report["to_review"] = {"same_project_questions": len(resolve.review_pairs(conn)),
                           "left_out_questions": len(changes.removals(conn)),
                           "conflicts": len(changes.conflicts(conn))}
    return report


def after_decision(conn, embedder=None) -> dict:
    """After the user answers a question (same project? keep? which value?):
    re-derive what is used, the views, conflicts and the graph."""
    with conn:
        vault.sync_activity(conn)
        if embedder is not None:
            try:
                views.refresh(conn, embedder)
            except Exception:  # noqa: BLE001
                pass
        found = changes.detect(conn)
        g = graph.rebuild(conn)
    return {"conflicts": found, "graph": g}


def refresh_all(conn, embedder=None) -> dict:
    out = {}
    for d in [r[0] for r in conn.execute("SELECT id FROM cv_documents WHERE variant_id IS NOT NULL ORDER BY variant_id, version_no")]:
        out[d] = refresh(conn, d, embedder).get("to_review")
    return out


def review(conn) -> list[dict]:
    """Everything about multiple CVs that waits for the user, in one list."""
    items = []
    for p in resolve.review_pairs(conn):
        items.append({"kind": "same_project", "id": p["pair_id"],
                      "question": f"Is '{p['this']}' the same {p['kind']} as '{p['other']}'?"
                                  + (" (their dates do not overlap)" if p["dates_disagree"] else ""),
                      "detail": p})
    for r in changes.removals(conn):
        items.append({"kind": "left_out", "id": r["change_id"], "question": r["question"], "detail": r})
    for c in changes.conflicts(conn):
        items.append({"kind": c["kind"], "id": c["conflict_id"], "question": c["question"], "detail": c})
    for u in vault.unfiled(conn):
        if u["has_facts"]:
            items.append({"kind": "unfiled", "id": u["document_id"],
                          "question": f"Which CV is '{u['filename'] or 'the pasted CV'}', and what is it for (category)?",
                          "detail": u})
    return items

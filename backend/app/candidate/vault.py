"""The CV vault: several CVs, each with its own version history.

Two different things are kept apart, like branches and commits in Git:
  variant  a CV for one purpose ("Finance CV", "Research CV"), with a category
           the USER chose (categories.py; any field, not only engineering);
  version  one upload of that CV. A new upload of the Finance CV is version 3
           of the same variant, revising version 2 (parent_id).

Exactly one version per variant is active. What the profile knows is the union
of the active versions of all variants, plus anything left out of a newer
version that the user has not withdrawn ("omission is not deletion",
changes.py). Facts of archived versions are parked, not deleted, so rolling back
to an older version restores exactly what it said.

Hermes never files a CV on its own: load_cv returns category suggestions and
the variants it might belong to, and the user chooses.
"""
import json
import re
import time

from rapidfuzz import fuzz

from app.candidate import categories as C

USE_FOR = ("all", "jobs", "research", "outreach", "letters")


class VaultError(ValueError):
    pass


def _now() -> int:
    return int(time.time())


# ---------------- variants ----------------

def create_variant(conn, name: str, category: str, custom_label: str | None = None, use_for=None) -> int:
    name = (name or "").strip()
    if not name:
        raise VaultError("Give the CV a name, for example 'Finance CV' or 'Research CV'.")
    if not C.valid(category):
        raise VaultError(f"Unknown category '{category}'. Choose one of: {', '.join(C.KEYS)}, or 'other' with your own label.")
    if category == "other" and not (custom_label or "").strip():
        raise VaultError("For 'other', say in a few words what this CV is for (custom_label).")
    if conn.execute("SELECT 1 FROM cv_variants WHERE lower(name)=lower(?)", (name,)).fetchone():
        raise VaultError(f"There is already a CV called '{name}'. Add this as a new version of it, or pick another name.")
    kinds = _use_for(use_for)
    cur = conn.execute("INSERT INTO cv_variants (name, category, custom_label, use_for, created_at) VALUES (?,?,?,?,?)",
                       (name, category, (custom_label or "").strip() or None, json.dumps(kinds), _now()))
    return cur.lastrowid


def _use_for(use_for) -> list[str]:
    kinds = [use_for] if isinstance(use_for, str) else list(use_for or ["all"])
    kinds = [k for k in kinds if k in USE_FOR] or ["all"]
    return ["all"] if "all" in kinds else sorted(set(kinds))


def update_variant(conn, variant_id: int, name=None, category=None, custom_label=None, use_for=None) -> dict:
    row = conn.execute("SELECT * FROM cv_variants WHERE id=?", (variant_id,)).fetchone()
    if row is None:
        raise VaultError(f"No CV variant {variant_id}.")
    if category is not None and not C.valid(category):
        raise VaultError(f"Unknown category '{category}'.")
    if name and conn.execute("SELECT 1 FROM cv_variants WHERE lower(name)=lower(?) AND id<>?", (name, variant_id)).fetchone():
        raise VaultError(f"There is already a CV called '{name}'.")
    conn.execute("UPDATE cv_variants SET name=coalesce(?, name), category=coalesce(?, category), "
                 "custom_label=coalesce(?, custom_label), use_for=coalesce(?, use_for) WHERE id=?",
                 (name, category, custom_label, json.dumps(_use_for(use_for)) if use_for is not None else None, variant_id))
    return {"ok": True}


def allowed(conn, variant_id: int, task: str) -> bool:
    row = conn.execute("SELECT use_for FROM cv_variants WHERE id=?", (variant_id,)).fetchone()
    kinds = json.loads(row["use_for"]) if row else ["all"]
    return "all" in kinds or task in kinds


# ---------------- versions ----------------

def label(conn, doc_id: int) -> str:
    r = conn.execute("SELECT d.version_no, d.label, d.filename, v.name, v.category, v.custom_label FROM cv_documents d "
                     "LEFT JOIN cv_variants v ON v.id=d.variant_id WHERE d.id=?", (doc_id,)).fetchone()
    if r is None or r["name"] is None:
        return f"CV #{doc_id} (not filed yet)"
    return f"{r['name']} v{r['version_no']} ({C.label(r['category'], r['custom_label'])})"


def active_docs(conn, variant_id: int | None = None) -> list[int]:
    sql, args = "SELECT d.id FROM cv_documents d JOIN cv_variants v ON v.id=d.variant_id WHERE d.state='active' AND v.archived=0", []
    if variant_id is not None:
        sql, args = sql + " AND d.variant_id=?", [variant_id]
    return [r[0] for r in conn.execute(sql, args)]


def _lines(text: str) -> set[str]:
    return {re.sub(r"\W+", " ", ln.lower()).strip() for ln in (text or "").splitlines() if len(ln.strip()) >= 16}


def lineage_suggestions(conn, doc_id: int) -> list[dict]:
    """Which existing CV this upload most likely updates: shared lines (Jaccard)
    and file-name similarity. A suggestion only; the user decides."""
    doc = conn.execute("SELECT * FROM cv_documents WHERE id=?", (doc_id,)).fetchone()
    mine = _lines(doc["text"])
    out = []
    for v in conn.execute("SELECT * FROM cv_variants WHERE archived=0"):
        act = conn.execute("SELECT * FROM cv_documents WHERE variant_id=? AND state='active'", (v["id"],)).fetchone()
        if act is None or act["id"] == doc_id:
            continue
        theirs = _lines(act["text"])
        jac = len(mine & theirs) / max(1, len(mine | theirs))
        name_sim = fuzz.token_set_ratio(doc["filename"] or "", act["filename"] or "") / 100 if doc["filename"] and act["filename"] else 0
        score = round(max(jac, 0.8 * name_sim if name_sim >= 0.85 else 0.0), 3)
        out.append({"variant_id": v["id"], "name": v["name"], "category": C.label(v["category"], v["custom_label"]),
                    "active_version": act["version_no"], "shared_lines": round(jac, 3), "same_file_name": name_sim >= 0.85,
                    "likely_update": jac >= 0.35 or name_sim >= 0.85, "score": score})
    return sorted(out, key=lambda x: -x["score"])


def file(conn, doc_id: int, category: str | None = None, variant_id: int | None = None, new_name: str | None = None,
         custom_label: str | None = None, label_text: str | None = None, use_for=None) -> dict:
    """Put an uploaded CV in the vault: as the next version of an existing CV
    (variant_id) or as a new CV (new_name + category)."""
    doc = conn.execute("SELECT * FROM cv_documents WHERE id=?", (doc_id,)).fetchone()
    if doc is None:
        raise VaultError(f"No CV document {doc_id}. Load it first.")
    if doc["variant_id"] is not None:
        raise VaultError(f"This upload is already filed as {label(conn, doc_id)}.")
    with conn:
        if variant_id is None:
            if not category:
                raise VaultError("Ask the user which category this CV is for before filing it.")
            variant_id = create_variant(conn, new_name or f"{C.label(category, custom_label)} CV", category, custom_label, use_for)
        elif conn.execute("SELECT 1 FROM cv_variants WHERE id=?", (variant_id,)).fetchone() is None:
            raise VaultError(f"No CV variant {variant_id}.")
        elif category:
            update_variant(conn, variant_id, category=category, custom_label=custom_label)
        prev = conn.execute("SELECT id, version_no FROM cv_documents WHERE variant_id=? AND state='active'", (variant_id,)).fetchone()
        n = (conn.execute("SELECT max(version_no) FROM cv_documents WHERE variant_id=?", (variant_id,)).fetchone()[0] or 0) + 1
        conn.execute("UPDATE cv_documents SET state='archived' WHERE variant_id=? AND state='active'", (variant_id,))
        conn.execute("UPDATE cv_documents SET variant_id=?, version_no=?, parent_id=?, state='active', label=?, filed_at=? "
                     "WHERE id=?", (variant_id, n, prev["id"] if prev else None, label_text, _now(), doc_id))
        sync_activity(conn)
    return {"ok": True, "document_id": doc_id, "variant_id": variant_id, "version": n,
            "revises": prev["id"] if prev else None, "label": label(conn, doc_id)}


def set_active(conn, doc_id: int) -> dict:
    """Make an older (or newer) version the one in use: a rollback."""
    doc = conn.execute("SELECT * FROM cv_documents WHERE id=?", (doc_id,)).fetchone()
    if doc is None or doc["variant_id"] is None:
        raise VaultError("That CV is not filed in the vault yet.")
    with conn:
        conn.execute("UPDATE cv_documents SET state='archived' WHERE variant_id=? AND state='active'", (doc["variant_id"],))
        conn.execute("UPDATE cv_documents SET state='active' WHERE id=?", (doc_id,))
        sync_activity(conn)
    return {"ok": True, "active": label(conn, doc_id)}


def archive_variant(conn, variant_id: int) -> dict:
    with conn:
        conn.execute("UPDATE cv_variants SET archived=1 WHERE id=?", (variant_id,))
        conn.execute("UPDATE cv_documents SET state='archived' WHERE variant_id=?", (variant_id,))
        sync_activity(conn)
    return {"ok": True}


# ---------------- which facts are in use ----------------

def _park(conn, doc_ids: list[int]) -> None:
    for d in doc_ids:
        for kind, table in (("fact", "profile_facts"), ("mention", "skill_mentions")):
            for r in conn.execute(f"SELECT id FROM {table} WHERE document_id=? AND active=1 AND source='cv'", (d,)):
                conn.execute("INSERT OR IGNORE INTO cv_parked (kind, item_id, document_id) VALUES (?,?,?)", (kind, r[0], d))
            conn.execute(f"UPDATE {table} SET active=0 WHERE document_id=? AND source='cv' AND id IN "
                         "(SELECT item_id FROM cv_parked WHERE kind=?)", (d, kind))


def _unpark(conn, doc_id: int, entity_keys: set | None = None) -> None:
    for kind, table in (("fact", "profile_facts"), ("mention", "skill_mentions")):
        rows = conn.execute(f"SELECT p.item_id, t.entity_type, t.entity_key FROM cv_parked p JOIN {table} t ON t.id=p.item_id "
                            "WHERE p.kind=? AND p.document_id=?", (kind, doc_id)).fetchall()
        for r in rows:
            if entity_keys is not None and (r["entity_type"], r["entity_key"]) not in entity_keys:
                continue
            conn.execute(f"UPDATE {table} SET active=1 WHERE id=?", (r["item_id"],))
            conn.execute("DELETE FROM cv_parked WHERE kind=? AND item_id=?", (kind, r["item_id"]))


def carried(conn) -> dict[int, set]:
    """Entities of archived versions still in the profile: left out of a newer
    version, not withdrawn by the user, and not described by an active version."""
    out: dict[int, set] = {}
    for r in conn.execute(
            "SELECT DISTINCT m.document_id, m.entity_type, m.entity_key FROM cv_changes c "
            "JOIN cand_members m ON m.entity_id=c.entity_id AND m.document_id=c.parent_id "
            "JOIN cand_entities e ON e.id=c.entity_id "
            "WHERE c.kind='removed' AND c.decision IN ('pending','keep') AND e.withdrawn=0"):
        live = conn.execute("SELECT 1 FROM cand_members m JOIN cv_documents d ON d.id=m.document_id "
                            "WHERE m.entity_id=(SELECT entity_id FROM cand_members WHERE document_id=? AND entity_type=? AND entity_key=?) "
                            "AND d.state='active'", (r["document_id"], r["entity_type"], r["entity_key"])).fetchone()
        if not live:
            out.setdefault(r["document_id"], set()).add((r["entity_type"], r["entity_key"]))
    return out


def sync_activity(conn) -> None:
    """Facts in use = active versions + carried entities; everything else of a
    filed CV is parked. Unfiled uploads keep the old single-CV behaviour."""
    archived = [r[0] for r in conn.execute("SELECT id FROM cv_documents WHERE state='archived'")]
    for d in [r[0] for r in conn.execute("SELECT id FROM cv_documents WHERE state='active'")]:
        _unpark(conn, d)
    _park(conn, archived)
    for d, keys in carried(conn).items():
        _unpark(conn, d, keys)
    withdrawn = conn.execute("SELECT m.document_id, m.entity_type, m.entity_key FROM cand_members m "
                             "JOIN cand_entities e ON e.id=m.entity_id WHERE e.withdrawn=1").fetchall()
    for r in withdrawn:
        for table in ("profile_facts", "skill_mentions"):
            conn.execute(f"UPDATE {table} SET active=0 WHERE document_id=? AND entity_type=? AND entity_key=? AND source='cv'",
                         (r["document_id"], r["entity_type"], r["entity_key"]))


# ---------------- reading the vault ----------------

def variants(conn, include_archived: bool = False) -> list[dict]:
    out = []
    for v in conn.execute("SELECT * FROM cv_variants" + ("" if include_archived else " WHERE archived=0") + " ORDER BY id"):
        versions = []
        for d in conn.execute("SELECT id, version_no, state, label, filename, filed_at, loaded_at, parent_id, sha256 "
                              "FROM cv_documents WHERE variant_id=? ORDER BY version_no DESC", (v["id"],)):
            counts = {r["level"]: r["n"] for r in conn.execute(
                "SELECT level, COUNT(*) AS n FROM cv_chunks WHERE document_id=? GROUP BY level", (d["id"],))}
            changes = {r["kind"]: r["n"] for r in conn.execute(
                "SELECT kind, COUNT(*) AS n FROM cv_changes WHERE document_id=? GROUP BY kind", (d["id"],))}
            versions.append({"document_id": d["id"], "version": d["version_no"], "state": d["state"], "label": d["label"],
                             "filename": d["filename"], "filed_at": d["filed_at"], "loaded_at": d["loaded_at"],
                             "revises": d["parent_id"], "sha256": d["sha256"][:12], "entities": counts.get("entity", 0),
                             "claims": counts.get("claim", 0), "changes": changes})
        emph = conn.execute("SELECT meta FROM cv_views WHERE level='document' AND owner_id=?",
                            (str(next((x["document_id"] for x in versions if x["state"] == "active"), -1)),)).fetchone()
        out.append({"variant_id": v["id"], "name": v["name"], "category": v["category"],
                    "category_label": C.label(v["category"], v["custom_label"]), "use_for": json.loads(v["use_for"]),
                    "archived": bool(v["archived"]), "versions": versions,
                    "active_document_id": next((x["document_id"] for x in versions if x["state"] == "active"), None),
                    "emphasis": (json.loads(emph["meta"]).get("emphasis") if emph else None)})
    return out


def unfiled(conn) -> list[dict]:
    return [{"document_id": r["id"], "filename": r["filename"], "loaded_at": r["loaded_at"],
             "has_facts": bool(conn.execute("SELECT 1 FROM profile_facts WHERE document_id=? LIMIT 1", (r["id"],)).fetchone())}
            for r in conn.execute("SELECT id, filename, loaded_at FROM cv_documents WHERE variant_id IS NULL ORDER BY id DESC")]


# ---------------- applications ----------------

def snapshot(conn, opportunity_id: str, doc_id: int, letter_id: int | None = None) -> dict:
    d = conn.execute("SELECT d.sha256, d.version_no, v.name FROM cv_documents d LEFT JOIN cv_variants v ON v.id=d.variant_id "
                     "WHERE d.id=?", (doc_id,)).fetchone()
    if d is None:
        raise VaultError(f"No CV document {doc_id}.")
    conn.execute("INSERT INTO application_snapshots (opportunity_id, document_id, sha256, variant_name, version_no, letter_id, "
                 "recorded_at) VALUES (?,?,?,?,?,?,?)", (opportunity_id, doc_id, d["sha256"], d["name"], d["version_no"],
                                                         letter_id, _now()))
    conn.commit()
    return {"ok": True, "sent_with": label(conn, doc_id)}


def snapshot_for(conn, opportunity_id: str) -> dict | None:
    r = conn.execute("SELECT * FROM application_snapshots WHERE opportunity_id=? ORDER BY id DESC LIMIT 1",
                     (opportunity_id,)).fetchone()
    if r is None:
        return None
    same = conn.execute("SELECT sha256 FROM cv_documents WHERE id=?", (r["document_id"],)).fetchone()
    return {"document_id": r["document_id"], "label": label(conn, r["document_id"]), "recorded_at": r["recorded_at"],
            "unchanged_since": bool(same and same["sha256"] == r["sha256"])}

"""ESCO: the open skills and occupations taxonomy, imported locally.

ESCO v1.2.1 (European Commission, free to reuse) has about 13,900 skills and
knowledge concepts and 3,039 occupations, with alternative labels, a skill
hierarchy and, for every occupation, its essential and optional skills. It is
the backbone for any field (consulting, product, marketing, law, health...);
the small curated catalogue in catalog.py only adds fine-grained tech names and
ambiguity rules that ESCO lacks.

Download (once): ESCO portal > Download > ESCO dataset v1.2.1, CSV, English.
Unzip into backend/data/esco/, then from backend/:
    python -m app.skills.esco import      # reads the CSVs into SQLite (about a minute)
    python -m app.skills.esco index       # embeds labels with bge-m3 (resumable; minutes)
    python -m app.skills.esco status
Column names are detected, not assumed, so small format changes between
versions do not break the import; a missing column is reported by name.
"""
import csv
import json
import math
import re
import sqlite3
import sys
import time
from pathlib import Path

import numpy as np

from app.core import config
from app.profile.textmap import normalise

ESCO_DIR = config.DATA_DIR / "esco"
SINGLE_WORD_STOP = {
    "english", "order", "present", "lead", "report", "support", "service", "process", "test", "model", "control",
    "plan", "train", "record", "draft", "case", "project", "team", "work", "data", "time", "use", "build", "run",
    "care", "sale", "sales", "design", "research", "development", "management", "analysis", "teaching", "writing",
    "reading", "listening", "speaking", "planning", "training", "learning", "operations", "communication", "science",
    "engineering", "mathematics", "physics", "chemistry", "biology", "economics", "finance", "marketing", "law",
}


class EscoMissing(RuntimeError):
    pass


def _short(uri: str) -> str:
    return "esco:" + uri.rstrip("/").rsplit("/", 1)[-1]


def _find(folder: Path, stem: str) -> Path:
    hits = sorted(folder.rglob(f"{stem}_*.csv")) + sorted(folder.rglob(f"{stem}.csv"))
    if not hits:
        raise EscoMissing(f"{stem}_en.csv not found in {folder}. Download the ESCO CSV package (English) and unzip it there.")
    return hits[0]


def _rows(path: Path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        yield from csv.DictReader(f)


def _col(header, *names, required=True):
    low = {h.lower().replace(" ", ""): h for h in header}
    for n in names:
        if n.lower() in low:
            return low[n.lower()]
    if required:
        raise EscoMissing(f"Column {names[0]} not found; columns are {list(header)}")
    return None


def _labels(cell: str | None) -> list[str]:
    return [x.strip() for x in re.split(r"\n|\|", cell or "") if x.strip()]


def import_csv(conn: sqlite3.Connection, folder: Path = ESCO_DIR) -> dict:
    t0 = time.time()
    counts = {}
    with conn:
        for t in ("esco_concepts", "esco_labels", "esco_broader", "esco_occupation_skills"):
            conn.execute(f"DELETE FROM {t}")

        def concepts(path, kind_of):
            rows = _rows(path)
            first = next(rows, None)
            if first is None:
                return 0
            h = list(first.keys())
            c_uri, c_pref = _col(h, "conceptUri"), _col(h, "preferredLabel")
            c_alt, c_desc = _col(h, "altLabels", required=False), _col(h, "description", required=False)
            c_type, c_reuse = _col(h, "skillType", required=False), _col(h, "reuseLevel", required=False)
            n = 0
            for r in [first, *rows]:
                cid = _short(r[c_uri])
                alts = _labels(r.get(c_alt)) if c_alt else []
                kind = kind_of(r.get(c_type) if c_type else None)
                conn.execute("INSERT OR REPLACE INTO esco_concepts (id, uri, kind, label, alt_labels, description, reuse_level) "
                             "VALUES (?, ?, ?, ?, ?, ?, ?)",
                             (cid, r[c_uri], kind, r[c_pref].strip(), json.dumps(alts),
                              (r.get(c_desc) or "")[:600] if c_desc else "", r.get(c_reuse) if c_reuse else None))
                if kind != "occupation":
                    for label, pref in [(r[c_pref], 1), *[(a, 0) for a in alts]]:
                        for key in {normalise(label), normalise(re.sub(r"\s*\(.*?\)", "", label))}:
                            if key:
                                conn.execute("INSERT INTO esco_labels (norm, id, preferred, words) VALUES (?, ?, ?, ?)",
                                             (key, cid, pref, len(key.split())))
                n += 1
            return n

        counts["skills"] = concepts(_find(folder, "skills"),
                                    lambda t: "knowledge" if t and "knowledge" in t.lower() else "skill")
        counts["groups"] = concepts(_find(folder, "skillGroups"), lambda t: "group")
        counts["occupations"] = concepts(_find(folder, "occupations"), lambda t: "occupation")

        rows = _rows(_find(folder, "broaderRelationsSkillPillar"))
        first = next(rows)
        h = list(first.keys())
        c_child, c_parent = _col(h, "conceptUri"), _col(h, "broaderUri")
        conn.executemany("INSERT OR IGNORE INTO esco_broader (child, parent) VALUES (?, ?)",
                         ((_short(r[c_child]), _short(r[c_parent])) for r in [first, *rows]))
        counts["broader"] = conn.execute("SELECT COUNT(*) FROM esco_broader").fetchone()[0]

        rows = _rows(_find(folder, "occupationSkillRelations"))
        first = next(rows)
        h = list(first.keys())
        c_occ, c_rel, c_skill = _col(h, "occupationUri"), _col(h, "relationType"), _col(h, "skillUri")
        conn.executemany("INSERT OR IGNORE INTO esco_occupation_skills (occupation_id, skill_id, relation) VALUES (?, ?, ?)",
                         ((_short(r[c_occ]), _short(r[c_skill]), "essential" if "essential" in r[c_rel].lower() else "optional")
                          for r in [first, *rows]))
        counts["occupation_skills"] = conn.execute("SELECT COUNT(*) FROM esco_occupation_skills").fetchone()[0]
        conn.execute("INSERT OR REPLACE INTO esco_meta (key, value) VALUES ('imported', ?)",
                     (json.dumps({**counts, "folder": str(folder), "at": int(time.time())}),))
    clear_caches()
    counts["seconds"] = round(time.time() - t0, 1)
    return counts


def available(conn) -> bool:
    try:
        return conn.execute("SELECT 1 FROM esco_concepts LIMIT 1").fetchone() is not None
    except sqlite3.OperationalError:
        return False


def concept_text(row) -> str:
    return f"{row['label']}: {(row['description'] or '')[:200]}"


def index(conn, embedder, batch: int = 64, limit: int | None = None, progress=print) -> int:
    """Embed ESCO skills, knowledge and groups not embedded yet. Commits each batch,
    so it can be stopped and resumed."""
    rows = conn.execute(
        "SELECT c.id, c.label, c.description FROM esco_concepts c LEFT JOIN skill_embeddings e "
        "ON e.skill_id = c.id AND e.model = ? WHERE c.kind != 'occupation' AND e.skill_id IS NULL",
        (embedder.model,)).fetchall()
    rows = rows[:limit] if limit else rows
    t0, done = time.time(), 0
    for i in range(0, len(rows), batch):
        part = rows[i:i + batch]
        vecs = embedder.embed([concept_text(r) for r in part])
        conn.executemany("INSERT OR REPLACE INTO skill_embeddings (skill_id, model, text_hash, vector) VALUES (?, ?, 'esco', ?)",
                         ((r["id"], embedder.model, np.asarray(v, dtype=np.float32).tobytes()) for r, v in zip(part, vecs)))
        conn.commit()
        done += len(part)
        rate = done / max(time.time() - t0, 1e-6)
        progress(f"embedded {done}/{len(rows)}  ({rate:.0f}/s, about {(len(rows) - done) / max(rate, 1e-6) / 60:.1f} min left)")
    clear_caches()
    return done


# ---------------- lookups (cached per process; the MCP server is long-lived) ----------------

_CACHE = {}


def clear_caches():
    _CACHE.clear()


def concept(conn, cid: str) -> dict | None:
    r = conn.execute("SELECT * FROM esco_concepts WHERE id=?", (cid,)).fetchone()
    return dict(r) if r else None


def _db_path(conn) -> str:
    return conn.execute("PRAGMA database_list").fetchone()[2]


def _graph(conn) -> dict:
    key = ("graph", _db_path(conn))
    if key not in _CACHE:
        parents = {}
        for child, parent in conn.execute("SELECT child, parent FROM esco_broader"):
            parents.setdefault(child, []).append(parent)
        kinds = dict(conn.execute("SELECT id, kind FROM esco_concepts"))
        _CACHE[key] = {"parents": parents, "kinds": kinds}
    return _CACHE[key]


def ancestors(conn, cid: str) -> dict[str, int]:
    parents = _graph(conn)["parents"]
    out, frontier = {}, [(p, 1) for p in parents.get(cid, [])]
    while frontier:
        sid, d = frontier.pop(0)
        if sid in out and out[sid] <= d:
            continue
        out[sid] = d
        frontier += [(p, d + 1) for p in parents.get(sid, [])]
    return out


def group_depth(conn, cid: str) -> int:
    """Distance from the top of the hierarchy (0 = a pillar such as 'skills')."""
    a = ancestors(conn, cid)
    return max(a.values()) if a else 0


def kind(conn, cid: str) -> str | None:
    return _graph(conn)["kinds"].get(cid)


def exact(conn, text: str) -> list[str]:
    key = normalise(text)
    rows = conn.execute("SELECT id, preferred FROM esco_labels WHERE norm=? ORDER BY preferred DESC", (key,)).fetchall()
    ids = []
    for r in rows:
        if r["id"] not in ids:
            ids.append(r["id"])
    return ids


def _variants(key: str) -> list[str]:
    """The phrase as written, then with the first word's -ed/-ing and the last word's
    plural removed, since ESCO labels use base forms ("conducted market research" ->
    "conduct market research", "business cases" -> "business case")."""
    words = key.split()
    firsts = [words[0]]
    w = words[0]
    if w.endswith("ed") and len(w) > 4:
        firsts += [w[:-2], w[:-1]]
    if w.endswith("ing") and len(w) > 5:
        firsts += [w[:-3], w[:-3] + "e"]
    lasts = [words[-1]] if len(words) > 1 else [None]
    if len(words) > 1 and words[-1].endswith("s") and len(words[-1]) > 3:
        lasts.append(words[-1][:-1])
    out = []
    for f in firsts:
        for last in lasts:
            v = " ".join([f, *words[1:-1], last] if last else [f])
            if v not in out:
                out.append(v)
    return out


def scan(conn, text: str) -> list[dict]:
    """ESCO labels mentioned in text, by n-gram lookup (2-6 words, or one distinctive word)."""
    words = [(m.group(0), m.start(), m.end()) for m in re.finditer(r"[A-Za-z0-9][\w+#.&'-]*", text)]
    found, taken = [], []
    for n in range(6, 0, -1):
        for i in range(len(words) - n + 1):
            a, b = words[i][1], words[i + n - 1][2]
            if any(a < y and x < b for x, y in taken):
                continue
            key = normalise(text[a:b]).rstrip(".")
            rows = []
            for variant in (_variants(key) if n > 1 else [key]):
                rows = conn.execute("SELECT id, preferred FROM esco_labels WHERE norm=? ORDER BY preferred DESC",
                                    (variant,)).fetchall()
                if rows:
                    break
            if not rows:
                continue
            if n == 1 and (len(key) < 4 or key in SINGLE_WORD_STOP or not rows[0]["preferred"]):
                continue
            taken.append((a, b))
            found.append({"skill_id": rows[0]["id"], "raw": text[a:b], "start": a, "end": b})
    return sorted(found, key=lambda f: f["start"])


def label_keys(conn) -> tuple[list[str], list[str]]:
    key = ("labels", _db_path(conn))
    if key not in _CACHE:
        rows = conn.execute("SELECT norm, id FROM esco_labels WHERE length(norm) >= 4").fetchall()
        _CACHE[key] = ([r[0] for r in rows], [r[1] for r in rows])
    return _CACHE[key]


def vectors(conn, model: str) -> tuple[list[str], np.ndarray]:
    key = ("vec", _db_path(conn), model)
    if key not in _CACHE:
        rows = conn.execute("SELECT e.skill_id, e.vector FROM skill_embeddings e JOIN esco_concepts c ON c.id=e.skill_id "
                            "WHERE e.model=?", (model,)).fetchall()
        ids = [r[0] for r in rows]
        mat = np.stack([np.frombuffer(r[1], dtype=np.float32) for r in rows]) if rows else np.zeros((0, 1), np.float32)
        _CACHE[key] = (ids, mat)
    return _CACHE[key]


def occupation_index(conn) -> dict:
    key = ("occ", _db_path(conn))
    if key not in _CACHE:
        occ = {}
        for o, s, rel in conn.execute("SELECT occupation_id, skill_id, relation FROM esco_occupation_skills"):
            occ.setdefault(o, []).append((s, rel))
        df = {}
        for links in occ.values():
            for s, _ in links:
                df[s] = df.get(s, 0) + 1
        n = len(occ) or 1
        idf = {s: math.log((n + 1) / (c + 1)) + 1 for s, c in df.items()}
        _CACHE[key] = {"occ": occ, "idf": idf}
    return _CACHE[key]


def status(conn) -> dict:
    if not available(conn):
        return {"imported": False, "how": "Download ESCO CSV (English) to backend/data/esco and run: "
                                          "python -m app.skills.esco import"}
    meta = conn.execute("SELECT value FROM esco_meta WHERE key='imported'").fetchone()
    total = conn.execute("SELECT COUNT(*) FROM esco_concepts WHERE kind != 'occupation'").fetchone()[0]
    embedded = conn.execute("SELECT COUNT(*) FROM skill_embeddings e JOIN esco_concepts c ON c.id=e.skill_id "
                            "WHERE e.model=?", (config.EMBED_MODEL,)).fetchone()[0]
    return {"imported": True, **json.loads(meta[0]), "embedded": embedded, "to_embed": total - embedded}


def main(argv):
    from app.storage.db import connect
    conn = connect()
    cmd = argv[1] if len(argv) > 1 else "status"
    if cmd == "import":
        print(json.dumps(import_csv(conn, Path(argv[2]) if len(argv) > 2 else ESCO_DIR), indent=2))
    elif cmd == "index":
        from app.retrieval.embeddings import OllamaEmbedder
        print(f"done: {index(conn, OllamaEmbedder())} new vectors")
    print(json.dumps(status(conn), indent=2))


if __name__ == "__main__":
    main(sys.argv)
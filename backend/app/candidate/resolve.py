"""Cross-CV entity resolution: is "Mortgage Default Risk Modelling" in the Finance
CV the same project as "Imbalanced Credit Default Classification" in the Data CV?

Counting each description as a separate project inflates experience, so every
project and role of every CV version is linked to one canonical entity.

Method: Fellegi-Sunter record linkage, the same framework used for job postings
(opportunities/resolve.py). Each comparison feature votes with a log-likelihood
weight

    agree:     log2( m / u )        disagree: log2( (1-m) / (1-u) )

where m = P(feature agrees | same entity) and u = P(agrees | different
entities). Weights add up; the total moves prior odds to posterior odds. The
features work for any field, not only engineering:

  name     RapidFuzz token-set similarity of the titles (or organisations)
  meaning  bge-m3 cosine between the two descriptions
  things   shared skills (taxonomy ids) and shared proper nouns: datasets,
           organisations, clients, courts, hospitals, tools
  numbers  a shared distinctive number ("545,000 loans", "23%")
  time     overlapping dates (roles only; disjoint dates are a different stint)

Hard rules first: the same name in the same CV lineage is the same entity; two
entities inside one CV are never merged. Disjoint dates block an automatic
merge whatever the score. Uncertain pairs go to the user; their answers are
stored as labelled pairs, which the evaluation can use to fit m and u later.
"""
import hashlib
import json
import math
import re
import time

import numpy as np
from rapidfuzz import fuzz

from app.letters.pack import numbers

# m, u per feature level; documented priors, not learned (too few pairs yet).
MU = {
    "name":    {"agree": (0.55, 0.02), "partial": (0.30, 0.10), "disagree": (0.15, 0.88)},
    "meaning": {"agree": (0.70, 0.05), "partial": (0.22, 0.20), "disagree": (0.08, 0.75)},
    "things":  {"agree": (0.55, 0.05), "partial": (0.30, 0.20), "disagree": (0.15, 0.75)},
    "numbers": {"agree": (0.40, 0.02)},
    "time":    {"agree": (0.85, 0.25), "disagree": (0.05, 0.60)},
}
PRIOR_SAME = 0.30          # across a person's own CVs, shared projects are common
AUTO_SAME, AUTO_DIFFERENT = 0.90, 0.20
_COMMON = set("The A An And Of In On For With To At By From Using Built Developed Led Our We I My Team Project Projects "
              "Intern Internship University College Institute Department School January February March April May June "
              "July August September October November December Jan Feb Mar Apr Jun Jul Aug Sep Sept Oct Nov Dec".split())
_YEARS = re.compile(r"\b(?:19|20)\d{2}\b")
_MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}


def weight(feature: str, level: str) -> float:
    m, u = MU[feature][level]
    return math.log2(m / u)


def _level(x: float | None, hi: float, lo: float) -> str | None:
    if x is None:
        return None
    return "agree" if x >= hi else "partial" if x >= lo else "disagree"


def _nouns(text: str) -> set[str]:
    out = set()
    for m in re.finditer(r"(?<![.!?]\s)\b([A-Z][A-Za-z0-9&\-]{2,}(?:\s+[A-Z][A-Za-z0-9&\-]{2,})*)", text or ""):
        w = m.group(1)
        if w.split()[0] not in _COMMON:
            out.add(w.lower())
    return out


def _distinct_numbers(text: str) -> set[str]:
    out = set()
    for v, u in numbers(text or ""):
        try:
            x = float(v)
        except ValueError:
            continue
        if _YEARS.fullmatch(v) or (x < 10 and not u):
            continue
        out.add(f"{v}{u}")
    return out


def _span(text: str) -> tuple[int, int] | None:
    """(first, last) month index of a period such as 'May 2025 - July 2025'."""
    pts = []
    for m in re.finditer(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s*'?(\d{2,4})|\b((?:19|20)\d{2})\b",
                         (text or "").lower()):
        if m.group(3):
            y = int(m.group(3))
            pts.append(y * 12 + 1)
        else:
            y = int(m.group(2))
            y = y + 2000 if y < 100 else y
            pts.append(y * 12 + _MONTHS[m.group(1)[:3]])
    if not pts:
        return None
    if re.search(r"\b(present|current|ongoing|now)\b", (text or "").lower()):
        pts.append(10 ** 6)
    return min(pts), max(pts)


def occurrence(conn, doc_id: int, etype: str, key: str) -> dict:
    """Everything known about one project/role as one CV describes it."""
    block = conn.execute("SELECT id, original_text FROM cv_chunks WHERE document_id=? AND level='entity' AND entity_type=? "
                         "AND entity_key=?", (doc_id, etype, key)).fetchone()
    facts = conn.execute("SELECT field, value FROM profile_facts WHERE document_id=? AND entity_type=? AND entity_key=?",
                         (doc_id, etype, key)).fetchall()
    fv = {}
    for f in facts:
        fv.setdefault(f["field"], []).append(json.loads(f["value"]) if f["value"] else None)
    text = block["original_text"] if block else " ".join(str(v) for vs in fv.values() for v in vs)
    skills = {r[0] for r in conn.execute("SELECT DISTINCT skill_id FROM skill_mentions WHERE document_id=? AND entity_type=? "
                                         "AND entity_key=? AND skill_id IS NOT NULL", (doc_id, etype, key))}
    period = " ".join(str(v) for v in fv.get("period", []) if v)
    return {"document_id": doc_id, "etype": etype, "key": key, "chunk_id": block["id"] if block else None,
            "text": text, "role": " ".join(str(v) for v in fv.get("role", []) if v), "skills": skills,
            "nouns": _nouns(text) - _nouns(key), "numbers": _distinct_numbers(text),
            "span": _span(period or (text[:160] if etype == "experience" else ""))}


def compare(a: dict, b: dict, vec_a=None, vec_b=None) -> dict:
    """Feature levels and the posterior probability that a and b are one entity."""
    name = fuzz.token_set_ratio(a["key"].lower(), b["key"].lower()) / 100
    if a["etype"] == "experience" and a["role"] and b["role"]:
        name = 0.6 * name + 0.4 * fuzz.token_set_ratio(a["role"].lower(), b["role"].lower()) / 100
    things_a, things_b = a["skills"] | a["nouns"], b["skills"] | b["nouns"]
    things = len(things_a & things_b) / len(things_a | things_b) if things_a and things_b else None
    cos = float(np.dot(vec_a, vec_b)) if vec_a is not None and vec_b is not None else None
    levels = {"name": _level(name, 0.9, 0.6), "meaning": _level(cos, 0.85, 0.70), "things": _level(things, 0.5, 0.2),
              "numbers": "agree" if a["numbers"] & b["numbers"] else None, "time": None}
    if a["span"] and b["span"]:
        overlap = min(a["span"][1], b["span"][1]) - max(a["span"][0], b["span"][0])
        levels["time"] = "agree" if overlap >= -2 else "disagree"
    w = sum(weight(f, lv) for f, lv in levels.items() if lv)
    odds = PRIOR_SAME / (1 - PRIOR_SAME) * 2 ** w
    p = odds / (1 + odds)
    return {"probability": round(p, 3), "weight": round(w, 2), "levels": levels,
            "raw": {"name": round(name, 2), "meaning": None if cos is None else round(cos, 3),
                    "things": None if things is None else round(things, 2),
                    "shared": sorted(things_a & things_b)[:6], "shared_skills": sorted(a["skills"] & b["skills"])[:4],
                    "shared_names": sorted(a["nouns"] & b["nouns"])[:4], "shared_numbers": sorted(a["numbers"] & b["numbers"])},
            "blocked": levels["time"] == "disagree"}


def _new_entity(conn, etype: str, name: str) -> str:
    eid = "E" + hashlib.sha1(f"{etype}|{name}|{time.time_ns()}".encode()).hexdigest()[:10]
    conn.execute("INSERT INTO cand_entities (id, etype, name, created_at) VALUES (?,?,?,?)", (eid, etype, name, int(time.time())))
    return eid


def _member(conn, doc_id, etype, key, eid, method, score) -> None:
    conn.execute("INSERT OR REPLACE INTO cand_members (document_id, entity_type, entity_key, entity_id, method, score, created_at) "
                 "VALUES (?,?,?,?,?,?,?)", (doc_id, etype, key, eid, method, score, int(time.time())))


def _norm_name(s: str) -> str:
    return re.sub(r"\W+", " ", (s or "").lower()).strip()


def resolve_document(conn, doc_id: int, occ_vecs: dict | None = None) -> dict:
    """Link every project and role of one CV version to a canonical entity."""
    occ_vecs = occ_vecs or {}
    names = conn.execute("SELECT DISTINCT entity_type, entity_key FROM profile_facts WHERE document_id=? "
                         "AND entity_type IN ('project','experience') AND source='cv'", (doc_id,)).fetchall()
    lineage = _lineage(conn, doc_id)
    report = {"exact": 0, "resolved": 0, "review": 0, "new": 0, "decisions": []}
    taken: set[str] = set()
    pending = []
    for r in names:
        etype, key = r["entity_type"], r["entity_key"]
        if conn.execute("SELECT 1 FROM cand_members WHERE document_id=? AND entity_type=? AND entity_key=?",
                        (doc_id, etype, key)).fetchone():
            taken.add(conn.execute("SELECT entity_id FROM cand_members WHERE document_id=? AND entity_type=? AND entity_key=?",
                                   (doc_id, etype, key)).fetchone()[0])
            continue
        pending.append((etype, key))
    for etype, key in pending:
        me = occurrence(conn, doc_id, etype, key)
        cands = []
        for e in conn.execute("SELECT * FROM cand_entities WHERE etype=? AND withdrawn=0", (etype,)):
            if e["id"] in taken:
                continue
            members = conn.execute("SELECT * FROM cand_members WHERE entity_id=? AND document_id<>?", (e["id"], doc_id)).fetchall()
            if not members:
                continue
            exact = any(_norm_name(m["entity_key"]) == _norm_name(key) for m in members)
            best = None
            for m in members:
                other = occurrence(conn, m["document_id"], etype, m["entity_key"])
                c = compare(me, other, occ_vecs.get(me["chunk_id"]), occ_vecs.get(other["chunk_id"]))
                c["lineage"] = m["document_id"] in lineage
                if best is None or c["probability"] > best["probability"]:
                    best = c
            if exact and not best["blocked"]:
                best = {**best, "probability": max(best["probability"], 0.99), "exact": True}
            cands.append((best["probability"], e, best))
        cands.sort(key=lambda x: -x[0])
        chosen = None
        if cands and cands[0][0] >= AUTO_SAME and not cands[0][2]["blocked"]:
            p, e, feat = cands[0]
            method = "exact" if feat.get("exact") else "resolved"
            _member(conn, doc_id, etype, key, e["id"], method, p)
            chosen = e["id"]
            report[method] += 1
        else:
            eid = _new_entity(conn, etype, key)
            _member(conn, doc_id, etype, key, eid, "new", None)
            report["new"] += 1
            taken.add(eid)
        if chosen:
            taken.add(chosen)
        for p, e, feat in cands[:3]:
            if e["id"] == chosen:
                v = "same"
            elif p > AUTO_DIFFERENT or (feat["blocked"] and p > 0.5):
                v = "review"
                report["review"] += 1
            else:
                v = "different"
            conn.execute("INSERT OR REPLACE INTO cand_pairs (document_id, entity_type, entity_key, entity_id, score, features, "
                         "verdict, decided_by, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                         (doc_id, etype, key, e["id"], p, json.dumps(feat), v, "auto", int(time.time())))
            report["decisions"].append({"this": key, "other": e["name"], "probability": p, "verdict": v})
    return report


def _lineage(conn, doc_id: int) -> set[int]:
    out, cur = set(), conn.execute("SELECT parent_id FROM cv_documents WHERE id=?", (doc_id,)).fetchone()
    while cur and cur[0] and cur[0] not in out:
        out.add(cur[0])
        cur = conn.execute("SELECT parent_id FROM cv_documents WHERE id=?", (cur[0],)).fetchone()
    return out


def review_pairs(conn) -> list[dict]:
    """Uncertain pairs, one question per pair of canonical entities."""
    out, asked = [], set()
    for r in conn.execute("SELECT p.*, e.name AS other_name FROM cand_pairs p JOIN cand_entities e ON e.id=p.entity_id "
                          "WHERE p.verdict='review' ORDER BY p.score DESC"):
        mine = conn.execute("SELECT entity_id FROM cand_members WHERE document_id=? AND entity_type=? AND entity_key=?",
                            (r["document_id"], r["entity_type"], r["entity_key"])).fetchone()
        if mine and mine[0] == r["entity_id"]:
            continue
        key = frozenset([mine[0] if mine else r["entity_key"], r["entity_id"]])
        if key in asked:
            continue
        asked.add(key)
        f = json.loads(r["features"])
        from app.skills import taxonomy
        shared = [taxonomy.label(conn, x) for x in f["raw"].get("shared_skills", [])] + \
            [x.title() for x in f["raw"].get("shared_names", [])] + list(f["raw"].get("shared_numbers", []))
        out.append({"pair_id": r["id"], "kind": r["entity_type"], "this": r["entity_key"], "other": r["other_name"],
                    "probability": r["score"], "shared": shared or f["raw"].get("shared"), "name_similarity": f["raw"]["name"],
                    "meaning_similarity": f["raw"].get("meaning"), "dates_disagree": f.get("blocked", False),
                    "document_id": r["document_id"]})
    return out


def decide(conn, pair_id: int, same: bool) -> dict:
    r = conn.execute("SELECT * FROM cand_pairs WHERE id=?", (pair_id,)).fetchone()
    if r is None:
        return {"ok": False, "error": f"No pair {pair_id}."}
    with conn:
        conn.execute("UPDATE cand_pairs SET verdict=?, decided_by='user', decided_at=? WHERE id=?",
                     ("same" if same else "different", int(time.time()), pair_id))
        if same:
            old = conn.execute("SELECT entity_id FROM cand_members WHERE document_id=? AND entity_type=? AND entity_key=?",
                               (r["document_id"], r["entity_type"], r["entity_key"])).fetchone()
            _member(conn, r["document_id"], r["entity_type"], r["entity_key"], r["entity_id"], "user", 1.0)
            if old and old[0] != r["entity_id"] and not conn.execute(
                    "SELECT 1 FROM cand_members WHERE entity_id=?", (old[0],)).fetchone():
                conn.execute("DELETE FROM cand_entities WHERE id=?", (old[0],))
    return {"ok": True, "merged": same}


def canonical_map(conn) -> dict[tuple, dict]:
    """(document_id, entity_type, entity_key) -> canonical entity id and name."""
    return {(r["document_id"], r["entity_type"], r["entity_key"]): {"entity_id": r["entity_id"], "name": r["name"]}
            for r in conn.execute("SELECT m.document_id, m.entity_type, m.entity_key, m.entity_id, e.name FROM cand_members m "
                                  "JOIN cand_entities e ON e.id=m.entity_id")}

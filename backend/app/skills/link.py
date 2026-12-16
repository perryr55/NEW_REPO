"""Skill entity linking: from what a CV says to concepts, in any field.

Two vocabularies: the curated catalogue (fine-grained tech, ambiguity rules)
and ESCO (about 13,900 skills of every occupation). A mention is resolved in
stages; only exact and contained matches are automatic.
  1. exact alias   a curated alias (word boundaries; "C" does not match inside
                   "C++", "Java" not inside "JavaScript"; ambiguous short aliases
                   such as R, Go, RRF, VaR, MCP need a context word nearby), or an
                   ESCO preferred/alternative label ("market research",
                   "stakeholder management"). Spacing/punctuation-only differences
                   count as exact for 5+ letters.
  2. contained     the mention contains known names ("Implemented PyTorch
                   models", "PyTorch/TensorFlow", "led market research"): each is linked.
  3. suggestions   fuzzy (RapidFuzz ratio, never partial matching, never for
                   terms under 4 letters), else semantic (bge-m3: the mention and
                   its sentence vs each concept's label and definition, with a
                   margin over the runner-up). The candidates shown for review are
                   the two lists fused by reciprocal rank fusion. Suggestions go to
                   review; they are never accepted automatically, because
                   similarity is not equivalence.
  4. NIL           nothing fits: the raw term is kept as an unlinked skill.
Assertion (how the CV uses the term) is separate from the link: used in a
project, listed in a skills section, coursework, interest, or negated.
"""
import hashlib
import re
import sqlite3

import numpy as np
from rapidfuzz import fuzz, process

from app.profile.textmap import mask_links
from app.skills import esco, taxonomy
from app.skills.catalog import BY_ID, CASE_SENSITIVE, CATALOG_VERSION, CONCEPTS

RRF_K = 60
FUZZY_REVIEW = 90          # RapidFuzz ratio (0-100) to suggest a fuzzy match
SEMANTIC_REVIEW = 0.70     # bge-m3 cosine to suggest a semantic match (uncalibrated)
SEMANTIC_MARGIN = 0.02     # top-1 must beat top-2 by this much
SUPPORT_COS = 0.55         # quote-to-skill cosine for an "inferred" skill (uncalibrated)
CONTEXT_WINDOW = 80        # characters either side searched for an ambiguous alias's context words


def _compact(s: str) -> str:
    return re.sub(r"[\W_]+", "", s.lower())


class Catalog:
    def __init__(self):
        self.entries = []                     # (alias, concept_id, case_sensitive, context words)
        for c in CONCEPTS:
            if c.type == "category":
                continue
            for alias in {c.label, *c.aliases}:
                ctx = c.context.get(alias)
                self.entries.append((alias, c.id, alias in CASE_SENSITIVE, tuple(w.lower() for w in ctx) if ctx else None))
        self.entries.sort(key=lambda e: -len(e[0]))
        self.patterns = [(re.compile(rf"(?<![\w.+#-]){re.escape(a)}(?![\w+#]|\.(?:js|net)\b)", 0 if cs else re.I), cid, ctx)
                         for a, cid, cs, ctx in self.entries]
        self.by_lower = {}
        for a, cid, cs, ctx in self.entries:
            self.by_lower.setdefault(a.lower(), []).append((a, cid, cs, ctx))
        self.by_compact = {}
        for a, cid, cs, ctx in self.entries:
            if len(_compact(a)) >= 5 and not ctx:
                self.by_compact.setdefault(_compact(a), set()).add(cid)
        self.fuzzy_keys = [a.lower() for a, _, _, ctx in self.entries if len(a) >= 4 and not ctx]
        self.fuzzy_ids = [cid for a, cid, _, ctx in self.entries if len(a) >= 4 and not ctx]

    @staticmethod
    def _context_ok(ctx, window: str) -> bool:
        return ctx is None or any(w in window.lower() for w in ctx)

    def scan(self, text: str, base: int = 0) -> list[dict]:
        """Every catalogue concept mentioned in text, longest alias first, no overlaps."""
        masked = mask_links(text)
        taken, found = [], []
        for rx, cid, ctx in self.patterns:
            for m in rx.finditer(masked):
                a, b = m.span()
                if any(a < y and x < b for x, y in taken):
                    continue
                if not self._context_ok(ctx, _window(masked, a, b)):
                    continue
                taken.append((a, b))
                found.append({"skill_id": cid, "raw": text[a:b], "start": base + a, "end": base + b})
        return sorted(found, key=lambda f: f["start"])

    def exact(self, raw: str, context: str = "") -> list[str]:
        raw_s = raw.strip()
        ids = set()
        for a, cid, cs, ctx in self.by_lower.get(raw_s.lower(), []):
            if (raw_s == a if cs else True) and self._context_ok(ctx, f"{raw_s} {context}" if ctx else ""):
                ids.add(cid)
        if not ids:
            ids = set(self.by_compact.get(_compact(raw_s), set())) if len(_compact(raw_s)) >= 5 else set()
        return sorted(ids)


_STOP = re.compile(r"[.!?](?=\s)|\n\s*\n")


def _window(text: str, a: int, b: int) -> str:
    """Up to CONTEXT_WINDOW characters either side, not crossing a sentence end or blank line."""
    left = max(0, a - CONTEXT_WINDOW)
    stops = [m.end() for m in _STOP.finditer(text, left, a)]
    left = stops[-1] if stops else left
    m = _STOP.search(text, b, min(len(text), b + CONTEXT_WINDOW))
    return text[left: m.start() if m else b + CONTEXT_WINDOW]


_CATALOG = None


def catalog() -> Catalog:
    global _CATALOG
    if _CATALOG is None:
        _CATALOG = Catalog()
    return _CATALOG


# ---------------- assertion ----------------
_NEGATED = re.compile(r"\b(?:no|not|never|without)\b(?:\W+\w+){0,3}\W+(?:experience|used|using|worked|familiar)\b|\bnot\s+used\b", re.I)
_INTEREST = re.compile(r"\b(?:interested in|interest in|interests?:|want to learn|currently learning|eager to learn|keen (?:to|on)|"
                       r"exploring|aspiring|hope to|learning to)\b", re.I)
SECTION_ASSERTION = {"projects": "used", "experience": "used", "achievements": "used", "publications": "used",
                     "responsibilities": "used", "skills": "listed", "summary": "listed", "header": "listed",
                     "coursework": "coursework", "certifications": "coursework", "interests": "interest",
                     "education": "coursework"}


def assertion(sentence: str, section_kind: str) -> str:
    if _NEGATED.search(sentence):
        return "negated"
    if _INTEREST.search(sentence):
        return "interest"
    return SECTION_ASSERTION.get(section_kind, "listed")


# ---------------- suggestions (fuzzy + semantic, fused) ----------------

def _concept_text(cid: str) -> str:
    c = BY_ID[cid]
    return f"{c.label}: {c.definition}"


def concept_vectors(conn: sqlite3.Connection, embedder) -> tuple[list[str], np.ndarray]:
    """Embeddings of all curated concepts, cached in SQLite by model, catalogue version and text."""
    ids = [c.id for c in CONCEPTS if c.type != "category"]
    texts = [_concept_text(i) for i in ids]
    hashes = [hashlib.sha1(f"{CATALOG_VERSION}|{t}".encode()).hexdigest() for t in texts]
    have = {(r[0]): (r[1], r[2]) for r in conn.execute(
        "SELECT skill_id, text_hash, vector FROM skill_embeddings WHERE model=?", (embedder.model,))}
    missing = [k for k, i in enumerate(ids) if i not in have or have[i][0] != hashes[k]]
    if missing:
        vecs = embedder.embed([texts[k] for k in missing])
        for k, v in zip(missing, vecs):
            conn.execute("INSERT OR REPLACE INTO skill_embeddings (skill_id, model, text_hash, vector) VALUES (?, ?, ?, ?)",
                         (ids[k], embedder.model, hashes[k], np.asarray(v, dtype=np.float32).tobytes()))
            have[ids[k]] = (hashes[k], np.asarray(v, dtype=np.float32).tobytes())
        conn.commit()
    matrix = np.stack([np.frombuffer(have[i][1], dtype=np.float32) for i in ids])
    return ids, matrix


def _esco_on(conn) -> bool:
    return conn is not None and esco.available(conn)


def scan_all(text: str, conn=None) -> list[dict]:
    """Curated matches first; ESCO labels fill the gaps (no overlaps)."""
    found = [{**m, "vocab": "curated"} for m in catalog().scan(text)]
    if _esco_on(conn):
        for m in esco.scan(conn, mask_links(text)):
            if not any(m["start"] < f["end"] and f["start"] < m["end"] for f in found):
                found.append({**m, "raw": text[m["start"]:m["end"]], "vocab": "esco"})
    return sorted(found, key=lambda f: f["start"])


def vector_for(conn, embedder, sid: str):
    if conn is None or embedder is None:
        return None
    if taxonomy.is_esco(sid):
        ids, mat = esco.vectors(conn, embedder.model)
    else:
        ids, mat = concept_vectors(conn, embedder)
    try:
        return mat[ids.index(sid)]
    except ValueError:
        return None


def support(conn, embedder, quote: str, sid: str) -> float | None:
    """Cosine between a quote and a concept; None if it cannot be computed."""
    try:
        v = vector_for(conn, embedder, sid)
        if v is None:
            return None
        q = embedder.embed([quote[:500]])[0]
        return float(np.dot(q, v))
    except Exception:  # noqa: BLE001 - Ollama down
        return None


def suggest(raw: str, context: str, conn=None, embedder=None, k: int = 10) -> dict:
    cat = catalog()
    lexical = []
    if len(_compact(raw)) >= 4:
        pools = [(cat.fuzzy_keys, cat.fuzzy_ids)]
        if _esco_on(conn):
            pools.append(esco.label_keys(conn))
        scored = []
        for keys, ids in pools:
            for _, score, idx in process.extract(raw.lower(), keys, scorer=fuzz.ratio, limit=k * 3):
                scored.append((ids[idx], round(score, 1)))
        for cid, score in sorted(scored, key=lambda x: -x[1]):
            if cid not in [c for c, _ in lexical]:
                lexical.append((cid, score))
        lexical = lexical[:k]
    semantic, sem_error = [], None
    if embedder is not None and conn is not None:
        try:
            q = embedder.embed([f"{raw}: {context}"[:500]])[0]
            pairs = []
            ids, matrix = concept_vectors(conn, embedder)
            pairs += list(zip(ids, matrix @ q))
            if _esco_on(conn):
                e_ids, e_mat = esco.vectors(conn, embedder.model)
                if len(e_ids):
                    pairs += list(zip(e_ids, e_mat @ q))
            pairs.sort(key=lambda x: -x[1])
            semantic = [(cid, round(float(sim), 3)) for cid, sim in pairs[:k]]
        except Exception as e:  # noqa: BLE001 - Ollama down: lexical only
            sem_error = str(e)
    fused = {}
    for ranked in (lexical, semantic):
        for rank, (cid, _) in enumerate(ranked, 1):
            fused[cid] = fused.get(cid, 0.0) + 1.0 / (RRF_K + rank)
    order = sorted(fused, key=lambda c: -fused[c])
    lex, sem = dict(lexical), dict(semantic)
    decision, top, reason = "nil", None, "no known skill is close"
    if lexical and lexical[0][1] >= FUZZY_REVIEW:
        top = lexical[0][0]
        decision, reason = "review", f"spelling close to {taxonomy.label(conn, top)} ({lexical[0][1]:.0f}/100)"
    elif semantic:
        second = semantic[1][1] if len(semantic) > 1 else 0
        if semantic[0][1] >= SEMANTIC_REVIEW and semantic[0][1] - second >= SEMANTIC_MARGIN:
            top = semantic[0][0]
            decision, reason = "review", f"meaning close to {taxonomy.label(conn, top)} (cosine {semantic[0][1]:.2f}, uncalibrated)"
    return {"decision": decision, "skill_id": top, "reason": reason,
            "candidates": [{"skill_id": c, "label": taxonomy.label(conn, c), "fuzzy": lex.get(c), "cosine": sem.get(c)}
                           for c in order[:3]],
            **({"semantic_unavailable": sem_error} if sem_error else {})}


def resolve(raw: str, context: str = "", conn=None, embedder=None) -> list[dict]:
    """Links for one mention. Several when it names several skills ("PyTorch/TensorFlow")."""
    cat = catalog()
    ids = cat.exact(raw, context)
    if len(ids) == 1:
        return [{"skill_id": ids[0], "decision": "auto", "method": "alias"}]
    if len(ids) > 1:
        return [{"skill_id": None, "decision": "review", "method": "ambiguous_alias",
                 "reason": f"'{raw}' can mean {', '.join(BY_ID[i].label for i in ids)}",
                 "candidates": [{"skill_id": i, "label": BY_ID[i].label} for i in ids]}]
    if _esco_on(conn):
        e_ids = esco.exact(conn, raw)
        if e_ids:
            return [{"skill_id": e_ids[0], "decision": "auto", "method": "esco_label"}]
    inner = scan_all(raw, conn)
    if inner:
        return [{"skill_id": f["skill_id"], "decision": "auto", "method": "contained", "matched": f["raw"]}
                for f in {f["skill_id"]: f for f in inner}.values()]
    s = suggest(raw, context, conn, embedder)
    return [{"skill_id": s["skill_id"], "decision": s["decision"], "method": "suggested" if s["skill_id"] else "nil",
             "reason": s["reason"], "candidates": s["candidates"]}]
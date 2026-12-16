"""One view over both vocabularies.

Concept ids are either curated ("pytorch", "rag") or ESCO ("esco:<uuid>").
A curated concept is tied to the ESCO concept with the same name (same_as),
so evidence for "PyTorch" also reaches ESCO's hierarchy and occupations, and an
ESCO-only skill ("perform market research") works without any curated entry.
Everything degrades to the curated catalogue alone if ESCO is not imported.
"""
from app.profile.textmap import normalise
from app.skills import catalog, esco

_SAME = {}


def is_esco(cid: str) -> bool:
    return cid.startswith("esco:")


def label(conn, cid: str) -> str:
    if is_esco(cid):
        c = esco.concept(conn, cid) if conn else None
        return c["label"] if c else cid
    return catalog.BY_ID[cid].label if cid in catalog.BY_ID else cid


def kind(conn, cid: str) -> str:
    if is_esco(cid):
        return (esco.kind(conn, cid) if conn else None) or "skill"
    return catalog.BY_ID[cid].type if cid in catalog.BY_ID else "skill"


def same_as(conn, cid: str) -> list[str]:
    """ESCO concepts whose preferred label equals a curated concept's name or alias,
    or whose alternative label does and belongs to that one concept only."""
    if conn is None or is_esco(cid) or cid not in catalog.BY_ID or not esco.available(conn):
        return []
    key = (esco._db_path(conn), cid)
    if key not in _SAME:
        c = catalog.BY_ID[cid]
        names = [c.label, *[a for a in c.aliases if a not in c.context and len(a) >= 4]]
        ids = []
        for n in names:
            rows = conn.execute("SELECT DISTINCT id, preferred FROM esco_labels WHERE norm=?", (normalise(n),)).fetchall()
            pref = [r[0] for r in rows if r[1]]
            alt_only = {r[0] for r in rows}
            for cid_ in pref or (list(alt_only) if len(alt_only) == 1 else []):
                if cid_ not in ids and esco.kind(conn, cid_) != "group":
                    ids.append(cid_)
        _SAME[key] = ids[:2]
    return _SAME[key]


def ancestors(conn, cid: str) -> dict[str, int]:
    """Broader concepts with hop distance; a curated concept's ESCO twin is at distance 0."""
    if is_esco(cid):
        return esco.ancestors(conn, cid) if conn else {}
    if cid not in catalog.BY_ID:
        return {}
    out = dict(catalog.ancestors(cid))
    for node, hops in [(cid, 0), *list(out.items())]:
        for twin in same_as(conn, node):
            if twin not in out or out[twin] > hops:
                out[twin] = hops
            for anc, d in esco.ancestors(conn, twin).items():
                if anc not in out or out[anc] > hops + d:
                    out[anc] = hops + d
    return out

def parents(conn, cid: str) -> set[str]:
    """Direct broader skills (not groups or categories): used to find siblings
    such as PyTorch and TensorFlow, both under deep learning."""
    if is_esco(cid):
        if conn is None:
            return set()
        return {p for p in esco._graph(conn)["parents"].get(cid, []) if esco.kind(conn, p) != "group"}
    if cid not in catalog.BY_ID:
        return set()
    return {p for p in catalog.BY_ID[cid].broader if catalog.BY_ID[p].type != "category"}

def is_area(conn, cid: str) -> bool:
    """Shown as a background area: a curated domain, or an ESCO group two or more levels down."""
    if is_esco(cid):
        return kind(conn, cid) == "group" and esco.group_depth(conn, cid) >= 2
    return cid in catalog.BY_ID and catalog.BY_ID[cid].type == "domain"


def hidden(conn, cid: str) -> bool:
    """Concepts not listed on their own: groupings, top-level ESCO groups, and ESCO twins of curated concepts."""
    if not is_esco(cid):
        return kind(conn, cid) == "category"
    if kind(conn, cid) == "group":
        return esco.group_depth(conn, cid) < 2
    return any(cid in same_as(conn, c.id) for c in catalog.CONCEPTS if c.type != "category") if conn else False


def clear():
    _SAME.clear()
"""The candidate knowledge graph, in SQLite (no graph server needed).

Text similarity cannot answer "what evidence do I have for X" when X is not
written anywhere in the CVs. Typed links can: a posting asks for "risk
modelling"; the taxonomy says credit-risk modelling is narrower; a project
SUPPORTS it; the project's bullet is quoted from the Finance CV v2.

Nodes (id prefix: type)
  cand:me          Candidate      the person
  variant:<id>     CV             one CV purpose, with the category the user chose
  version:<doc>    CVVersion      one upload of that CV
  entity:<id>      Project / Role a canonical project or role, across all CVs
  claim:<chunk>    Claim          one bullet, the only thing ever quoted
  skill:<id>       Skill          curated or ESCO concept (any field)
  org:<name>       Organisation   where a role was held
  domain:<key>     Domain         a field (finance, research, design, law...)
  application:<o>  Application    an application and the exact CV version sent

Edges (src -TYPE-> dst), each with derivation and evidence:
  HAS_CV, HAS_VERSION, REVISION_OF                 stated   (W3C PROV: wasRevisionOf)
  DESCRIBES (version -> entity), HAS_CLAIM          extracted
  DERIVED_FROM (claim -> version)                   stated   (PROV: wasDerivedFrom; evidence = character span)
  SUPPORTS (claim -> skill), USES (entity -> skill) extracted from verified mentions
  AT_ORG (role -> organisation)                     extracted
  BROADER (skill -> skill)                          taxonomy (curated + ESCO)
  FOR_DOMAIN (CV -> domain)                         user     (the category they picked)
  EMPHASISES (version -> domain), IN_DOMAIN         inferred (bge-m3, weight = share)
  CONFLICTS_WITH, SUPERSEDES (claim -> claim)       detected / user
  USED_VERSION (application -> version)             stated

Time is kept twice, as in a bitemporal table: valid_from / valid_to say when
something was true in the world (a role's dates, when known); recorded_at /
retracted_at say when Hermes learned it and when it stopped believing it. A
rebuild never deletes: an edge that no longer holds is retracted, so "what did
my profile say when I applied in October" stays answerable.

Inference is labelled as inference: a path through BROADER or a sibling skill
is returned as "related evidence", never as proof of the asked skill.
"""
import json
import re
import time

from app.candidate import categories as C
from app.skills import taxonomy

HOP_DECAY = 0.7
SIBLING = 0.3


def _now() -> int:
    return int(time.time())


def _desired(conn) -> tuple[dict, dict]:
    nodes, edges = {}, {}

    def node(nid, typ, label, **props):
        nodes[nid] = (typ, str(label)[:200], json.dumps(props, sort_keys=True, default=str))

    def edge(src, typ, dst, derivation, weight=1.0, evidence=(), valid_from=None, valid_to=None):
        edges[(src, typ, dst)] = (round(float(weight), 3), derivation, json.dumps(list(evidence)), valid_from, valid_to)

    node("cand:me", "Candidate", "You")
    for v in conn.execute("SELECT * FROM cv_variants"):
        vid = f"variant:{v['id']}"
        node(vid, "CV", v["name"], category=v["category"], archived=bool(v["archived"]))
        edge("cand:me", "HAS_CV", vid, "stated")
        node(f"domain:{v['category']}", "Domain", C.label(v["category"], v["custom_label"]))
        edge(vid, "FOR_DOMAIN", f"domain:{v['category']}", "user")
    for d in conn.execute("SELECT * FROM cv_documents WHERE variant_id IS NOT NULL"):
        did = f"version:{d['id']}"
        node(did, "CVVersion", f"v{d['version_no']}", state=d["state"], sha=d["sha256"][:12])
        edge(f"variant:{d['variant_id']}", "HAS_VERSION", did, "stated",
             valid_from=time.strftime("%Y-%m-%d", time.localtime(d["filed_at"] or d["loaded_at"])))
        if d["parent_id"]:
            edge(did, "REVISION_OF", f"version:{d['parent_id']}", "stated")
        emph = conn.execute("SELECT meta FROM cv_views WHERE level='document' AND owner_id=?", (str(d["id"]),)).fetchone()
        for e in (json.loads(emph["meta"]).get("emphasis") or [])[:3] if emph else []:
            if e["share"] >= 0.15:
                node(f"domain:{e['category']}", "Domain", e["label"])
                edge(did, "EMPHASISES", f"domain:{e['category']}", "inferred", e["share"])
    filed = {r[0] for r in conn.execute("SELECT id FROM cv_documents WHERE variant_id IS NOT NULL")}
    ents = {r["id"]: r for r in conn.execute("SELECT * FROM cand_entities")}
    for m in conn.execute("SELECT * FROM cand_members"):
        if m["document_id"] not in filed or m["entity_id"] not in ents:
            continue
        e = ents[m["entity_id"]]
        nid = f"entity:{e['id']}"
        node(nid, "Project" if e["etype"] == "project" else "Role", e["name"], withdrawn=bool(e["withdrawn"]))
        block = conn.execute("SELECT id FROM cv_chunks WHERE document_id=? AND level='entity' AND entity_type=? AND entity_key=?",
                             (m["document_id"], m["entity_type"], m["entity_key"])).fetchone()
        span = _period(conn, m["document_id"], m["entity_type"], m["entity_key"])
        edge(f"version:{m['document_id']}", "DESCRIBES", nid, "extracted", 1.0, [block[0]] if block else [],
             valid_from=span[0], valid_to=span[1])
        if e["etype"] == "experience":
            org = re.sub(r"\s+", " ", m["entity_key"]).strip()
            node(f"org:{org.lower()}", "Organisation", org)
            edge(nid, "AT_ORG", f"org:{org.lower()}", "extracted", valid_from=span[0], valid_to=span[1])
        ev = conn.execute("SELECT meta FROM cv_views WHERE level='entity' AND owner_id=?", (e["id"],)).fetchone()
        for dom in (json.loads(ev["meta"]).get("domains") or [])[:2] if ev else []:
            node(f"domain:{dom['category']}", "Domain", dom["label"])
            edge(nid, "IN_DOMAIN", f"domain:{dom['category']}", "inferred", dom["share"])
    skills_seen = set()
    for c in conn.execute("SELECT c.*, m.entity_id FROM cv_chunks c LEFT JOIN cand_members m ON m.document_id=c.document_id "
                          "AND m.entity_type=c.entity_type AND m.entity_key=c.entity_key "
                          "WHERE c.level='claim' AND c.document_id IN (SELECT id FROM cv_documents WHERE variant_id IS NOT NULL)"):
        cid = f"claim:{c['id']}"
        node(cid, "Claim", c["original_text"], kind=c["claim_kind"], numbers=json.loads(c["numbers"]))
        edge(cid, "DERIVED_FROM", f"version:{c['document_id']}", "stated", evidence=[[c["span_start"], c["span_end"]]])
        if c["entity_id"]:
            edge(f"entity:{c['entity_id']}", "HAS_CLAIM", cid, "extracted")
        for s in conn.execute("SELECT DISTINCT skill_id, assertion FROM skill_mentions WHERE document_id=? AND skill_id IS NOT NULL "
                              "AND decision IN ('auto','confirmed') AND start BETWEEN ? AND ?",
                              (c["document_id"], c["span_start"], c["span_end"])):
            if s["assertion"] in ("negated", "interest"):
                continue
            node(f"skill:{s['skill_id']}", "Skill", taxonomy.label(conn, s["skill_id"]))
            skills_seen.add(s["skill_id"])
            edge(cid, "SUPPORTS", f"skill:{s['skill_id']}", "extracted", 1.0 if s["assertion"] == "used" else 0.6)
    for s in conn.execute("SELECT m.document_id, m.entity_type, m.entity_key, m.skill_id, c.entity_id FROM skill_mentions m "
                          "JOIN cand_members c ON c.document_id=m.document_id AND c.entity_type=m.entity_type AND c.entity_key=m.entity_key "
                          "WHERE m.skill_id IS NOT NULL AND m.decision IN ('auto','confirmed') AND m.assertion NOT IN ('negated','interest')"):
        node(f"skill:{s['skill_id']}", "Skill", taxonomy.label(conn, s["skill_id"]))
        skills_seen.add(s["skill_id"])
        edge(f"entity:{s['entity_id']}", "USES", f"skill:{s['skill_id']}", "extracted")
    for sid in list(skills_seen):
        for anc, hops in taxonomy.ancestors(conn, sid).items():
            if hops == 1 or anc in taxonomy.parents(conn, sid):
                node(f"skill:{anc}", "Skill", taxonomy.label(conn, anc))
                edge(f"skill:{sid}", "BROADER", f"skill:{anc}", "taxonomy")
    for r in conn.execute("SELECT * FROM cand_conflicts"):
        typ = "CONFLICTS_WITH" if r["decision"] == "pending" else "SUPERSEDES" if r["decision"].startswith("correction") else None
        if typ == "CONFLICTS_WITH":
            edge(f"claim:{r['a_chunk']}", typ, f"claim:{r['b_chunk']}", "detected")
        elif typ:
            keep = r["decision"].split(":")[1]
            good, bad = (r["a_chunk"], r["b_chunk"]) if keep == "a" else (r["b_chunk"], r["a_chunk"])
            edge(f"claim:{good}", typ, f"claim:{bad}", "user")
    for a in conn.execute("SELECT s.*, o.title FROM application_snapshots s LEFT JOIN opportunities o ON o.id=s.opportunity_id"):
        aid = f"application:{a['opportunity_id']}"
        node(aid, "Application", a["title"] or a["opportunity_id"])
        edge(aid, "USED_VERSION", f"version:{a['document_id']}", "stated",
             valid_from=time.strftime("%Y-%m-%d", time.localtime(a["recorded_at"])))
    return nodes, edges


def _period(conn, doc_id, etype, key) -> tuple[str | None, str | None]:
    from app.candidate.resolve import _span
    r = conn.execute("SELECT value FROM profile_facts WHERE document_id=? AND entity_type=? AND entity_key=? AND field='period'",
                     (doc_id, etype, key)).fetchone()
    sp = _span(json.loads(r["value"])) if r and r["value"] else None
    if not sp:
        return None, None
    fmt = lambda m: None if m >= 10 ** 6 else f"{(m - 1) // 12}-{(m - 1) % 12 + 1:02d}"  # noqa: E731
    return fmt(sp[0]), fmt(sp[1])


def rebuild(conn) -> dict:
    """Bring the graph in line with the vault; retract what no longer holds."""
    nodes, edges = _desired(conn)
    now = _now()
    have_nodes = {r["id"]: r for r in conn.execute("SELECT * FROM kg_nodes WHERE retracted_at IS NULL")}
    for nid, (typ, label, props) in nodes.items():
        old = have_nodes.get(nid)
        if old is None:
            conn.execute("INSERT OR REPLACE INTO kg_nodes (id, type, label, props, recorded_at, retracted_at) VALUES (?,?,?,?,?,NULL)",
                         (nid, typ, label, props, now))
        elif (old["label"], old["props"]) != (label, props):
            conn.execute("UPDATE kg_nodes SET label=?, props=? WHERE id=?", (label, props, nid))
    for nid in set(have_nodes) - set(nodes):
        conn.execute("UPDATE kg_nodes SET retracted_at=? WHERE id=?", (now, nid))
    have = {(r["src"], r["type"], r["dst"]): r for r in conn.execute("SELECT * FROM kg_edges WHERE retracted_at IS NULL")}
    added = retracted = 0
    for key, (w, der, ev, vf, vt) in edges.items():
        old = have.get(key)
        if old is None:
            conn.execute("INSERT INTO kg_edges (src, type, dst, weight, derivation, evidence, valid_from, valid_to, recorded_at) "
                         "VALUES (?,?,?,?,?,?,?,?,?)", (*key, w, der, ev, vf, vt, now))
            added += 1
        elif (old["weight"], old["evidence"], old["valid_from"], old["valid_to"]) != (w, ev, vf, vt):
            conn.execute("UPDATE kg_edges SET weight=?, evidence=?, valid_from=?, valid_to=? WHERE id=?", (w, ev, vf, vt, old["id"]))
    for key in set(have) - set(edges):
        conn.execute("UPDATE kg_edges SET retracted_at=? WHERE id=?", (now, have[key]["id"]))
        retracted += 1
    return {"nodes": len(nodes), "edges": len(edges), "added": added, "retracted": retracted}


# ---------------- queries ----------------

def out_edges(conn, src: str, typ: str | None = None) -> list:
    sql, args = "SELECT * FROM kg_edges WHERE src=? AND retracted_at IS NULL", [src]
    if typ:
        sql, args = sql + " AND type=?", args + [typ]
    return conn.execute(sql, args).fetchall()


def in_edges(conn, dst: str, typ: str | None = None) -> list:
    sql, args = "SELECT * FROM kg_edges WHERE dst=? AND retracted_at IS NULL", [dst]
    if typ:
        sql, args = sql + " AND type=?", args + [typ]
    return conn.execute(sql, args).fetchall()


def _label(conn, nid: str) -> str:
    r = conn.execute("SELECT label FROM kg_nodes WHERE id=?", (nid,)).fetchone()
    return r["label"] if r else nid


def _live_claim(conn, claim_node: str) -> bool:
    """A claim counts if its version is active, or its entity is carried."""
    doc = conn.execute("SELECT c.document_id, d.state, m.entity_id FROM cv_chunks c JOIN cv_documents d ON d.id=c.document_id "
                       "LEFT JOIN cand_members m ON m.document_id=c.document_id AND m.entity_type=c.entity_type "
                       "AND m.entity_key=c.entity_key WHERE c.id=?", (claim_node.split(":", 1)[1],)).fetchone()
    if doc is None:
        return False
    if doc["entity_id"] and conn.execute("SELECT withdrawn FROM cand_entities WHERE id=?", (doc["entity_id"],)).fetchone()[0]:
        return False
    if doc["state"] == "active":
        return True
    from app.candidate.vault import carried
    return any(doc["document_id"] == d for d in carried(conn))


def evidence_paths(conn, skill_ids: list[str], max_hops: int = 2, limit: int = 12) -> list[dict]:
    """Multi-hop evidence for skills, each path explained. Direct evidence
    first; a more specific skill you have (via BROADER) next; a sibling skill
    last and labelled 'related, not the same'."""
    out = []
    have = {r["dst"].split(":", 1)[1] for r in conn.execute(
        "SELECT DISTINCT dst FROM kg_edges WHERE type IN ('SUPPORTS','USES') AND retracted_at IS NULL")}
    for sid in skill_ids:
        target = f"skill:{sid}"
        routes = [(sid, 1.0, [], "direct")]
        for c in have:
            if c == sid:
                continue
            hops = taxonomy.ancestors(conn, c).get(sid)
            if hops is not None and 0 < hops <= max_hops:
                routes.append((c, HOP_DECAY ** hops, [f"{taxonomy.label(conn, c)} is a kind of {taxonomy.label(conn, sid)}"],
                               "narrower"))
            elif taxonomy.parents(conn, c) & taxonomy.parents(conn, sid):
                routes.append((c, SIBLING, [f"{taxonomy.label(conn, c)} and {taxonomy.label(conn, sid)} share a parent"],
                               "sibling"))
        for via, w, why, kind in routes:
            for e in in_edges(conn, f"skill:{via}", "SUPPORTS"):
                if not _live_claim(conn, e["src"]):
                    continue
                ent = in_edges(conn, e["src"], "HAS_CLAIM")
                out.append({"skill": taxonomy.label(conn, sid), "via_skill": taxonomy.label(conn, via), "route": kind,
                            "score": round(w * e["weight"], 3), "claim_id": e["src"].split(":", 1)[1],
                            "claim": _label(conn, e["src"]), "entity": _label(conn, ent[0]["src"]) if ent else None,
                            "path": [_label(conn, target), *why, _label(conn, ent[0]["src"]) if ent else "", "bullet"],
                            "inference": kind != "direct"})
    out.sort(key=lambda x: -x["score"])
    seen, dedup = set(), []
    for p in out:
        if p["claim_id"] not in seen:
            seen.add(p["claim_id"])
            dedup.append(p)
    return dedup[:limit]


def stats(conn) -> dict:
    return {"nodes": {r["type"]: r["n"] for r in conn.execute(
                "SELECT type, COUNT(*) AS n FROM kg_nodes WHERE retracted_at IS NULL GROUP BY type")},
            "edges": {r["type"]: r["n"] for r in conn.execute(
                "SELECT type, COUNT(*) AS n FROM kg_edges WHERE retracted_at IS NULL GROUP BY type")},
            "retracted_edges": conn.execute("SELECT COUNT(*) FROM kg_edges WHERE retracted_at IS NOT NULL").fetchone()[0]}


def map_view(conn, max_entities: int = 14, max_skills: int = 18) -> dict:
    """A small picture for the dashboard: CVs, fields, projects and roles, skills."""
    cvs = [{"id": r["dst"], "label": _label(conn, r["dst"])} for r in out_edges(conn, "cand:me", "HAS_CV")]
    links, ents = [], {}
    for cv in cvs:
        for v in out_edges(conn, cv["id"], "HAS_VERSION"):
            if json.loads(conn.execute("SELECT props FROM kg_nodes WHERE id=?", (v["dst"],)).fetchone()["props"]).get("state") != "active":
                continue
            for d in out_edges(conn, v["dst"], "DESCRIBES"):
                ents.setdefault(d["dst"], set()).add(cv["id"])
    ranked = sorted(ents, key=lambda e: -len(out_edges(conn, e, "HAS_CLAIM")))[:max_entities]
    skill_count: dict[str, int] = {}
    for e in ranked:
        for cv in ents[e]:
            links.append({"from": cv, "to": e, "type": "DESCRIBES"})
        for s in out_edges(conn, e, "USES"):
            skill_count[s["dst"]] = skill_count.get(s["dst"], 0) + 1
    skills = sorted(skill_count, key=lambda s: -skill_count[s])[:max_skills]
    for e in ranked:
        for s in out_edges(conn, e, "USES"):
            if s["dst"] in skills:
                links.append({"from": e, "to": s["dst"], "type": "USES"})
    domains = {}
    for cv in cvs:
        for d in out_edges(conn, cv["id"], "FOR_DOMAIN"):
            domains[d["dst"]] = _label(conn, d["dst"])
            links.append({"from": cv["id"], "to": d["dst"], "type": "FOR_DOMAIN"})
    shared = [e for e in ranked if len(ents[e]) > 1]
    return {"cvs": cvs, "domains": [{"id": k, "label": v} for k, v in domains.items()],
            "entities": [{"id": e, "label": _label(conn, e), "in_cvs": len(ents[e]),
                          "kind": conn.execute("SELECT type FROM kg_nodes WHERE id=?", (e,)).fetchone()["type"]} for e in ranked],
            "skills": [{"id": s, "label": _label(conn, s), "projects": skill_count[s]} for s in skills],
            "links": links, "shared_entities": len(shared)}

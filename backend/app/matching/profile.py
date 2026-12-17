"""The profile as matching sees it: accepted facts only, normalised once per call."""
import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime

from app.core import config
from app.matching import fields as F
from app.matching.normalize import _tz, canonical_degree, window
from app.profile import store
from app.skills import background, taxonomy

CLAIMABLE_GITHUB = {"owner", "committer", "team_stated"}
EVIDENCE_TYPES = ("project", "experience", "achievement")


@dataclass
class Profile:
    cand: dict
    prefs: dict
    degree: dict | None
    fields: list                 # ISCED-F codes of the user's field of study
    field_text: str | None
    field_suggestion: str | None
    programme_years: int | None
    quals: list | None           # None: never recorded; []: the user said none
    availability: dict | None
    scores: dict
    detail: dict
    direct: set
    claimable: set
    entities: list
    occupations: list
    hash: str
    vectors: dict = field(default_factory=dict)

    def status_at(self, ts: float) -> str | None:
        """student / graduate / working at a moment: as the user stated it, else
        from the graduation year (degrees end by June), else unknown."""
        stated = self.cand.get("status")
        if stated:
            return stated
        grad = self.cand.get("graduation_year")
        if grad is None:
            return None
        d = datetime.fromtimestamp(ts, _tz())
        return "student" if (d.year, d.month) < (grad, 7) else "graduate"


def profile_hash(conn, docs: set | None = None) -> str:
    h = hashlib.sha1()
    h.update(json.dumps(sorted(docs) if docs is not None else None).encode())
    for row in conn.execute("SELECT document_id, entity_type, entity_key, entity_id FROM cand_members ORDER BY 1, 2, 3"):
        h.update(json.dumps(list(row)).encode())
    for q in ("SELECT id, status, value FROM profile_facts WHERE active=1 ORDER BY id",
              "SELECT id, decision, skill_id FROM skill_mentions WHERE active=1 ORDER BY id",
              "SELECT url, fetched_at FROM github_evidence ORDER BY url"):
        for row in conn.execute(q):
            h.update(json.dumps(list(row)).encode())
    h.update(json.dumps(config.MATCH_WEIGHTS, sort_keys=True).encode())
    return h.hexdigest()[:16]


def _entity_text(etype: str, key: str, facts: list[dict]) -> str:
    parts = [] if etype == "achievement" else [key]
    for f in facts:
        if f["field"] in ("name", "org", "kind", "link", "contribution_role", "period"):
            continue
        parts.append(str(f["value"]))
    return " ".join(dict.fromkeys(parts))[:1200]


def build(conn, embedder=None, docs: set | None = None) -> "Profile | None":
    """The profile as matching sees it; docs restricts it to what given CV
    versions show (plus what the user said), to score one CV against a posting."""
    accepted = store.facts(conn, accepted_only=True, docs=docs)
    if not accepted:
        return None
    cand = {f["field"]: f["value"] for f in accepted if f["entity_type"] == "candidate"}
    prefs = {f["field"]: f["value"] for f in accepted if f["entity_type"] == "preference"}
    items = store.evidence_items(conn, docs=docs)
    bg = background.build(items, conn)
    direct, claimable = set(), set()
    for it in items:
        if it["assertion"] in ("interest", "negated"):
            continue
        direct.add(it["skill_id"])
        ok = it.get("factor", 1.0) >= 1.0 and (it.get("source") != "github" or it.get("contribution") in CLAIMABLE_GITHUB)
        if ok:
            claimable.add(it["skill_id"])
            claimable |= set(taxonomy.ancestors(conn, it["skill_id"]))

    by_entity, concepts, kinds = defaultdict(list), defaultdict(set), {}
    for f in accepted:
        if f["entity_type"] in EVIDENCE_TYPES:
            by_entity[(f["entity_type"], f["entity_key"])].append(f)
            if f["field"] == "kind":
                kinds[(f["entity_type"], f["entity_key"])] = f["value"]
    for it in items:
        if it["entity_type"] in EVIDENCE_TYPES and it["assertion"] not in ("interest", "negated"):
            concepts[(it["entity_type"], it["entity_key"])].add(it["skill_id"])
    entities = [{"type": t, "kind": kinds.get((t, k), t), "name": k,
                 "text": _entity_text(t, k, fs), "concepts": concepts.get((t, k), set())}
                for (t, k), fs in by_entity.items()]

    degree = canonical_degree(cand.get("degree"))
    field_text = cand.get("field_of_study") or cand.get("branch")
    codes = F.canonical(field_text) or F.canonical(cand.get("degree")) or \
        ([degree["field"]] if degree and degree.get("field") else [])
    qual_facts = [f["value"] for f in accepted if f["entity_type"] == "qualification"]
    quals = None if not qual_facts else [q for q in qual_facts if q.get("qid") not in (None, "none")]
    return Profile(
        cand=cand, prefs=prefs, degree=degree, fields=codes, field_text=field_text,
        field_suggestion=F.suggest(field_text, embedder) if field_text and not codes else None,
        programme_years=cand.get("programme_years") or (degree or {}).get("years"), quals=quals,
        availability=window(prefs.get("availability")), scores=bg["scores"], detail=bg["detail"],
        direct=direct, claimable=claimable, entities=entities,
        occupations=[o["occupation"] for o in bg["occupations"][:3]], hash=profile_hash(conn, docs))

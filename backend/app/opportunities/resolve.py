"""Entity resolution: is this posting one we already know?

Fellegi-Sunter style scoring, sized for a personal inbox:
  for each field, agreement adds log2(m/u) and disagreement adds
  log2((1-m)/(1-u)); a missing field adds nothing.
  m = P(field agrees | same posting)       fixed, documented priors
  u = P(field agrees | different postings) estimated from your own data: the
      share of pairs of known, distinct postings that agree on that field,
      shrunk towards a prior while there are few of them.
So agreement on something common (two internships in Mumbai) counts for little,
and agreement on something rare (the same apply link) counts for a lot.
u must come from records believed to be distinct: the deduplicated opportunities
table, not raw mentions (duplicates among them would inflate u and hide matches).
We do not run EM to learn m (Splink's approach): with tens of postings that
would be noise. Labelled pairs from the evaluation can replace these priors.

Hard rules come first: the same job id in the same namespace is the same
posting; different ids in the same namespace are different postings; clearly
different organisations are never merged automatically.
"""
import itertools
import json
import math
import re

from rapidfuzz import fuzz
from rapidfuzz.distance import JaroWinkler

M = {"title": 0.90, "org": 0.95, "location": 0.80, "deadline": 0.60, "url": 0.50, "skills": 0.60}
U_PRIOR = {"title": 0.05, "org": 0.10, "location": 0.30, "deadline": 0.05, "url": 0.002, "skills": 0.20}
SHRINK = 20          # pseudo-pairs of prior weight when estimating u
PRIOR_MATCH = 0.05   # P(two postings are the same) before looking at fields
MERGE_AT, REVIEW_AT = 0.90, 0.50

_ORG_SUFFIX = re.compile(r"\b(inc|ltd|limited|llp|llc|pvt|private|co|corp|corporation|company|group|plc|"
                         r"technologies|technology|solutions|the|careers?|jobs|recruit\w*|talent|hr|team|"
                         r"hiring|campus|university relations|no ?reply)\b")
_ORG_ALIASES = {"jpmorganchase": "jpmorgan", "jpmorganco": "jpmorgan", "jpmc": "jpmorgan",
                "gs": "goldmansachs", "ms": "morganstanley", "db": "deutschebank"}
_TITLE_EXPAND = {"quant": "quantitative", "sde": "software development engineer", "swe": "software engineer",
                 "ml": "machine learning", "ds": "data science", "ai": "artificial intelligence",
                 "internship": "intern", "interns": "intern", "researcher": "research"}
_TITLE_NOISE = re.compile(r"\b(summer|winter|20\d\d|program(me)?|position|role|opening|opportunity|the|for)\b")


def norm_org(org: str | None) -> str | None:
    if not org:
        return None
    s = re.sub(r"[^a-z0-9 ]", " ", org.lower().replace("&", " "))
    s = _ORG_SUFFIX.sub(" ", s)
    compact = re.sub(r"\s+", "", s)
    return _ORG_ALIASES.get(compact, compact) or None


def norm_title(title: str | None) -> str | None:
    if not title:
        return None
    words = re.findall(r"[a-z0-9+#]+", title.lower())
    words = [_TITLE_EXPAND.get(w, w) for w in words]
    s = _TITLE_NOISE.sub(" ", " ".join(words))
    return re.sub(r"\s+", " ", s).strip() or None


def _agree(field: str, a, b) -> bool | None:
    """True / False, or None when either side is missing."""
    if a in (None, "", [], set()) or b in (None, "", [], set()):
        return None
    if field == "title":
        return fuzz.token_set_ratio(a, b) >= 85
    if field == "org":
        return a == b or JaroWinkler.similarity(a, b) >= 0.90
    if field == "location":
        return bool(set(a) & set(b))
    if field == "skills":
        a, b = set(a), set(b)
        return len(a & b) / len(a | b) >= 0.5
    return a == b


def record(row: dict) -> dict:
    """The comparable view of an opportunity or a new mention."""
    loc = row.get("location") or {}
    if isinstance(loc, str):
        loc = json.loads(loc)
    places = set(loc.get("cities", [])) | ({"remote"} if loc.get("remote") else set())
    return {
        "title": norm_title(row.get("title")), "org": norm_org(row.get("org")),
        "location": places or None,
        "deadline": row.get("deadline_day"),
        "url": row.get("url_canonical"),
        "skills": set(row.get("skills") or []) or None,
        "job_keys": set(row.get("job_keys") or ([row["job_key"]] if row.get("job_key") else [])),
    }


def estimate_u(records: list[dict]) -> dict:
    u = {}
    pairs = list(itertools.combinations(records, 2))
    for f in M:
        agree = total = 0
        for a, b in pairs:
            r = _agree(f, a[f], b[f])
            if r is not None:
                total += 1
                agree += r
        u[f] = (agree + U_PRIOR[f] * SHRINK) / (total + SHRINK)
        u[f] = min(max(u[f], 0.001), 0.5)
    return u


def _key_relation(a: set, b: set) -> str | None:
    if a & b:
        return "same"
    ns_a = {k.split(":")[0]: k for k in a}
    ns_b = {k.split(":")[0]: k for k in b}
    if any(ns in ns_b and ns_a[ns] != ns_b[ns] for ns in ns_a):
        return "conflict"
    return None


def match(a: dict, b: dict, u: dict) -> dict:
    rel = _key_relation(a["job_keys"], b["job_keys"])
    if rel == "same":
        return {"probability": 1.0, "decision": "merge", "explanation": ["same job id"]}
    if rel == "conflict":
        return {"probability": 0.0, "decision": "distinct", "explanation": ["different job ids on the same site"]}
    weight, why = math.log2(PRIOR_MATCH / (1 - PRIOR_MATCH)), []
    for f in M:
        r = _agree(f, a[f], b[f])
        if r is None:
            continue
        w = math.log2(M[f] / u[f]) if r else math.log2((1 - M[f]) / (1 - u[f]))
        weight += w
        why.append(f"{f} {'agrees' if r else 'differs'} ({w:+.1f})")
    p = 1 / (1 + 2 ** (-weight))
    if a["org"] and b["org"] and JaroWinkler.similarity(a["org"], b["org"]) < 0.80:
        p = min(p, 0.3)
        why.append("different organisations: never merged automatically")
    decision = "merge" if p >= MERGE_AT else "review" if p >= REVIEW_AT else "distinct"
    return {"probability": round(p, 4), "decision": decision, "explanation": why}
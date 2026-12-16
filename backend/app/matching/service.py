"""Match opportunities to the profile: eligibility first, then fit, with
explanations, caching (per profile version and posting version) and feedback."""
import hashlib
import json
import time

from app.matching import eligibility, fit
from app.matching import profile as P

STATE_RANK = {"eligible": 0, "needs_verification": 1, "ineligible": 2}
BAND_RANK = {"strong": 0, "good": 1, "stretch": 2}
FEEDBACK_LABELS = {"applied", "interested", "not_interested", "irrelevant"}


def _opp_hash(r) -> str:
    return hashlib.sha1(json.dumps([r["fields"], r["status"], r["application_status"], r["title"], r["org"],
                                    r["location"], r["last_seen"]]).encode()).hexdigest()[:16]


def _posting_text(r, f) -> str:
    parts = [r["title"] or "", r["org"] or ""]
    parts += list(dict.fromkeys(q.get("evidence", "") for q in f.get("requirements") or []))
    return " ".join(x for x in parts if x)[:1000]


def _embed(embedder, texts):
    if embedder is None or not texts:
        return None
    try:
        return embedder.embed(texts)
    except Exception:  # noqa: BLE001 - Ollama down: lexical-only fit
        return None


def _vectors(conn, prof, embedder) -> dict:
    ents = [(e["type"], e["name"]) for e in prof.entities]
    roles = [str(x) for x in (prof.prefs.get("target_roles") or []) + (prof.prefs.get("industries") or [])]
    vecs = _embed(embedder, [e["text"] or e["name"] for e in prof.entities] + roles)
    if vecs is None:
        return {"entities": {}, "roles": [], "ok": False}
    return {"entities": dict(zip(ents, vecs[:len(ents)])), "roles": list(vecs[len(ents):]), "ok": True}


def compute(conn, r, prof, vecs, posting_vec, title_vec) -> dict:
    f = json.loads(r["fields"])
    reqs = f.get("requirements") or []
    elig = eligibility.check(f, r["first_seen"], prof)
    comps = {
        "skills": fit.skills(conn, reqs, prof, (f.get("eligibility") or {}).get("qualifications")),
        "evidence": fit.evidence(conn, reqs, prof, posting_vec, vecs["entities"]),
        "interest": fit.interest(r["title"], r["org"], prof, title_vec, vecs["roles"]),
        "preferences": fit.preferences(f, json.loads(r["location"]) if r["location"] else None, prof),
    }
    total = fit.combine(comps)
    sk = comps["skills"]
    return {
        "opportunity_id": r["id"], "title": r["title"], "org": r["org"], "apply_url": r["apply_url"],
        "deadline_ts": f.get("deadline_ts"), "eligibility": elig, **total,
        "skills": {k: sk.get(k, []) for k in ("matched", "related", "missing_required", "missing_other", "hard_gaps")},
        "best_evidence": comps["evidence"].get("best", []),
        "interest": {k: v for k, v in comps["interest"].items() if k != "score"},
        "preferences": {k: v for k, v in comps["preferences"].items() if k != "score"},
        "semantic": vecs["ok"],
        "note": "Fit is a heuristic (uncalibrated weights); eligibility is only as good as what the posting states.",
    }


def _rows(conn, include_applied: bool, now: float):
    out = []
    for r in conn.execute("SELECT * FROM opportunities WHERE status='open'"):
        f = json.loads(r["fields"])
        if f.get("deadline_ts") and f["deadline_ts"] < now:
            continue
        if r["application_status"] != "none" and not include_applied:
            continue
        out.append(r)
    return out


def run(conn, embedder=None, ids: list[str] | None = None, include_applied=False, now: float | None = None) -> list[dict]:
    now = now or time.time()
    prof = P.build(conn, embedder)
    if prof is None:
        return []
    rows = _rows(conn, include_applied, now) if ids is None else \
        [r for r in conn.execute(f"SELECT * FROM opportunities WHERE id IN ({','.join('?' * len(ids))})", ids)]
    results, todo = [], []
    for r in rows:
        c = conn.execute("SELECT * FROM match_cache WHERE opportunity_id=?", (r["id"],)).fetchone()
        if c and c["profile_hash"] == prof.hash and c["opp_hash"] == _opp_hash(r):
            results.append(json.loads(c["result"]))
        else:
            todo.append(r)
    if todo:
        vecs = _vectors(conn, prof, embedder) if embedder is not None else {"entities": {}, "roles": [], "ok": False}
        texts = [_posting_text(r, json.loads(r["fields"])) for r in todo] + [f"{r['title'] or ''} {r['org'] or ''}" for r in todo]
        pv = _embed(embedder, texts) if vecs["ok"] else None
        with conn:
            for i, r in enumerate(todo):
                res = compute(conn, r, prof, vecs, pv[i] if pv is not None else None,
                              pv[len(todo) + i] if pv is not None else None)
                conn.execute("INSERT OR REPLACE INTO match_cache (opportunity_id, profile_hash, opp_hash, result, computed_at) "
                             "VALUES (?, ?, ?, ?, ?)", (r["id"], prof.hash, _opp_hash(r), json.dumps(res), int(now)))
                results.append(res)
    for res in results:
        d = res.get("deadline_ts")
        res["days_left"] = round((d - now) / 86400, 1) if d else None
    results.sort(key=lambda x: (STATE_RANK[x["eligibility"]["state"]], BAND_RANK[x["band"]],
                                x["days_left"] if x["days_left"] is not None else 1e9, -x["fit"]))
    return results


def brief(res: dict) -> dict:
    e = res["eligibility"]
    return {"opportunity_id": res["opportunity_id"], "title": res["title"], "org": res["org"],
            "eligibility": e["state"],
            "eligibility_reasons": [f"{c['criterion']}: {c['state']}" for c in e["criteria"] if c["state"] in ("fail", "unknown")],
            "fit": res["fit"], "band": res["band"], "completeness": res["completeness"],
            "days_left": res["days_left"],
            "matched": [m["skill"] for m in res["skills"]["matched"]][:4],
            "missing_required": [m["skill"] for m in res["skills"]["missing_required"]][:4],
            "hard_gaps": res["skills"]["hard_gaps"],
            "cite": [f"{b['name']} ({b['kind']})" for b in res["best_evidence"]],
            "to_verify": e["to_verify"]}


def log_event(conn, opp_ids, event):
    with conn:
        conn.executemany("INSERT INTO match_events (opportunity_id, event, at) VALUES (?, ?, ?)",
                         [(i, event, int(time.time())) for i in opp_ids])


def feedback(conn, opp_id: str, rating: int | None, label: str | None, note: str | None) -> dict:
    if rating is None and label is None:
        return {"ok": False, "error": "Give a rating 0-4 or a label."}
    if rating is not None and not 0 <= int(rating) <= 4:
        return {"ok": False, "error": "rating is 0 (irrelevant) to 4 (perfect)"}
    if label is not None and label not in FEEDBACK_LABELS:
        return {"ok": False, "error": f"label is one of {sorted(FEEDBACK_LABELS)}"}
    c = conn.execute("SELECT result FROM match_cache WHERE opportunity_id=?", (opp_id,)).fetchone()
    res = json.loads(c["result"]) if c else {}
    with conn:
        conn.execute("INSERT INTO match_feedback (opportunity_id, rating, label, note, fit, components, at) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?)",
                     (opp_id, rating, label, (note or "")[:300], res.get("fit"),
                      json.dumps(res.get("component_scores")), int(time.time())))
    return {"ok": True, "saved": True}
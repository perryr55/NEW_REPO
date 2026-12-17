"""Profile storage: facts with provenance and status, skill mentions, reviews.

One profile per installation, in the local database (backend/data, not in git).
A fact is used only when accepted: source_matched (quoted from the CV),
user_stated (the user typed it) or user_confirmed (the user approved it in a
review prompt that Hermes cannot answer for them). unverified and conflicting
facts are kept, shown and asked about, but not used. What the user said
directly is always kept.

Several CVs (app/candidate): each upload is filed as a version of a CV the user
named and categorised. A new version replaces the facts of the versions before
it (parked, so rollback restores them); facts of other CVs stay. Facts are
returned under canonical entity names, so the same project described in three
CVs under three names is one project here. An upload not yet filed behaves as
before: it replaces the facts of other unfiled uploads.
"""
import hashlib
import json
import time
from collections import defaultdict

from app.matching import qualifications as Q
from app.profile.verify import ALIASES, CV, SCALARS, STATUSES, scan_mentions, verify_extraction
from app.skills import background, esco, taxonomy
from app.skills.link import resolve

ACCEPTED = ("source_matched", "user_stated", "user_confirmed")
PREFERENCES = {"target_roles": list, "industries": list, "locations": list, "remote_ok": bool,
               "min_stipend_inr_month": int, "stipend_is_hard": bool, "availability": str, "notes": str}


def _h(*parts) -> str:
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:16]


# ---------------- documents ----------------

def add_document(conn, doc: dict) -> int:
    from app.profile.cv_reader import sha
    digest = sha(doc["text"])
    conn.execute("INSERT OR IGNORE INTO cv_documents (sha256, filename, stored_path, text, page_starts, loaded_at) "
                 "VALUES (?, ?, ?, ?, ?, ?)", (digest, doc.get("filename"), doc.get("stored_path"), doc["text"],
                                               json.dumps(doc.get("page_starts") or [0]), int(time.time())))
    conn.commit()
    return conn.execute("SELECT id FROM cv_documents WHERE sha256=?", (digest,)).fetchone()[0]


def get_document(conn, doc_id: int):
    return conn.execute("SELECT * FROM cv_documents WHERE id=?", (doc_id,)).fetchone()


def _cv(row) -> CV:
    return CV(row["text"], json.loads(row["page_starts"] or "[0]"))


# ---------------- writing facts ----------------

def _insert_fact(conn, doc_id, f, status=None):
    conn.execute(
        "INSERT OR REPLACE INTO profile_facts (id, document_id, entity_type, entity_key, field, value, evidence, "
        "span_start, span_end, page, status, reason, method, attribution, source, active, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
        (f"{doc_id or 'u'}:{f['id']}", doc_id, f["entity_type"], f["entity_key"], f["field"], json.dumps(f["value"]),
         f.get("evidence"), f.get("span_start"), f.get("span_end"), f.get("page"), status or f["status"],
         f.get("reason"), f.get("method"), f.get("attribution"), f["source"], int(time.time())))


def _insert_mention(conn, doc_id, m):
    conn.execute(
        "INSERT OR REPLACE INTO skill_mentions (id, document_id, entity_type, entity_key, raw, context, start, "
        "skill_id, assertion, decision, method, source, active) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)",
        (f"{doc_id or 'u'}:{m['id']}", doc_id, m["entity_type"], m["entity_key"], m["raw"], m.get("context"),
         m.get("start"), m.get("skill_id"), m["assertion"], m["decision"], m["method"], m["source"]))


def submit_extraction(conn, doc_id: int, extraction: dict, mode: str = "replace", embedder=None) -> dict:
    row = get_document(conn, doc_id)
    if row is None:
        return {"ok": False, "error": f"No CV document {doc_id}. Call load_cv first."}
    cv = _cv(row)
    facts, problems = verify_extraction(cv, extraction, conn, embedder)
    filed = row["variant_id"] is not None if "variant_id" in row.keys() else False
    with conn:
        if mode == "replace" and filed:
            conn.execute("UPDATE profile_facts SET active=0 WHERE source='cv' AND document_id=?", (doc_id,))
            conn.execute("UPDATE skill_mentions SET active=0 WHERE source='cv' AND document_id=?", (doc_id,))
        elif mode == "replace":
            unfiled = "(SELECT id FROM cv_documents WHERE variant_id IS NULL)"
            conn.execute(f"UPDATE profile_facts SET active=0 WHERE source='cv' AND document_id IN {unfiled}")
            conn.execute(f"UPDATE skill_mentions SET active=0 WHERE source='cv' AND document_id IN {unfiled}")
        else:
            for et, ek, fd in _touched(extraction) | {(f["entity_type"], f["entity_key"], f["field"]) for f in facts}:
                conn.execute("UPDATE profile_facts SET active=0 WHERE source='cv' AND document_id=? AND entity_type=? "
                             "AND entity_key=? AND field=? AND status IN ('unverified', 'source_matched')",
                             (doc_id, et, ek, fd))
        for f in facts:
            _insert_fact(conn, doc_id, f)
        all_facts = [_row_fact(r) for r in conn.execute(
            "SELECT * FROM profile_facts WHERE document_id=? AND active=1", (doc_id,))]
        conn.execute("UPDATE skill_mentions SET active=0 WHERE source='cv' AND document_id=? "
                     "AND method IN ('scan', 'esco_scan')", (doc_id,))
        for m in scan_mentions(cv, all_facts, conn):
            _insert_mention(conn, doc_id, m)
    accepted = [f for f in facts if f["status"] == "source_matched"]
    held = [f for f in facts if f["status"] != "source_matched"]
    return {"ok": True, "document_id": doc_id, "accepted": len(accepted), "set_aside": len(held),
            "set_aside_items": [{"what": f"{f['entity_type']} '{f['entity_key']}' {f['field']}",
                                 "value": f["value"], "reason": f["reason"]} for f in held],
            "fix": "Correct set-aside items and call again with mode='merge' (send the full corrected list for each "
                   "field you touch), or leave them for review_profile." if held else None,
            "problems": problems, **summary(conn)}


def _touched(data: dict) -> set:
    """(entity, field) pairs a merge submission speaks for, including emptied lists,
    so moving a claim to the right project also clears it from the wrong one."""
    out = set()
    keys = {"projects": ("project", "name", {"description": "description", "tech": "tech", "outcomes": "outcome", "link": "link"}),
            "experience": ("experience", "org", {"role": "role", "period": "period", "highlights": "highlight", "kind": "kind"})}
    for section, (etype, name_key, fields) in keys.items():
        for item in data.get(section) or []:
            if isinstance(item, dict) and item.get(name_key):
                out |= {(etype, item[name_key], f) for k, f in fields.items() if k in item}
    for field in (data.get("candidate") or {}):
        out.add(("candidate", "me", ALIASES.get(field, field)))
    return out


def _row_fact(r) -> dict:
    d = dict(r)
    d["value"] = json.loads(d["value"]) if d["value"] else None
    return d


def update_from_user(conn, fields: dict, embedder=None) -> dict:
    errors, notes = [], []
    with conn:
        for key, value in fields.items():
            key = ALIASES.get(key, key)
            if key in SCALARS:
                try:
                    v = SCALARS[key](value)
                except (TypeError, ValueError):
                    errors.append(f"{key}: '{value}' is not a {SCALARS[key].__name__}")
                    continue
                if key == "status":
                    v = v.lower().strip()
                if ((key == "cgpa" and not 0 <= v <= 10) or (key == "graduation_year" and not 1980 <= v <= 2040)
                        or (key.endswith("percent") or key == "percentage") and not 0 <= v <= 100
                        or (key == "status" and v not in STATUSES)
                        or (key in ("active_backlogs", "work_experience_years") and v < 0)):
                    errors.append(f"{key}: {v} is out of range" + (f" (one of {sorted(STATUSES)})" if key == "status" else ""))
                    continue
                cv_fact = conn.execute("SELECT id, value FROM profile_facts WHERE active=1 AND source='cv' AND "
                                       "entity_type='candidate' AND field=? AND status IN ('source_matched', 'conflicting')",
                                       (key,)).fetchone()
                conn.execute("UPDATE profile_facts SET active=0 WHERE source='user' AND entity_type='candidate' AND field=?", (key,))
                status = "user_stated"
                if cv_fact and json.loads(cv_fact["value"]) != v:
                    status = "conflicting"
                    conn.execute("UPDATE profile_facts SET status='conflicting' WHERE id=?", (cv_fact["id"],))
                    notes.append(f"{key}: your CV says {json.loads(cv_fact['value'])}, you said {v}. "
                                 "Neither is used until you choose in review_profile.")
                _insert_fact(conn, None, {"id": _h("user", key, v), "entity_type": "candidate", "entity_key": "me",
                                          "field": key, "value": v, "source": "user", "status": status})
            elif key in PREFERENCES:
                typ = PREFERENCES[key]
                if typ is list:
                    v = [value] if isinstance(value, str) else list(value or [])
                    v = [str(x).strip() for x in v if str(x).strip()]
                elif typ is int:
                    try:
                        v = max(0, int(str(value).replace(",", "")))
                    except ValueError:
                        errors.append(f"{key}: '{value}' is not a number")
                        continue
                elif typ is bool:
                    v = value if isinstance(value, bool) else str(value).lower() in {"yes", "true", "y"}
                else:
                    v = str(value)[:300]
                conn.execute("UPDATE profile_facts SET active=0 WHERE entity_type='preference' AND field=?", (key,))
                _insert_fact(conn, None, {"id": _h("pref", key, v), "entity_type": "preference", "entity_key": "me",
                                          "field": key, "value": v, "source": "user", "status": "user_stated"})
            elif key in ("project_links", "contributions") and isinstance(value, dict):
                field = "link" if key == "project_links" else "contribution_role"
                for name, v in value.items():
                    v = str(v).strip()
                    if field == "link" and not v.startswith("https://github.com/"):
                        errors.append(f"project_links: '{v}' is not a https://github.com/owner/repo link")
                        continue
                    if not _project_exists(conn, name):
                        notes.append(f"No project named '{name}' in the profile; saved anyway as a new project.")
                        _insert_fact(conn, None, {"id": _h("proj", name), "entity_type": "project", "entity_key": name,
                                                  "field": "name", "value": name, "source": "user", "status": "user_stated"})
                    _insert_fact(conn, None, {"id": _h(field, name, v), "entity_type": "project", "entity_key": name,
                                              "field": field, "value": v.rstrip("/") if field == "link" else v[:300],
                                              "source": "user", "status": "user_stated"})
            elif key == "qualifications":
                items = [value] if isinstance(value, str) else list(value or [])
                none = not items or all(str(x).strip().lower() in ("none", "no", "") for x in items)
                parsed = [] if none else [(x, Q.parse(str(x))) for x in items]
                bad = [x for x, p in parsed if not p]
                if bad:
                    errors.append(f"qualifications: not recognised: {bad}. Known: CA, CS, CMA, CFA, FRM, ACCA, CPA, "
                                  "NISM, actuarial, PMP, Bar Council (with stage and cleared/pursuing).")
                    continue
                conn.execute("UPDATE profile_facts SET active=0 WHERE source='user' AND entity_type='qualification'")
                if none:
                    _insert_fact(conn, None, {"id": _h("qual", "none"), "entity_type": "qualification", "entity_key": "none",
                                              "field": "qualification", "value": {"qid": "none"}, "source": "user",
                                              "status": "user_stated"})
                for raw, p in parsed:
                    _insert_fact(conn, None, {"id": _h("qual", raw), "entity_type": "qualification", "entity_key": p["qid"],
                                              "field": "qualification", "value": p, "source": "user", "status": "user_stated"})
            elif key == "add_skills" and isinstance(value, list):
                for raw in value:
                    for link in resolve(str(raw), conn=conn, embedder=embedder):
                        _insert_mention(conn, None, {"id": _h("uskill", raw, link.get("skill_id")), "entity_type": "user",
                                                     "entity_key": "me", "raw": str(raw), "skill_id": link.get("skill_id"),
                                                     "assertion": "stated", "decision": link["decision"],
                                                     "method": link["method"], "source": "user"})
            else:
                errors.append(f"Unknown field '{key}'")
    return {"ok": not errors, "errors": errors, "notes": notes, **summary(conn)}


def _project_exists(conn, name) -> bool:
    return conn.execute("SELECT 1 FROM profile_facts WHERE active=1 AND entity_type='project' AND field='name' "
                        "AND lower(entity_key)=lower(?) AND status IN ('source_matched','user_stated','user_confirmed')",
                        (name,)).fetchone() is not None


def save_github(conn, project: str, evidence: dict) -> None:
    with conn:
        conn.execute("INSERT OR REPLACE INTO github_evidence (url, project, data, fetched_at) VALUES (?, ?, ?, ?)",
                     (evidence["url"].rstrip("/"), project, json.dumps(evidence), int(time.time())))


# ---------------- reading ----------------

def _canon(conn) -> dict:
    try:
        from app.candidate.resolve import canonical_map
        return canonical_map(conn)
    except Exception:  # noqa: BLE001 - before the vault tables exist
        return {}


def _canonicalise(rows: list[dict], canon: dict) -> list[dict]:
    """Show facts under their canonical project/role name, once per distinct value."""
    if not canon:
        return rows
    out, seen = [], set()
    for f in rows:
        c = canon.get((f.get("document_id"), f["entity_type"], f["entity_key"]))
        if c:
            f = {**f, "entity_key_raw": f["entity_key"], "entity_key": c["name"], "entity_id": c["entity_id"]}
            key = (f["entity_type"], f["entity_key"], f["field"], json.dumps(f["value"], sort_keys=True, default=str))
            if key in seen:
                continue
            seen.add(key)
        out.append(f)
    return out


def facts(conn, accepted_only=False, docs: set | None = None) -> list[dict]:
    """Active facts. docs: only these CV versions (plus what the user said), to
    see the profile as one CV shows it."""
    sql, args = "SELECT * FROM profile_facts WHERE active=1", []
    if accepted_only:
        sql += f" AND status IN {ACCEPTED}"
    if docs is not None:
        ids = sorted(docs) or [-1]
        sql += f" AND (document_id IS NULL OR document_id IN ({','.join('?' * len(ids))}))"
        args += ids
    rows = [_row_fact(r) for r in conn.execute(sql + " ORDER BY created_at, rowid", args)]
    return _canonicalise(rows, _canon(conn))


def github_rows(conn) -> dict[str, dict]:
    return {r["project"].lower(): {**json.loads(r["data"]), "project": r["project"]}
            for r in conn.execute("SELECT project, data FROM github_evidence")}


def evidence_items(conn, docs: set | None = None) -> list[dict]:
    """All accepted evidence of skills, for the background roll-up (optionally as
    one CV shows it). Project and role names are canonical across CVs."""
    items, canon = [], _canon(conn)
    for r in conn.execute("SELECT * FROM skill_mentions WHERE active=1 AND skill_id IS NOT NULL AND decision IN ('auto','confirmed')"):
        if docs is not None and r["document_id"] is not None and r["document_id"] not in docs:
            continue
        c = canon.get((r["document_id"], r["entity_type"], r["entity_key"]))
        items.append({"skill_id": r["skill_id"], "entity_type": r["entity_type"],
                      "entity_key": c["name"] if c else r["entity_key"],
                      "assertion": r["assertion"], "source": r["source"], "raw": r["raw"]})
    accepted = facts(conn, accepted_only=True, docs=docs)
    for f in accepted:
        if f["field"] == "skill":
            v = f["value"]
            weak = f.get("method") == "inferred" and f["status"] != "user_confirmed"
            for link in v.get("links", []):
                items.append({"skill_id": link["skill_id"], "entity_type": v.get("entity_type", "skill"),
                              "entity_key": v.get("entity_key", f["entity_key"]), "assertion": v.get("assertion", "listed"),
                              "source": "cv" if f["source"] == "cv" else "user", "raw": v["name"],
                              "factor": 0.5 if weak or link.get("link") == "suggested" else 1.0})
        elif f["field"] == "tech":
            for link in resolve(str(f["value"]), conn=conn):
                if link["decision"] == "auto":
                    items.append({"skill_id": link["skill_id"], "entity_type": "project", "entity_key": f["entity_key"],
                                  "assertion": "used", "source": "cv", "raw": f["value"]})
    roles = {f["entity_key"].lower() for f in accepted if f["field"] == "contribution_role"}
    shown = {f["entity_key"].lower() for f in accepted if f["entity_type"] == "project"} | \
        {str(f.get("entity_key_raw", "")).lower() for f in accepted if f["entity_type"] == "project"}
    for project, gh in github_rows(conn).items():
        if docs is not None and project not in shown:
            continue
        contribution = gh.get("contribution", "unknown")
        if contribution in ("not_found", "unknown") and project in roles:
            contribution = "team_stated"
        for fw in gh.get("frameworks", []):
            for link in resolve(fw["skill"], conn=conn):
                if link["decision"] == "auto":
                    items.append({"skill_id": link["skill_id"], "entity_type": "project", "entity_key": gh["project"],
                                  "assertion": "used", "source": "github", "contribution": contribution, "raw": fw["skill"]})
    return items


def review_items(conn) -> list[dict]:
    """Everything waiting for the user's decision, numbered for the review prompt."""
    out = []
    by_field = defaultdict(list)
    for f in facts(conn):
        if f["status"] == "conflicting":
            by_field[(f["entity_type"], f["entity_key"], f["field"])].append(f)
        elif f["status"] == "unverified":
            shown = f["value"]["name"] if f["field"] == "skill" else _short(f["value"])
            label = f"skill '{shown}'" if f["field"] == "skill" else \
                f"{f['entity_type']} '{f['entity_key']}' {f['field']}: {shown}"
            out.append({"kind": "fact", "fact_ids": [f["id"]], "text": f"{label} (set aside: {f['reason']})"})
        elif f["field"] == "skill" and not f["value"].get("links") and (f["value"].get("link_review") or {}).get("skill_id"):
            lr = f["value"]["link_review"]
            out.append({"kind": "skill_link", "fact_ids": [f["id"]], "skill_id": lr["skill_id"],
                        "text": f"skill '{f['value']['name']}' = {taxonomy.label(conn, lr['skill_id'])}? ({lr.get('reason')})"})
        elif f["field"] == "skill" and f.get("method") == "inferred" and f["status"] == "source_matched":
            out.append({"kind": "fact", "fact_ids": [f["id"]],
                        "text": f"skill '{f['value']['name']}' shown by \"{_short(f.get('evidence') or '')}\"? "
                                "(inferred from meaning; confirm to use it in letters)"})
    for (et, ek, fd), group in by_field.items():
        cv = next((g for g in group if g["source"] == "cv"), None)
        user = next((g for g in group if g["source"] == "user"), None)
        if cv and user:
            out.append({"kind": "conflict", "fact_ids": [cv["id"], user["id"]],
                        "text": f"{fd}: (a) CV says {cv['value']}  (b) you said {user['value']}"})
    for r in conn.execute("SELECT * FROM skill_mentions WHERE active=1 AND decision='review'"):
        out.append({"kind": "mention_link", "mention_id": r["id"], "skill_id": r["skill_id"],
                    "text": f"skill '{r['raw']}' = {taxonomy.label(conn, r['skill_id']) if r['skill_id'] else '?'}?"})
    for i, item in enumerate(out, 1):
        item["n"] = i
    return out


def _short(v) -> str:
    s = v if isinstance(v, str) else json.dumps(v)
    return s if len(s) <= 90 else s[:87] + "..."


def apply_review(conn, items: list[dict], accept: set[str], reject: set[str]) -> dict:
    done = {"accepted": 0, "rejected": 0}
    with conn:
        for it in items:
            n = str(it["n"])
            if it["kind"] == "conflict":
                choice = "a" if f"{n}a" in accept else "b" if f"{n}b" in accept else None
                if choice:
                    keep, drop = (it["fact_ids"][0], it["fact_ids"][1]) if choice == "a" else (it["fact_ids"][1], it["fact_ids"][0])
                    conn.execute("UPDATE profile_facts SET status='user_confirmed' WHERE id=?", (keep,))
                    conn.execute("UPDATE profile_facts SET status='rejected', active=0 WHERE id=?", (drop,))
                    done["accepted"] += 1
                continue
            if n in accept:
                if it["kind"] == "fact":
                    row = conn.execute("SELECT field, value FROM profile_facts WHERE id=?", (it["fact_ids"][0],)).fetchone()
                    if row["field"] == "skill":
                        v = json.loads(row["value"])
                        v["claimable"] = True
                        conn.execute("UPDATE profile_facts SET value=? WHERE id=?", (json.dumps(v), it["fact_ids"][0]))
                    conn.execute("UPDATE profile_facts SET status='user_confirmed' WHERE id=?", (it["fact_ids"][0],))
                elif it["kind"] == "skill_link":
                    row = conn.execute("SELECT value FROM profile_facts WHERE id=?", (it["fact_ids"][0],)).fetchone()
                    v = json.loads(row["value"])
                    v["links"] = [{"skill_id": it["skill_id"], "via": "confirmed by you", "link": "confirmed"}]
                    v["claimable"] = True
                    conn.execute("UPDATE profile_facts SET value=?, status='user_confirmed' WHERE id=?",
                                 (json.dumps(v), it["fact_ids"][0]))
                else:
                    conn.execute("UPDATE skill_mentions SET decision='confirmed' WHERE id=?", (it["mention_id"],))
                done["accepted"] += 1
            elif n in reject:
                if it["kind"] in ("fact", "skill_link"):
                    conn.execute("UPDATE profile_facts SET status='rejected', active=0 WHERE id=?", (it["fact_ids"][0],))
                else:
                    conn.execute("UPDATE skill_mentions SET decision='rejected' WHERE id=?", (it["mention_id"],))
                done["rejected"] += 1
    return done


def view(conn) -> dict:
    from app.profile.questions import gaps
    accepted = facts(conn, accepted_only=True)
    cand = {f["field"]: {"value": f["value"], "status": f["status"], "evidence": f.get("evidence")}
            for f in accepted if f["entity_type"] == "candidate"}
    prefs = {f["field"]: f["value"] for f in accepted if f["entity_type"] == "preference"}
    gh = github_rows(conn)
    entities = defaultdict(lambda: defaultdict(list))
    for f in accepted:
        if f["entity_type"] in ("project", "experience", "achievement"):
            entry = {"value": f["value"], "status": f["status"]}
            if f.get("attribution"):
                entry["attribution"] = f["attribution"]
            entities[(f["entity_type"], f["entity_key"])][f["field"]].append(entry)
    projects, jobs, achievements = [], [], []
    for (et, key), fields in entities.items():
        item = {"name": key, **{k: (v if k in ("tech", "outcome", "highlight") else v[0]) for k, v in fields.items()
                                if k not in ("name", "org", "text")}}
        if et == "project":
            g = gh.get(key.lower())
            if g:
                item["github"] = {k: v for k, v in g.items() if k != "untrusted_readme_excerpt"}
            projects.append(item)
        elif et == "experience":
            jobs.append(item)
        else:
            achievements.append({"text": key, **({"attribution": fields["text"][0].get("attribution")}
                                                 if fields.get("text") and fields["text"][0].get("attribution") else {})})
    bg = background.build(evidence_items(conn), conn)
    unlinked = sorted({f["value"]["name"] for f in accepted if f["field"] == "skill" and not f["value"].get("links")})
    queue = review_items(conn)
    return {"has_profile": bool(accepted), "taxonomy": {"esco_imported": esco.available(conn)},
            "candidate": cand, "preferences": prefs, "projects": projects,
            "qualifications": [f["value"] for f in accepted if f["entity_type"] == "qualification"],
            "experience": jobs, "achievements": achievements, "background": bg["areas"], "skills": bg["skills"],
            "closest_occupations": bg["occupations"],
            "claimable_skills": sorted({f["value"]["name"] for f in accepted if f["field"] == "skill"
                                        and f["value"].get("claimable")}),
            "interests": bg["interests"], "unlinked_skills": unlinked, "review_queue": len(queue),
            "background_note": bg["note"], **gaps(conn, accepted, gh)}


def summary(conn) -> dict:
    v = view(conn)
    return {"has_profile": v["has_profile"],
            "top_areas": [f"{a['label']} ({a['level']})" for a in v["background"][:6]],
            "closest_occupations": [o["occupation"] for o in v["closest_occupations"][:3]],
            "review_queue": v["review_queue"], "questions": v["questions"],
            "github_to_analyze": v["github_to_analyze"], "complete": v["complete"]}

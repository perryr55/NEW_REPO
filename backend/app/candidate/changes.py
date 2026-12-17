"""What changed between CV versions, and what it means.

Diff, section by section, of a new version against the one it revises:
  unchanged  same normalised text: its vector and links are reused
  modified   same section and entity, similar wording (RapidFuzz >= 80);
             the numbers that changed are listed
  added      new bullets and new projects
  removed    gone from this version

A project missing from the new version is NOT deleted from the profile.
Omission is not withdrawal: people cut projects to fit one page. It stays in
the profile, marked "left out of <CV> v4", and the user is asked once whether
it is still true (keep) or no longer true (withdraw).

Conflicts are checked by code, before any language model: the same metric of
the same project with a different value ("ROC-AUC 0.82" vs "0.87") is flagged
and both values are held out of letters until the user says whether one
corrects the other or they are separate experiments. The higher number is
never picked automatically. A skill described more strongly in a newer CV
("familiar with" -> "advanced") with no new project showing it is flagged as an
unsupported increase.
"""
import json
import re
import time

from rapidfuzz import fuzz

from app.candidate.chunking import norm
from app.letters.pack import numbers

_STOP = {"of", "at", "by", "to", "is", "was", "a", "an", "the", "with", "and", "in", "on", "for", "achieved",
         "achieving", "reached", "got", "scored", "score", "approximately", "about", "over", "around", "nearly"}
_LEVELS = [(1, r"familiar|basic|beginner|exposure|learning|elementary|introductory"),
           (2, r"intermediate|working knowledge|proficient|good command|hands-on"),
           (3, r"advanced|expert|strong|fluent|extensive|deep")]


def _metric_values(text: str) -> list[tuple[str, str, str]]:
    """(metric label, value, unit): 'ROC-AUC of 0.82' -> ('roc auc', '0.82', '')."""
    out = []
    for m in re.finditer(r"(\d+(?:[.,]\d+)?)\s*(%|x\b|\u00d7)?", text):
        before = re.findall(r"[A-Za-z][A-Za-z\-]+", text[max(0, m.start() - 40):m.start()])
        words = " ".join(w.lower().replace("-", " ") for w in before if w.lower() not in _STOP).split()[-2:]
        if not words or re.fullmatch(r"(?:19|20)\d{2}", m.group(1)):
            continue
        out.append((" ".join(words), m.group(1).replace(",", ""), (m.group(2) or "").replace("\u00d7", "x")))
    return out


def _claims(conn, doc_id: int) -> list:
    return conn.execute("SELECT c.*, m.entity_id FROM cv_chunks c LEFT JOIN cand_members m ON m.document_id=c.document_id "
                        "AND m.entity_type=c.entity_type AND m.entity_key=c.entity_key "
                        "WHERE c.document_id=? AND c.level='claim' ORDER BY c.position", (doc_id,)).fetchall()


def _strip_numbers(text: str) -> str:
    return re.sub(r"\d+(?:[.,]\d+)?", "#", norm(text))


def diff(conn, doc_id: int) -> dict:
    """Compare a version with its parent; store the result in cv_changes."""
    parent = conn.execute("SELECT parent_id FROM cv_documents WHERE id=?", (doc_id,)).fetchone()
    parent = parent["parent_id"] if parent else None
    conn.execute("DELETE FROM cv_changes WHERE document_id=? AND decision IN ('n/a', 'pending')", (doc_id,))
    if not parent:
        return {"parent": None}
    new, old = _claims(conn, doc_id), _claims(conn, parent)
    now = int(time.time())
    old_by_hash = {}
    for o in old:
        old_by_hash.setdefault(o["norm_hash"], []).append(o)
    matched_old, out = set(), {"added": [], "modified": [], "removed": [], "unchanged": 0}
    rest = []
    for n in new:
        hit = next((o for o in old_by_hash.get(n["norm_hash"], []) if o["id"] not in matched_old), None)
        if hit:
            matched_old.add(hit["id"])
            out["unchanged"] += 1
            continue
        rest.append(n)
    for n in rest:
        pool = [o for o in old if o["id"] not in matched_old and o["section_kind"] == n["section_kind"]
                and (o["entity_id"] == n["entity_id"] or not (o["entity_id"] or n["entity_id"]))]
        best = max(pool, key=lambda o: fuzz.token_set_ratio(_strip_numbers(o["original_text"]), _strip_numbers(n["original_text"])),
                   default=None)
        if best and fuzz.token_set_ratio(_strip_numbers(best["original_text"]), _strip_numbers(n["original_text"])) >= 80:
            matched_old.add(best["id"])
            before, after = set(numbers(best["original_text"])), set(numbers(n["original_text"]))
            detail = {"before": best["original_text"], "after": n["original_text"],
                      "numbers_removed": sorted(f"{v}{u}" for v, u in before - after),
                      "numbers_added": sorted(f"{v}{u}" for v, u in after - before)}
            out["modified"].append(detail)
            conn.execute("INSERT INTO cv_changes (document_id, parent_id, kind, section_kind, entity_id, old_chunk, new_chunk, "
                         "detail, created_at) VALUES (?,?,?,?,?,?,?,?,?)", (doc_id, parent, "modified", n["section_kind"],
                                                                            n["entity_id"], best["id"], n["id"], json.dumps(detail), now))
        else:
            out["added"].append(n["original_text"])
            conn.execute("INSERT INTO cv_changes (document_id, parent_id, kind, section_kind, entity_id, new_chunk, detail, "
                         "created_at) VALUES (?,?,?,?,?,?,?,?)", (doc_id, parent, "added", n["section_kind"], n["entity_id"],
                                                                  n["id"], json.dumps({"text": n["original_text"]}), now))
    gone_entities = {o["entity_id"] for o in old if o["entity_id"]} - {n["entity_id"] for n in new if n["entity_id"]}
    for o in old:
        if o["id"] in matched_old or o["entity_id"] in gone_entities:
            continue
        out["removed"].append(o["original_text"])
        conn.execute("INSERT INTO cv_changes (document_id, parent_id, kind, section_kind, entity_id, old_chunk, detail, created_at) "
                     "VALUES (?,?,?,?,?,?,?,?)", (doc_id, parent, "removed", o["section_kind"], o["entity_id"], o["id"],
                                                  json.dumps({"text": o["original_text"]}), now))
    out["removed_entities"] = []
    for eid in gone_entities:
        e = conn.execute("SELECT name, etype FROM cand_entities WHERE id=?", (eid,)).fetchone()
        prior = conn.execute("SELECT decision FROM cv_changes WHERE kind='removed' AND entity_id=? AND old_chunk IS NULL "
                             "AND decision IN ('keep','withdraw') ORDER BY id DESC LIMIT 1", (eid,)).fetchone()
        decision = prior["decision"] if prior else "pending"
        conn.execute("INSERT INTO cv_changes (document_id, parent_id, kind, entity_id, detail, decision, created_at) "
                     "VALUES (?,?,?,?,?,?,?)", (doc_id, parent, "removed", eid,
                                                json.dumps({"entity": e["name"], "etype": e["etype"]}), decision, now))
        out["removed_entities"].append({"entity_id": eid, "name": e["name"], "decision": decision})
    out["parent"] = parent
    return out


def removals(conn) -> list[dict]:
    """Projects and roles left out of a newer version, waiting for the user."""
    out = []
    for r in conn.execute("SELECT c.*, d.version_no FROM cv_changes c JOIN cv_documents d ON d.id=c.document_id "
                          "WHERE c.kind='removed' AND c.old_chunk IS NULL AND c.decision='pending' ORDER BY c.id"):
        dt = json.loads(r["detail"])
        out.append({"change_id": r["id"], "entity_id": r["entity_id"], "name": dt["entity"], "kind": dt["etype"],
                    "left_out_of": _label(conn, r["document_id"]),
                    "question": f"'{dt['entity']}' is not in {_label(conn, r['document_id'])}. Is it still true "
                                "(keep it in your profile) or no longer true (withdraw it everywhere)?"})
    return out


def _label(conn, doc_id):
    from app.candidate.vault import label
    return label(conn, doc_id)


def decide_removal(conn, change_id: int, keep: bool) -> dict:
    from app.candidate.vault import sync_activity
    r = conn.execute("SELECT * FROM cv_changes WHERE id=? AND kind='removed'", (change_id,)).fetchone()
    if r is None:
        return {"ok": False, "error": f"No removal {change_id}."}
    with conn:
        conn.execute("UPDATE cv_changes SET decision=?, decided_at=? WHERE id=?",
                     ("keep" if keep else "withdraw", int(time.time()), change_id))
        if not keep and r["entity_id"]:
            conn.execute("UPDATE cand_entities SET withdrawn=1 WHERE id=?", (r["entity_id"],))
        sync_activity(conn)
    return {"ok": True, "kept": keep}


# ---------------- conflicts ----------------

def _live_claims_by_entity(conn) -> dict[str, list]:
    from app.candidate.views import live_claims
    out: dict[str, list] = {}
    for r in live_claims(conn):
        if r["entity_id"]:
            out.setdefault(r["entity_id"], []).append(r)
    return out


def _hold(conn, chunk_id: str, hold: bool) -> None:
    """Mark (or release) the facts behind a claim as conflicting, so letters do not use them."""
    c = conn.execute("SELECT * FROM cv_chunks WHERE id=?", (chunk_id,)).fetchone()
    if c is None or not c["entity_key"]:
        return
    nums = [v for v, _ in numbers(c["original_text"])]
    for f in conn.execute("SELECT id, value, status, reason FROM profile_facts WHERE document_id=? AND entity_type=? AND entity_key=? "
                          "AND field IN ('outcome','highlight','description')", (c["document_id"], c["entity_type"], c["entity_key"])):
        val = json.loads(f["value"]) if f["value"] else ""
        if not any(n in str(val) for n in nums):
            continue
        if hold and f["status"] != "conflicting":
            conn.execute("UPDATE profile_facts SET status='conflicting', reason=? WHERE id=?",
                         (json.dumps({"was": f["status"], "why": "metric differs in another CV"}), f["id"]))
        elif not hold and f["status"] == "conflicting":
            try:
                was = json.loads(f["reason"] or "{}").get("was", "source_matched")
            except ValueError:
                was = "source_matched"
            conn.execute("UPDATE profile_facts SET status=?, reason=NULL WHERE id=?", (was, f["id"]))


def detect(conn) -> dict:
    """Metric conflicts within each canonical entity across live CVs, and
    unsupported proficiency increases between versions of one CV."""
    found = 0
    for eid, claims in _live_claims_by_entity(conn).items():
        for i, a in enumerate(claims):
            for b in claims[i + 1:]:
                if a["document_id"] == b["document_id"]:
                    continue
                for la, va, ua in _metric_values(a["original_text"]):
                    for lb, vb, ub in _metric_values(b["original_text"]):
                        if ua == ub and va != vb and fuzz.ratio(la, lb) >= 85:
                            found += _record(conn, "metric", eid, a["id"], b["id"],
                                             {"metric": la, "a": f"{va}{ua}", "b": f"{vb}{ub}", "a_text": a["original_text"],
                                              "b_text": b["original_text"]})
    for r in conn.execute("SELECT id, parent_id FROM cv_documents WHERE parent_id IS NOT NULL AND state='active'"):
        found += _proficiency(conn, r["parent_id"], r["id"])
    return {"new_conflicts": found}


def _record(conn, kind, eid, a, b, detail) -> int:
    a, b = sorted([a, b])
    cur = conn.execute("INSERT OR IGNORE INTO cand_conflicts (kind, entity_id, a_chunk, b_chunk, detail, created_at) "
                       "VALUES (?,?,?,?,?,?)", (kind, eid, a, b, json.dumps(detail), int(time.time())))
    if cur.rowcount and kind == "metric":
        _hold(conn, a, True)
        _hold(conn, b, True)
    return cur.rowcount


def _prof(text: str, skill: str) -> int | None:
    """Proficiency words in the same list item as the skill ('advanced SQL',
    'SQL (familiar)'), not anywhere on the line."""
    for item in re.split(r"[,;|/\u2022]", text.lower()):
        if re.search(rf"(?<![a-z]){re.escape(skill.lower())}(?![a-z])", item):
            lv = [n for n, pat in _LEVELS if re.search(rf"\b(?:{pat})", item)]
            return max(lv) if lv else None
    return None


def _proficiency(conn, old_doc: int, new_doc: int) -> int:
    from app.skills.link import scan_all
    tools_old = [r["original_text"] for r in conn.execute(
        "SELECT original_text FROM cv_chunks WHERE document_id=? AND level='claim' AND claim_kind IN ('tool','other','description')", (old_doc,))]
    found = 0
    for r in conn.execute("SELECT id, original_text FROM cv_chunks WHERE document_id=? AND level='claim' "
                          "AND claim_kind IN ('tool','other','description')", (new_doc,)):
        for m in scan_all(r["original_text"], conn):
            raw = r["original_text"][m["start"]:m["end"]]
            new_lv = _prof(r["original_text"], raw)
            olds = [(t, _prof(t, raw)) for t in tools_old if raw.lower() in t.lower()]
            old_lv = max((lv for _, lv in olds if lv), default=None)
            if new_lv and old_lv and new_lv > old_lv:
                shown = conn.execute("SELECT 1 FROM skill_mentions WHERE document_id=? AND skill_id=? AND entity_type IN "
                                     "('project','experience') AND active=1", (new_doc, m["skill_id"])).fetchone()
                if not shown:
                    old_chunk = conn.execute("SELECT id FROM cv_chunks WHERE document_id=? AND original_text=?",
                                             (old_doc, next(t for t, lv in olds if lv == old_lv))).fetchone()
                    if old_chunk:
                        found += _record(conn, "proficiency", None, old_chunk[0], r["id"],
                                         {"skill": raw, "before": next(t for t, lv in olds if lv == old_lv),
                                          "after": r["original_text"]})
    return found


def conflicts(conn) -> list[dict]:
    out = []
    for r in conn.execute("SELECT * FROM cand_conflicts WHERE decision='pending' ORDER BY id"):
        d = json.loads(r["detail"])
        ca = conn.execute("SELECT document_id FROM cv_chunks WHERE id=?", (r["a_chunk"],)).fetchone()
        cb = conn.execute("SELECT document_id FROM cv_chunks WHERE id=?", (r["b_chunk"],)).fetchone()
        where = (_label(conn, ca[0]) if ca else "?", _label(conn, cb[0]) if cb else "?")
        if r["kind"] == "metric":
            q = (f"{d['metric']}: {d['a']} in {where[0]} but {d['b']} in {where[1]}. One corrects the other, or two "
                 "separate experiments? Neither number is used in letters until you say.")
        else:
            q = (f"'{d['skill']}' is described more strongly in {where[1]} (\"{d['after'][:80]}\") than before "
                 f"(\"{d['before'][:80]}\"), with no new project showing it. Keep the stronger wording?")
        out.append({"conflict_id": r["id"], "kind": r["kind"], "question": q, "detail": d, "where": where})
    return out


def decide_conflict(conn, conflict_id: int, decision: str, keep: str | None = None) -> dict:
    """metric: 'separate' (both true) or 'correction' with keep='a'|'b'.
    proficiency: 'accept' or 'dismiss'."""
    r = conn.execute("SELECT * FROM cand_conflicts WHERE id=?", (conflict_id,)).fetchone()
    if r is None:
        return {"ok": False, "error": f"No conflict {conflict_id}."}
    with conn:
        if r["kind"] == "metric":
            if decision == "separate":
                _hold(conn, r["a_chunk"], False)
                _hold(conn, r["b_chunk"], False)
            elif decision == "correction" and keep in ("a", "b"):
                good, bad = (r["a_chunk"], r["b_chunk"]) if keep == "a" else (r["b_chunk"], r["a_chunk"])
                _hold(conn, good, False)
                c = conn.execute("SELECT * FROM cv_chunks WHERE id=?", (bad,)).fetchone()
                nums = [v for v, _ in numbers(c["original_text"])]
                for f in conn.execute("SELECT id, value FROM profile_facts WHERE document_id=? AND entity_type=? AND entity_key=? "
                                      "AND status='conflicting'", (c["document_id"], c["entity_type"], c["entity_key"])):
                    if any(n in (f["value"] or "") for n in nums):
                        conn.execute("UPDATE profile_facts SET status='rejected', active=0 WHERE id=?", (f["id"],))
            else:
                return {"ok": False, "error": "decision is 'separate', or 'correction' with keep 'a' or 'b'."}
        conn.execute("UPDATE cand_conflicts SET decision=?, decided_at=? WHERE id=?",
                     (decision if decision != "correction" else f"correction:{keep}", int(time.time()), conflict_id))
    return {"ok": True}

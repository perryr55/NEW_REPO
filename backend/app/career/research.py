"""The academic lane: find professors whose recent papers touch the user's
topics (OpenAlex, a free open index of research), and check honestly how
their work lines up with what the user has actually done.

OpenAlex needs a free API key since February 2026 (put it in
secrets/openalex.json); without one, requests may be refused or throttled and
the tools say so. OpenAlex has no email addresses: the user finds a
professor's address on the institute page. It is never guessed."""
import json
import time
from datetime import date
from urllib.parse import quote, urlencode

import numpy as np

from app.core import config
from app.career import http
from app.ingestion.text_utils import sentences
from app.skills import background
from app.skills.link import scan_all
from app.skills import taxonomy
from app.profile import store


def _cfg() -> dict:
    try:
        return json.loads(config.OPENALEX_FILE.read_text())
    except (OSError, ValueError):
        return {}


def _url(path: str, **params) -> str:
    c = _cfg()
    if c.get("api_key"):
        params["api_key"] = c["api_key"]
    if c.get("mailto"):
        params["mailto"] = c["mailto"]
    return f"{config.OPENALEX_API}{path}?{urlencode(params, safe=':,|')}"


def _short(oa_id: str | None) -> str:
    return (oa_id or "").rsplit("/", 1)[-1]


def abstract(inv: dict | None) -> str:
    """OpenAlex stores abstracts as {word: [positions]}; rebuild the text."""
    if not inv:
        return ""
    pos = [(p, w) for w, ps in inv.items() for p in ps]
    return " ".join(w for _, w in sorted(pos))


def _since(years: int) -> str:
    today = date.today()
    return date(today.year - years, today.month, 1).isoformat()


def institutions(names: list[str]) -> tuple[list[dict], list[str]]:
    found, missing = [], []
    for n in names[:5]:
        res = http.get_json(_url("/institutions", search=n, **{"per-page": 1})).get("results") or []
        if res:
            found.append({"id": _short(res[0]["id"]), "name": res[0].get("display_name")})
        else:
            missing.append(n)
    return found, missing


def search(conn, topic: str, institution_names: list[str] | None = None, years: int | None = None,
           limit: int = 8) -> dict:
    topic = (topic or "").strip()
    if len(topic) < 3:
        return {"ok": False, "error": "Give a research topic, e.g. 'graph neural networks for power systems'."}
    years = years or config.OPENALEX_YEARS
    try:
        insts, missing = institutions(institution_names or [])
        filt = [f"from_publication_date:{_since(years)}"]
        if insts:
            filt.append("authorships.institutions.id:" + "|".join(i["id"] for i in insts))
        data = http.get_json(_url("/works", search=topic, filter=",".join(filt), **{"per-page": 50},
                                  select="id,title,publication_year,doi,authorships,cited_by_count"))
    except http.FetchError as e:
        return {"ok": False, "error": str(e), "next": None if _cfg().get("api_key") else
                "OpenAlex now needs a free API key: create one at openalex.org and save "
                "{\"api_key\": \"...\", \"mailto\": \"you@...\"} as secrets/openalex.json."}
    inst_ids = {i["id"] for i in insts}
    authors: dict[str, dict] = {}
    for w in data.get("results", []):
        for a in w.get("authorships") or []:
            a_insts = [(_short(i.get("id")), i.get("display_name")) for i in a.get("institutions") or []]
            if inst_ids and not any(i in inst_ids for i, _ in a_insts):
                continue
            aid = _short((a.get("author") or {}).get("id"))
            if not aid:
                continue
            rec = authors.setdefault(aid, {"author_id": aid, "name": (a.get("author") or {}).get("display_name"),
                                           "institution": next((n for i, n in a_insts if not inst_ids or i in inst_ids), None),
                                           "works": [], "last_author_on": 0})
            rec["works"].append({"title": w.get("title"), "year": w.get("publication_year"), "doi": w.get("doi")})
            rec["last_author_on"] += a.get("author_position") == "last"      # senior author: usually the professor
    ranked = sorted(authors.values(), key=lambda r: (-(len(r["works"]) + r["last_author_on"]),
                                                     -max((x["year"] or 0) for x in r["works"])))[:limit]
    now = int(time.time())
    for r in ranked:
        conn.execute("INSERT OR REPLACE INTO scholars (id, name, institution, data, fetched_at) VALUES (?, ?, ?, ?, ?)",
                     (r["author_id"], r["name"], r["institution"], json.dumps({"topic": topic, "works": r["works"][:5]}), now))
    conn.commit()
    return {"ok": True, "topic": topic, "institutions": insts, "institutions_not_found": missing,
            "authors": [{**r, "works": r["works"][:4], "matching_works": len(r["works"])} for r in ranked],
            "note": "Ranked by how many recent matching papers they wrote (senior-author papers count double). "
                    "Students and postdocs appear too; check the person's page. OpenAlex has no emails: "
                    "find the address on the institute page, never guess it."}


# ---------------- alignment ----------------

def _their_work(author_id: str, years: int) -> tuple[dict, list[dict]]:
    author = http.get_json(_url(f"/authors/{quote(author_id)}"))
    works = http.get_json(_url("/works", filter=f"author.id:{author_id},from_publication_date:{_since(years)}",
                               sort="publication_date:desc", **{"per-page": 15},
                               select="id,title,publication_year,doi,abstract_inverted_index,primary_topic"))
    out = []
    for w in works.get("results", []):
        out.append({"title": w.get("title") or "", "year": w.get("publication_year"), "doi": w.get("doi"),
                    "abstract": abstract(w.get("abstract_inverted_index")),
                    "topic": ((w.get("primary_topic") or {}).get("display_name"))})
    insts = author.get("last_known_institutions") or ([author["last_known_institution"]]
                                                      if author.get("last_known_institution") else [])
    return {"author_id": author_id, "name": author.get("display_name"),
            "institution": insts[0].get("display_name") if insts else None,
            "works_count": author.get("works_count"), "cited_by_count": author.get("cited_by_count")}, out


def _sentence_with(text: str, term: str) -> str:
    for s in sentences(text):
        if term.lower() in s.lower():
            return s[:300]
    return text[:200]


def _your_evidence(conn) -> tuple[dict, list[dict]]:
    """skill id -> where the user showed it; and the user's projects as text."""
    bg = background.build(store.evidence_items(conn), conn)
    shown = {}
    for row in bg["areas"] + bg["skills"]:
        shown[row["id"]] = {"label": row["label"], "level": row["level"],
                            "where": [e["where"] for e in row["evidence"][:2]]}
    view = store.view(conn)
    projects = []
    for p in view.get("projects") or []:
        parts = [p.get("name") or ""]
        for k in ("tech", "outcome", "highlight"):
            v = p.get(k)
            if isinstance(v, list):
                parts += [str(x.get("value") if isinstance(x, dict) else x) for x in v]
            elif v:
                parts.append(str(v.get("value") if isinstance(v, dict) else v))
        projects.append({"name": p.get("name"), "text": ". ".join(x for x in parts if x)})
    return shown, projects


def alignment(conn, author_id: str, embedder=None, years: int | None = None) -> dict:
    author_id = _short(author_id)
    if not author_id.upper().startswith("A"):
        return {"ok": False, "error": "Give an OpenAlex author id such as A5023888391 (from academic_search)."}
    try:
        who, works = _their_work(author_id, years or config.OPENALEX_YEARS)
    except http.FetchError as e:
        return {"ok": False, "error": str(e)}
    if not works:
        return {"ok": True, "author": who, "overlaps": [], "verdict": "no_recent_work",
                "note": "No papers in the window; an enquiry would have nothing specific to say."}
    shown, projects = _your_evidence(conn)
    if not shown and not projects:
        return {"ok": False, "error": "No profile yet: add your CV first so there is something to compare."}
    overlaps: dict[str, dict] = {}
    per_paper = [[] for _ in works]
    for wi, w in enumerate(works):
        text = f"{w['title']}. {w['abstract']}"
        for m in scan_all(text, conn):
            sid = m["skill_id"]
            for cid in [sid, *taxonomy.ancestors(conn, sid)]:
                if cid in shown:
                    if shown[cid]["label"] not in per_paper[wi]:
                        per_paper[wi].append(shown[cid]["label"])
                    if cid not in overlaps:
                        overlaps[cid] = {"theme": shown[cid]["label"], "your_level": shown[cid]["level"],
                                         "your_evidence": shown[cid]["where"],
                                         "their_paper": {"title": w["title"], "year": w["year"], "doi": w["doi"],
                                                         "quote": _sentence_with(text, text[m["start"]:m["end"]])},
                                         "exact": cid == sid}
    close = []
    if embedder is not None and projects:
        try:
            a = embedder.embed([f"{w['title']}. {w['abstract'][:1500]}" for w in works])
            b = embedder.embed([p["text"][:1500] for p in projects])
            sims = np.asarray(a) @ np.asarray(b).T
            for i, j in sorted(np.ndindex(sims.shape), key=lambda ij: -sims[ij])[:3]:
                if sims[i, j] >= 0.55:
                    close.append({"their_paper": works[i]["title"], "your_project": projects[j]["name"],
                                  "similarity": round(float(sims[i, j]), 3)})
        except Exception:  # noqa: BLE001 - meaning comparison is optional
            close = []
    exact = [o for o in overlaps.values() if o["exact"]]
    this_year = max((w["year"] or 0) for w in works)
    matched = [i for i, p in enumerate(per_paper) if p]
    parts = {"shared_themes": round(100 * len(matched) / len(works)),
             "recent_matches": round(100 * sum(1 for i in matched if (works[i]["year"] or 0) >= this_year - 1) / max(1, len(matched))) if matched else 0,
             "your_evidence": round(100 * sum({"strong": 1, "working": .7, "exposure": .4}.get(o["your_level"], .3)
                                              for o in exact) / len(exact)) if exact else 0}
    if close:
        parts["closeness_in_meaning"] = round(100 * max(c["similarity"] for c in close))
    score = round(sum(parts.values()) / len(parts))
    by_year: dict = {}
    for w in works:
        by_year.setdefault(w["year"], {}).setdefault(w["topic"] or "Other", 0)
        by_year[w["year"]][w["topic"] or "Other"] += 1
    verdict = "strong" if len(exact) >= 3 or (exact and close) else "some" if overlaps or close else "weak"
    return {"ok": True, "author": who, "score": score, "parts": parts, "topics_by_year": {str(k): v for k, v in sorted(by_year.items()) if k},
            "recent_papers": [{**{k: w[k] for k in ("title", "year", "doi", "topic")}, "matches": per_paper[i]} for i, w in enumerate(works[:8])],
            "overlaps": sorted(overlaps.values(), key=lambda o: not o["exact"])[:8], "close_in_meaning": close,
            "verdict": verdict,
            "note": {"strong": "Several specific links: an enquiry can name one paper and one of your projects.",
                     "some": "A few links: mention one, honestly, and ask a question about their paper.",
                     "weak": "Little overlap with what you have shown. Say so if you write, or pick someone closer."}[verdict]}

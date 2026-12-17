"""Web discovery plans. Hermes does the searching with its own web tools
(DuckDuckGo is free); this decides what to search for from the user's stated
preferences and watchlist, skips queries run in the last few days, and keeps
a log so the dashboard can show what was looked at and what came of it."""
import time

from app.core import config
from app.profile import store
from app.retrieval.temporal import fmt


def _prefs(conn) -> dict:
    try:
        return store.view(conn).get("preferences") or {}
    except Exception:  # noqa: BLE001 - no profile yet
        return {}


def _as_list(v) -> list[str]:
    if isinstance(v, list):
        return [str(x) for x in v if x]
    return [s.strip() for s in str(v or "").split(",") if s.strip()]


def plan(conn, now: float | None = None, max_queries: int = 6) -> dict:
    now = now or time.time()
    prefs = _prefs(conn)
    roles = _as_list(prefs.get("target_roles")) or ["internship"]
    places = _as_list(prefs.get("locations"))[:2]
    year = time.strftime("%Y", time.localtime(now + 180 * 86400))     # the season being recruited for
    cands = []
    for role in roles[:3]:
        word = "" if "intern" in role.lower() else " internship"
        cands.append(f"{role}{word} {year} India" if not places else f"{role}{word} {year} {places[0]}")
    for r in conn.execute("SELECT name FROM watchlist WHERE active=1 AND ats IS NULL ORDER BY last_checked IS NOT NULL, name"):
        cands.append(f"{r['name']} careers internship {year}")
    recent = {r[0].lower() for r in conn.execute("SELECT query FROM discovery_log WHERE ts>=?",
                                                 (int(now - config.DISCOVERY_REPEAT_DAYS * 86400),))}
    queries = [q for q in dict.fromkeys(cands) if q.lower() not in recent][:max_queries]
    return {"ok": True, "queries": queries, "skipped_recent": [q for q in cands if q.lower() in recent],
            "based_on": {"target_roles": roles, "locations": places},
            "how": ["For each query: web_search, open only the organisation's own careers or job page (not aggregators "
                    "that copy postings), read it, then register_opportunity with url and fields, each field with "
                    "the exact sentence it came from.",
                    "Registered openings are ranked by match_opportunities like email ones.",
                    "Finish with discovery(action='record', query=..., results=..., registered=...) for each query."],
            "rules": "Never register from a search snippet alone. Never invent a deadline or stipend; leave it out."}


def record_run(conn, query: str, results: int = 0, registered: int = 0, note: str = "", now: float | None = None) -> dict:
    if not (query or "").strip():
        return {"ok": False, "error": "Give the query you ran."}
    conn.execute("INSERT INTO discovery_log (ts, query, results, registered, note) VALUES (?, ?, ?, ?, ?)",
                 (int(now or time.time()), query.strip()[:200], int(results), int(registered), (note or "")[:300]))
    conn.commit()
    return {"ok": True}


def history(conn, limit: int = 30) -> list[dict]:
    return [{"when": fmt(r["ts"]), "query": r["query"], "results": r["results"], "registered": r["registered"],
             "note": r["note"]} for r in conn.execute("SELECT * FROM discovery_log ORDER BY ts DESC LIMIT ?", (limit,))]



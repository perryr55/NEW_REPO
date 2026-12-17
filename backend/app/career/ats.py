"""Company job boards the user chose to watch. Greenhouse, Lever and Ashby
publish each company's openings as public JSON, so a plain script can check
them every morning without an AI model, and only new, relevant titles are
registered and reported."""
import html
import json
import re
import time
from urllib.parse import urlsplit

from app.core import config
from app.career import http
from app.career.register import item_from_text, upsert
from app.opportunities import extract as X

FEEDS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true",
    "lever": "https://api.lever.co/v0/postings/{board}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{board}?includeCompensation=true",
}
_BOARD_URL = [
    ("greenhouse", re.compile(r"(?:job-)?boards(?:-api)?\.greenhouse\.io/(?:v1/boards/)?([A-Za-z0-9_-]+)")),
    ("lever", re.compile(r"jobs\.lever\.co/([A-Za-z0-9_.-]+)")),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([A-Za-z0-9_.%-]+)")),
]
_TAGS = re.compile(r"<[^>]+>")


def detect(url: str) -> tuple[str, str] | None:
    """(ats, board) from a careers link such as https://jobs.lever.co/acme."""
    for ats, rx in _BOARD_URL:
        m = rx.search(url or "")
        if m:
            return ats, m.group(1)
    return None


def _plain(markup: str) -> str:
    text = html.unescape(markup or "")
    text = re.sub(r"</(p|li|h\d|div)>|<br\s*/?>", "\n", text, flags=re.I)
    return re.sub(r"[ \t]+", " ", _TAGS.sub(" ", text)).strip()


def parse(ats: str, data) -> list[dict]:
    jobs = []
    if ats == "greenhouse":
        for j in (data or {}).get("jobs", []):
            jobs.append({"id": str(j.get("id")), "title": j.get("title"), "url": j.get("absolute_url"),
                         "location": (j.get("location") or {}).get("name"), "text": _plain(j.get("content", ""))})
    elif ats == "lever":
        for j in data or []:
            lists = "\n".join(f"{x.get('text', '')}\n{_plain(x.get('content', ''))}" for x in j.get("lists") or [])
            jobs.append({"id": str(j.get("id")), "title": j.get("text"), "url": j.get("hostedUrl"),
                         "location": (j.get("categories") or {}).get("location"),
                         "text": "\n".join(filter(None, [j.get("descriptionPlain"), lists, j.get("additionalPlain")]))})
    elif ats == "ashby":
        for j in (data or {}).get("jobs", []):
            jobs.append({"id": str(j.get("id")), "title": j.get("title"), "url": j.get("jobUrl"),
                         "location": j.get("location"), "text": j.get("descriptionPlain") or _plain(j.get("descriptionHtml", ""))})
    return [j for j in jobs if j["id"] and j["title"]]


def relevant(title: str, keywords: list[str]) -> bool:
    words = [w.lower() for w in config.ATS_TITLE_WORDS + list(keywords or [])]
    low = (title or "").lower()
    return any(re.search(rf"\b{re.escape(w)}", low) for w in words)


# ---------------- the watchlist ----------------

def add(conn, name: str, url: str = "", kind: str = "company", keywords: list[str] | None = None) -> dict:
    name = (name or "").strip()
    if not name:
        return {"ok": False, "error": "Name the company or lab."}
    if kind not in ("company", "lab"):
        return {"ok": False, "error": "kind is company or lab."}
    found = detect(url) if url else None
    if url and not re.match(r"https?://", url):
        return {"ok": False, "error": "The careers link must start with http(s)://."}
    host = urlsplit(url).hostname if url else None
    conn.execute("INSERT INTO watchlist (name, kind, ats, board, url, keywords, added_at) VALUES (?, ?, ?, ?, ?, ?, ?) "
                 "ON CONFLICT(name) DO UPDATE SET kind=excluded.kind, ats=excluded.ats, board=excluded.board, "
                 "url=excluded.url, keywords=excluded.keywords, active=1",
                 (name, kind, found[0] if found else None, found[1] if found else None, url or None,
                  json.dumps(keywords or []), int(time.time())))
    conn.commit()
    how = (f"Checked every morning from its {found[0].title()} job board, no AI needed." if found else
           f"No public job board recognised{f' at {host}' if host else ''}: Hermes will look for it during web searches.")
    return {"ok": True, "name": name, "ats": found[0] if found else None, "board": found[1] if found else None, "how": how}


def remove(conn, name: str) -> dict:
    n = conn.execute("UPDATE watchlist SET active=0 WHERE lower(name)=lower(?)", (name,)).rowcount
    conn.commit()
    return {"ok": bool(n), **({} if n else {"error": f"{name} is not on the watchlist."})}


def listing(conn) -> list[dict]:
    out = []
    for r in conn.execute("SELECT * FROM watchlist WHERE active=1 ORDER BY name"):
        kept = conn.execute("SELECT COUNT(*) FROM ats_seen WHERE watch_id=? AND kept=1", (r["id"],)).fetchone()[0]
        out.append({"name": r["name"], "kind": r["kind"], "ats": r["ats"], "board": r["board"], "url": r["url"],
                    "keywords": json.loads(r["keywords"]), "last_checked": r["last_checked"],
                    "last_error": r["last_error"], "openings_found": kept})
    return out


def check(conn, now: float | None = None) -> dict:
    """Fetch every watched job board once; register new relevant openings."""
    now = now or time.time()
    new, errors, checked = [], [], 0
    for w in conn.execute("SELECT * FROM watchlist WHERE active=1 AND ats IS NOT NULL").fetchall():
        checked += 1
        try:
            jobs = parse(w["ats"], http.get_json(FEEDS[w["ats"]].format(board=w["board"])))
        except http.FetchError as e:
            conn.execute("UPDATE watchlist SET last_checked=?, last_error=? WHERE id=?", (int(now), str(e)[:200], w["id"]))
            errors.append({"name": w["name"], "error": str(e)})
            continue
        first_time = w["last_checked"] is None
        for j in jobs:
            key = f"{w['ats']}:{w['board']}:{j['id']}"
            if conn.execute("SELECT 1 FROM ats_seen WHERE watch_id=? AND job_key=?", (w["id"], key)).fetchone():
                continue
            keep = relevant(j["title"], json.loads(w["keywords"]))
            opp_id = None
            if keep:
                item = item_from_text(conn, j["title"], w["name"], j["text"] or j["title"], j["url"], now)
                item["source"] = w["ats"]
                if j.get("location"):
                    item["location"] = X.location(j["location"]) or item["location"]
                opp_id = upsert(conn, item, "ats", j["url"] or FEEDS[w["ats"]].format(board=w["board"]),
                                {}, {"ats": w["ats"], "board": w["board"], "job_id": j["id"]}, now)["opportunity_id"]
                new.append({"org": w["name"], "title": j["title"], "url": j["url"], "opportunity_id": opp_id,
                            "first_check": first_time})
            conn.execute("INSERT INTO ats_seen (watch_id, job_key, first_seen, title, kept, opportunity_id) "
                         "VALUES (?, ?, ?, ?, ?, ?)", (w["id"], key, int(now), j["title"], int(keep), opp_id))
        conn.execute("UPDATE watchlist SET last_checked=?, last_error=NULL WHERE id=?", (int(now), w["id"]))
    conn.commit()
    return {"checked": checked, "new": new, "errors": errors}


def summary(result: dict) -> str:
    """WhatsApp text for the morning script; empty when there is nothing new."""
    if not result["new"] and not result["errors"]:
        return ""
    lines = []
    if result["new"]:
        lines.append(f"New openings on your watchlist ({len(result['new'])}):")
        lines += [f"- {n['org']}: {n['title']}" + (f" {n['url']}" if n.get("url") else "") for n in result["new"][:10]]
        if len(result["new"]) > 10:
            lines.append(f"...and {len(result['new']) - 10} more on the dashboard.")
    for e in result["errors"]:
        lines.append(f"Could not check {e['name']}: {e['error']}")
    return "\n".join(lines)

"""LinkedIn posts: draft -> check -> the user approves (now or for a time) -> published.

Nothing is posted without the user's approval, given outside the conversation
(an MCP approval prompt, or later the dashboard), so no email, newsletter or web
text the agent read can post anything. The approved text is stored and exactly
that text is posted, now or at the approved time. Scheduled posts are published
by a no-LLM Hermes cron script (scripts/publish_due_posts.py), so nothing can be
changed between approval and posting. A post that is more than MISSED_HOURS late
(the laptop was asleep) is not posted late; it is marked missed for the user to
reschedule, because a late post can be wrong ("today's results...").

Checks before approval:
  errors    empty, too long for LinkedIn (3000 characters after formatting)
  warnings  more than 5 hashtags; @mentions (posted as plain text); numbers that
            are not in the user's profile, GitHub evidence or the sources given
            (the agent may have made them up); an email address or phone number
            in the text; more than 2 links
"""
import json
import re
import time
from datetime import datetime

from app.core import config
from app.letters.pack import numbers
from app.retrieval.temporal import _tz, fmt
from app.social import linkedin as LI
from app.social.ltf import hashtags, to_little_text

MISSED_HOURS = 6
MAX_SCHEDULE_DAYS = 30
_MENTION = re.compile(r"(?<![\w.])@[A-Za-z][\w.-]+")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_PHONE = re.compile(r"(?<!\d)(?:\+?\d[\s-]?){10,13}(?!\d)")
_URL = re.compile(r"https?://\S+")
_YEAR = re.compile(r"^(19[5-9]\d|20[0-4]\d)$")


class PostError(ValueError):
    pass


def _grounding(conn, sources: list[str] | None) -> str:
    parts = list(sources or [])
    try:
        from app.profile import store
        parts.append(json.dumps(store.view(conn), default=str))
    except Exception:  # noqa: BLE001 - no profile yet
        pass
    parts += [r["data"] for r in conn.execute("SELECT data FROM github_evidence")]
    return "\n".join(parts)


def check(conn, text: str, sources: list[str] | None = None) -> dict:
    errors, warnings = [], []
    body = (text or "").strip()
    if not body:
        errors.append({"code": "empty", "problem": "The post is empty."})
    formatted = to_little_text(body)
    if len(formatted) > config.MAX_POST_CHARS:
        errors.append({"code": "too_long", "problem": f"{len(formatted)} characters after LinkedIn formatting; "
                       f"the limit is {config.MAX_POST_CHARS}. Shorten it."})
    tags = hashtags(body)
    if len(tags) > 5:
        warnings.append({"code": "many_hashtags", "problem": f"{len(tags)} hashtags; 3-5 read better."})
    no_email = _EMAIL.sub(" ", body)
    if _MENTION.search(no_email):
        warnings.append({"code": "mention_as_text", "problem": "@mentions are posted as plain text, not tags. "
                         "Tag people in the LinkedIn app after posting if needed."})
    if _EMAIL.search(body) or _PHONE.search(_URL.sub(" ", body)):
        warnings.append({"code": "contact_details", "problem": "The post contains an email address or phone number."})
    if len(_URL.findall(body)) > 2:
        warnings.append({"code": "many_links", "problem": "More than 2 links."})
    have = {v for v, _ in numbers(_grounding(conn, sources))}
    unsupported = sorted({v for v, u in numbers(_URL.sub(" ", body))
                          if v not in have and not _YEAR.match(v) and not (v.isdigit() and int(v) <= 10 and not u)})
    if unsupported:
        warnings.append({"code": "unsupported_number", "numbers": unsupported,
                         "problem": "These numbers are not in your profile, GitHub evidence or the sources given: "
                         f"{', '.join(unsupported)}. Confirm each is true before posting."})
    return {"ok": not errors, "errors": errors, "warnings": warnings, "chars": len(body),
            "formatted_chars": len(formatted), "hashtags": tags}


def _row(r) -> dict:
    d = dict(r)
    d["checks"] = json.loads(d["checks"] or "{}")
    for k in ("created_at", "scheduled_at", "approved_at", "published_at"):
        d[k + "_local"] = fmt(d[k]) if d.get(k) else None
    if d.get("remote_id"):
        d["url"] = LI.post_url(d["remote_id"])
    return d


def create(conn, text: str, sources: list[str] | None = None, now: float | None = None) -> dict:
    c = check(conn, text, sources)
    if not c["ok"]:
        raise PostError("; ".join(e["problem"] for e in c["errors"]))
    with conn:
        cur = conn.execute("INSERT INTO social_posts (text, checks, created_at) VALUES (?, ?, ?)",
                           (text.strip(), json.dumps(c), int(now or time.time())))
    return get(conn, cur.lastrowid)


def get(conn, post_id: int) -> dict | None:
    r = conn.execute("SELECT * FROM social_posts WHERE id=?", (post_id,)).fetchone()
    return _row(r) if r else None


def listing(conn, status: str = "", limit: int = 20) -> list[dict]:
    sql, args = "SELECT * FROM social_posts", []
    if status:
        sql, args = sql + " WHERE status=?", [status]
    rows = conn.execute(sql + " ORDER BY COALESCE(published_at, scheduled_at, created_at) DESC, id DESC LIMIT ?", args + [limit])
    return [_row(r) for r in rows]


def parse_when(when: str, now: float | None = None) -> int | None:
    """"" = now. Otherwise "YYYY-MM-DD HH:MM" in the user's time zone (IST)."""
    now = now or time.time()
    if not (when or "").strip():
        return None
    try:
        dt = datetime.strptime(when.strip(), "%Y-%m-%d %H:%M").replace(tzinfo=_tz())
    except ValueError:
        raise PostError('Give the time as "YYYY-MM-DD HH:MM" (your time zone), e.g. "2026-12-18 09:30".')
    ts = int(dt.timestamp())
    if ts < now + 60:
        raise PostError(f"{fmt(ts)} is in the past.")
    if ts > now + MAX_SCHEDULE_DAYS * 86400:
        raise PostError(f"Schedule at most {MAX_SCHEDULE_DAYS} days ahead.")
    return ts


def approval_text(p: dict, at: int | None) -> str:
    when = f"at {fmt(at)}" if at else "now"
    lines = [f"Publish this LinkedIn post {when}? (post #{p['id']}, public, as you)", ""]
    for w in p["checks"].get("warnings", []):
        lines.append(f"WARNING: {w['problem']}")
    lines += ["", "-----", p["text"], "-----", f"{p['checks'].get('chars', len(p['text']))} characters"]
    return "\n".join(lines)


def posted_today(conn, now: float | None = None) -> int:
    now = now or time.time()
    start = int(datetime.fromtimestamp(now, _tz()).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    return conn.execute("SELECT COUNT(*) FROM social_posts WHERE status='published' AND published_at>=?",
                        (start,)).fetchone()[0]


def approve(conn, post_id: int, at: int | None, via: str, now: float | None = None) -> dict:
    """Mark a draft approved for `at` (None = now). Publishing is separate."""
    now = int(now or time.time())
    p = get(conn, post_id)
    if p is None:
        raise PostError(f"No post #{post_id}.")
    if p["status"] not in ("draft", "scheduled"):
        raise PostError(f"Post #{post_id} is {p['status']}.")
    with conn:
        conn.execute("UPDATE social_posts SET status='scheduled', scheduled_at=?, approved_at=?, approved_via=? "
                     "WHERE id=?", (at or now, now, via, post_id))
    return get(conn, post_id)


def decide(conn, post_id: int, status: str, error: str = "") -> None:
    with conn:
        conn.execute("UPDATE social_posts SET status=?, error=? WHERE id=?", (status, error or None, post_id))


def publish(conn, post_id: int, now: float | None = None, poster=None) -> dict:
    """Publish one approved post (status 'scheduled'). Posts exactly the stored text."""
    now = now or time.time()
    p = get(conn, post_id)
    if p is None or p["status"] != "scheduled" or not p["approved_at"]:
        raise PostError(f"Post #{post_id} is not approved.")
    if posted_today(conn, now) >= config.MAX_POSTS_PER_DAY:
        raise PostError(f"Daily limit of {config.MAX_POSTS_PER_DAY} posts reached; it stays scheduled.")
    try:
        urn = (poster or LI.create_post)(to_little_text(p["text"]))
    except LI.LinkedInError as e:
        with conn:
            conn.execute("UPDATE social_posts SET status='failed', error=? WHERE id=?", (str(e), post_id))
        return get(conn, post_id)
    with conn:
        conn.execute("UPDATE social_posts SET status='published', published_at=?, remote_id=?, error=NULL WHERE id=?",
                     (int(now), urn, post_id))
    return get(conn, post_id)


def publish_due(conn, now: float | None = None, poster=None) -> list[dict]:
    """Called by the cron script. Publishes approved posts whose time has come;
    marks ones more than MISSED_HOURS late as failed ("missed") instead."""
    now = now or time.time()
    done = []
    for r in conn.execute("SELECT id, scheduled_at FROM social_posts WHERE status='scheduled' AND scheduled_at<=? "
                          "ORDER BY scheduled_at", (int(now),)).fetchall():
        if now - r["scheduled_at"] > MISSED_HOURS * 3600:
            decide(conn, r["id"], "failed", f"missed: was due {fmt(r['scheduled_at'])}; reschedule it")
            done.append(get(conn, r["id"]))
            continue
        try:
            done.append(publish(conn, r["id"], now, poster))
        except PostError as e:
            done.append({**get(conn, r["id"]), "note": str(e)})
    return done


def cancel(conn, post_id: int) -> dict:
    p = get(conn, post_id)
    if p is None:
        raise PostError(f"No post #{post_id}.")
    if p["status"] not in ("draft", "scheduled", "failed"):
        raise PostError(f"Post #{post_id} is {p['status']} and cannot be cancelled.")
    decide(conn, post_id, "cancelled")
    return get(conn, post_id)
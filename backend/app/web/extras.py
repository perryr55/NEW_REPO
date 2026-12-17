"""Small pieces the dashboard needs that the MCP tools don't already give:
threads waiting on someone else, the approval hash, Hermes routines and
health, recent activity, and the optional "Ask Hermes" bridge.

Hermes itself is only read or driven through its own documented interfaces:
~/.hermes/cron/jobs.json (read only), the `hermes cron pause|resume|run`
commands, and its API server (if you enabled it). Secrets are never returned.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from app.core import config
from app.retrieval.temporal import fmt

HERMES_HOME = Path(os.getenv("HERMES_HOME", "~/.hermes")).expanduser()
HERMES_API_FILE = config.SECRETS_DIR / "hermes_api.json"     # {"url": "http://127.0.0.1:8642", "key": "..."}
WAIT_MIN_DAYS, WAIT_MAX_DAYS = 3, 30
_JOB_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


# ---------------- approvals ----------------

def approval_hash(*parts) -> str:
    """What the person saw when they pressed Approve. The server refuses the
    approval if the stored item no longer hashes to this (it was edited)."""
    return hashlib.sha256("\n\u241e\n".join(str(p or "") for p in parts).encode()).hexdigest()[:16]


def email_hash(d: dict) -> str:
    return approval_hash(d["to_addrs"], d["cc_addrs"], d["subject"], d["body"])


def post_hash(p: dict) -> str:
    return approval_hash(p["id"], p["text"])


# ---------------- waiting on them ----------------

def waiting_on_them(conn, now: float | None = None, limit: int = 20) -> list[dict]:
    """Threads whose latest message is one you sent, 3 to 30 days ago, that
    asked something (a question mark or a request word) and got no answer."""
    now = now or time.time()
    rows = conn.execute(
        "SELECT m.* FROM messages m JOIN (SELECT thread_id, MAX(internal_ts) AS ts FROM messages GROUP BY thread_id) t "
        "ON t.thread_id = m.thread_id AND t.ts = m.internal_ts WHERE m.is_sent = 1 AND m.internal_ts BETWEEN ? AND ? "
        "ORDER BY m.internal_ts", (int(now - WAIT_MAX_DAYS * 86400), int(now - WAIT_MIN_DAYS * 86400))).fetchall()
    out = []
    asks = re.compile(r"\?|\b(please|could you|would you|let me know|kindly|request)\b", re.I)
    for r in rows:
        body = r["body_clean"] or ""
        if not asks.search(body[:2000]):
            continue
        out.append({"thread_id": r["thread_id"], "message_id": r["id"], "subject": r["subject"],
                    "to": r["to_addrs"], "sent": fmt(r["internal_ts"]), "days_waiting": int((now - r["internal_ts"]) // 86400)})
    return out[:limit]


# ---------------- Hermes ----------------

def _hermes_bin() -> str | None:
    return shutil.which("hermes") or next((str(p) for p in [Path("~/.local/bin/hermes").expanduser()] if p.exists()), None)


def routines() -> dict:
    """Scheduled jobs from Hermes' own job file. Read only; the format is
    Hermes' and may change, so every field is optional."""
    path = HERMES_HOME / "cron" / "jobs.json"
    try:
        raw = json.loads(path.read_text())
    except (OSError, ValueError):
        return {"ok": False, "jobs": [], "note": f"No readable {path}. Create jobs with `hermes cron create` or from chat."}
    jobs = raw.get("jobs", raw) if isinstance(raw, dict) else raw
    if isinstance(jobs, dict):
        jobs = [{"id": k, **(v if isinstance(v, dict) else {})} for k, v in jobs.items()]
    out = []
    for j in jobs if isinstance(jobs, list) else []:
        if not isinstance(j, dict):
            continue
        sched = j.get("schedule")
        if isinstance(sched, dict):
            sched = sched.get("display") or sched.get("expr") or sched.get("value") or json.dumps(sched)
        state = "paused" if (j.get("paused") or j.get("enabled") is False or j.get("state") == "paused") else "active"
        out.append({"id": str(j.get("id") or j.get("job_id") or ""), "name": j.get("name") or j.get("prompt", "")[:40] or "Job",
                    "schedule": sched, "state": state, "kind": "script" if (j.get("no_agent") or j.get("script")) else "agent",
                    "deliver": j.get("deliver"), "skills": j.get("skills") or ([j["skill"]] if j.get("skill") else []),
                    "next_run": j.get("next_run_at") or j.get("next_run"), "last_run": j.get("last_run_at") or j.get("last_run"),
                    "last_status": j.get("last_status") or j.get("last_result")})
    return {"ok": True, "jobs": out}


def routine_action(job_id: str, action: str) -> dict:
    if action not in ("pause", "resume", "run") or not _JOB_ID.match(job_id or ""):
        return {"ok": False, "error": "Unknown job or action."}
    exe = _hermes_bin()
    if not exe:
        return {"ok": False, "error": "The hermes command was not found on PATH."}
    try:
        p = subprocess.run([exe, "cron", action, job_id], capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "Hermes did not answer within 30 seconds."}
    return {"ok": p.returncode == 0, "output": (p.stdout or p.stderr).strip()[-600:]}


def _api() -> dict | None:
    try:
        cfg = json.loads(HERMES_API_FILE.read_text())
        return cfg if cfg.get("url") else None
    except (OSError, ValueError):
        return None


def gateway_health(timeout: float = 1.5) -> dict:
    cfg = _api() or {"url": "http://127.0.0.1:8642"}
    try:
        with urllib.request.urlopen(cfg["url"].rstrip("/") + "/health", timeout=timeout) as r:
            return {"api_server": r.status == 200}
    except Exception:  # noqa: BLE001
        return {"api_server": False}


def whatsapp_paired() -> bool:
    """Hermes keeps the Baileys login in whatsapp/session (older builds: platforms/whatsapp/session)."""
    return any((HERMES_HOME / d / "creds.json").exists()
               for d in ("whatsapp/session", "platforms/whatsapp/session"))


def connections() -> dict:
    from app.services.status import gmail_status, ollama_status
    from app.social import linkedin as LI
    g = gmail_status()
    o = ollama_status()
    li = LI.status()
    wa = whatsapp_paired()
    gw = gateway_health()
    notion = False
    try:
        notion = "NOTION_API_KEY=" in (HERMES_HOME / ".env").read_text()   # presence only, value never read out
    except OSError:
        pass
    return {"items": [
        {"name": "Gmail", "state": "on" if g["can_read"] else "off", "detail": "Read and send with approval" if g["can_send"] else ("Read only" if g["can_read"] else "Run gmail_quickstart.py")},
        {"name": "Google Calendar", "state": "on" if g["can_calendar"] else "off", "detail": "Books on approval" if g["can_calendar"] else "No calendar permission"},
        {"name": "WhatsApp", "state": "on" if wa else "off", "detail": "Paired. Replies only while the gateway runs" if wa else "Not paired: run hermes whatsapp"},
        {"name": "LinkedIn", "state": "on" if li.get("connected") else ("warn" if li.get("app_configured") else "off"),
         "detail": f"Sign-in valid {li['days_left']} days" if li.get("connected") else li.get("next", "Not set up")},
        {"name": "Notion", "state": "on" if notion else "off", "detail": "Key present" if notion else "No NOTION_API_KEY"},
        {"name": "Embeddings", "state": "on" if o["embed_model"] else ("warn" if o["running"] else "off"), "detail": f"{config.EMBED_MODEL} on Ollama" if o["embed_model"] else ("Model missing" if o["running"] else "Ollama not running")},
        {"name": "Hermes API", "state": "on" if gw["api_server"] else "off", "detail": "Ask Hermes works here" if gw["api_server"] else "Optional: enable API_SERVER"},
    ]}


def ask(question: str, timeout: float = 300) -> dict:
    """Send one question to Hermes through its OpenAI-compatible API server.
    Configure secrets/hermes_api.json; the key never reaches the browser."""
    cfg = _api()
    if not cfg:
        return {"ok": False, "error": "Ask Hermes needs Hermes' API server. Set API_SERVER_ENABLED=true and API_SERVER_KEY in "
                                      "~/.hermes/.env, restart the gateway, then save {\"url\": \"http://127.0.0.1:8642\", "
                                      "\"key\": \"<same key>\"} in secrets/hermes_api.json."}
    body = json.dumps({"model": cfg.get("model", "hermes-agent"), "messages": [{"role": "user", "content": question[:4000]}]}).encode()
    req = urllib.request.Request(cfg["url"].rstrip("/") + "/v1/chat/completions", data=body, method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {cfg.get('key', '')}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        return {"ok": False, "error": f"Hermes answered {e.code}."}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"Could not reach Hermes: {e}"}
    choice = (data.get("choices") or [{}])[0]
    return {"ok": True, "answer": (choice.get("message") or {}).get("content", "")}


# ---------------- activity ----------------

_FRIENDLY = {
    "sync_mailbox": "Synced mail", "search_emails": "Searched mail", "priority_inbox": "Sorted the inbox",
    "upcoming_deadlines": "Checked deadlines", "find_opportunities": "Listed opportunities", "match_opportunities": "Ranked opportunities",
    "explain_match": "Explained a match", "draft_email": "Drafted an email", "send_email": "Email approval",
    "letter_pack": "Gathered letter evidence", "check_letter": "Checked a letter", "save_letter": "Saved a letter",
    "daily_reads": "Prepared today's reads", "daily_briefing": "Built the briefing", "draft_linkedin_post": "Drafted a LinkedIn post",
    "publish_linkedin_post": "LinkedIn approval", "web_send_email": "Email approval (dashboard)", "web_linkedin": "LinkedIn approval (dashboard)",
    "load_cv": "Read your CV", "submit_cv_extraction": "Saved CV facts", "update_profile": "Updated your profile",
    "fetch_item": "Fetched an article", "check_notes": "Checked notes", "reading_sources": "Updated newsletters",
    "register_opportunity": "Registered an opening (quote checked)", "discovery": "Discovery", "academic_search": "Searched papers",
    "research_alignment": "Checked research alignment", "watchlist": "Watchlist", "watchlist_check": "Checked watched job boards",
    "web_spam_check": "Checked Spam for real mail (dashboard, headers only)",
    "web_cv_file": "Filed a CV in the vault",
    "web_cv_variant": "Changed a CV's name, category or use",
    "web_cv_set_active": "Switched the version of a CV in use",
    "web_cv_decide": "Answered a question about your CVs",
    "cvs": "Looked after your CVs",
    "review_cvs": "Asked you about your CVs",
    "candidate_evidence": "Searched your experience across CVs",
    "recommend_cv": "Chose which CV to send",
    "spam_check_script": "Checked Spam for real mail (headers only)",
    "applications": "Tracker", "contacts": "Contacts", "outreach_pack": "Prepared outreach facts", "answer_bank": "Answer bank",
    "obligations": "Read obligations", "reply_readiness": "Checked what a reply needs", "followups": "Timed follow-ups",
    "mail_changes": "Looked for changed plans", "documents": "Looked up document versions",
    "web_ask": "You asked Hermes (dashboard)", "web_routine": "Routine control (dashboard)",
}
_SCRIPT = {"watchlist_check", "publish_due_posts", "spam_check_script"}
_KEEP = ("outcome", "count", "returned", "mode", "confidence", "added", "embedded", "ok", "status", "shown", "errors",
         "action", "verdict", "new", "checked", "kind", "scanned", "flagged")


def activity(limit: int = 60) -> list[dict]:
    """The last tool calls from the audit log, newest first. Only counts and
    outcomes are shown; queries and email text are left out."""
    try:
        lines = config.AUDIT_LOG.read_text(encoding="utf-8").splitlines()[-limit * 3:]
    except OSError:
        return []
    out = []
    for line in reversed(lines):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        tool = e.get("tool", "?")
        if e.get("via") == "dashboard" and not tool.startswith("web_") and e.get("action") not in ("set", "add", "remove", "check", "done", "ignored"):
            continue                    # page loads on the dashboard are not activity
        out.append({"ts": e.get("ts"), "time": fmt(e["ts"]) if e.get("ts") else "", "tool": tool,
                    "by": "script" if tool in _SCRIPT else "you" if tool.startswith("web_") else "agent",
                    "what": _FRIENDLY.get(tool, tool.replace("_", " ").capitalize()),
                    "details": {k: e[k] for k in _KEEP if k in e and not isinstance(e[k], (list, dict))}})
        if len(out) >= limit:
            break
    return out



def hermes_memory(limit: int = 12) -> list[dict]:
    """What Hermes keeps in its own memory files (read-only here; forgetting
    goes through Hermes so its memory stays consistent)."""
    out = []
    for name, kind in (("USER.md", "about you"), ("MEMORY.md", "notes")):
        path = HERMES_HOME / "memories" / name
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for part in re.split(r"\n\s*§\s*\n|\n(?=- )", text):
            line = part.strip().lstrip("-• ").strip()
            if 3 < len(line) <= 400 and not line.startswith("#"):
                out.append({"text": line, "kind": kind})
    return out[:limit]

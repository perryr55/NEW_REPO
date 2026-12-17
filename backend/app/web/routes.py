"""The dashboard's JSON API. Every route reuses the same functions the MCP
tools use (mostly the tool functions themselves), so the dashboard and Hermes
always agree, and every call lands in the same audit log.

Approvals made here are the person at the keyboard pressing a button. Each
approval carries the hash of what the screen showed; if the stored draft or
post changed since, it is refused and shown again.
"""
import json

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

import mcp_server as T
from app.services import audit
from app.storage.db import connect
from app.web import extras as X


def ok(data, status: int = 200):
    return JSONResponse(data, status_code=status)


async def body(req: Request) -> dict:
    try:
        data = await req.json()
        return data if isinstance(data, dict) else {}
    except (ValueError, json.JSONDecodeError):
        return {}


def _int(v, default, lo, hi):
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        return default


# ---------------- overview ----------------

def status(req):
    from app.services.status import system_status
    return ok({**system_status(), **X.connections()})


def setup(conn) -> dict:
    from app.profile import store
    from app.services.status import gmail_status, index_status
    g, idx = gmail_status(), index_status()
    try:
        prof = store.view(conn)
    except Exception:  # noqa: BLE001
        prof = {"has_profile": False, "preferences": {}}
    topics = conn.execute("SELECT value FROM reading_settings WHERE key='topics'").fetchone()
    briefing_on = any("brief" in str(j.get("name", "")).lower() and j.get("state") == "active"
                      for j in X.routines().get("jobs", []))
    watching = conn.execute("SELECT COUNT(*) FROM watchlist WHERE active=1").fetchone()[0]
    steps = [
        {"key": "gmail", "label": "Gmail connected", "done": g["can_read"], "gain": "needed"},
        {"key": "interests", "label": "Interests picked", "done": bool(prof.get("preferences", {}).get("target_roles") or (topics and json.loads(topics["value"]))), "gain": "better ranking"},
        {"key": "briefing", "label": "Briefing time set", "done": briefing_on, "gain": "07:30"},
        {"key": "cv", "label": "Add your CV", "done": prof.get("has_profile", False), "gain": "real matches"},
        {"key": "whatsapp", "label": "Pair WhatsApp", "done": X.whatsapp_paired(), "gain": "alerts on phone"},
        {"key": "watch", "label": "Watch a company or lab", "done": watching > 0, "gain": "more openings"},
    ]
    from app.career import people as PE
    from app.social import linkedin as LI2  # noqa: N812
    extra = {"synced": bool(idx.get("synced")), "linkedin": bool(LI2.status().get("connected")),
             "people_known": len(PE.contacts(conn, limit=1000)), "openings": conn.execute("SELECT COUNT(*) FROM opportunities").fetchone()[0],
             "last_sync": idx.get("last_sync")}
    name = ((prof.get("candidate") or {}).get("name") or {}).get("value")
    done = sum(st["done"] for st in steps)
    return {"steps": steps, "done": done, "messages": idx.get("messages", 0), **extra,
            "first_run": not g["can_read"] or not idx.get("synced"), "day_one": bool(idx.get("synced")) and done < 4, "name": name.split()[0] if isinstance(name, str) and name else None}


def _desk(conn) -> dict:
    """Counts for the Today cards: matches, interviews, research leads, the
    pipeline, what waits in the outbox and when the next briefing runs."""
    import re
    import time

    from app.career import tracker as TR
    from app.insights.deadlines import upcoming
    from app.services.drafts import list_drafts
    from app.social import posts as P
    now = time.time()
    try:
        m = T.match_opportunities(limit=30)
        items = m.get("items", []) if m.get("ok") else []
    except Exception:  # noqa: BLE001 - matching unavailable (no profile yet)
        items = []
    strong = [i for i in items if i["band"] == "strong"]
    try:
        replies = [i for i in T.priority_inbox(limit=30, days=14)["items"] if i["category"] not in ("newsletter", "promotion", "transactional")]
    except Exception:  # noqa: BLE001
        replies = []
    interview_rx = re.compile(r"interview|assessment|online test|coding (round|test)|call\b|hirevue|aptitude", re.I)
    events = [d for d in upcoming(conn, days=14, now=now) if d["kind"] == "event" and interview_rx.search(d["untrusted_evidence"] or "")]
    board = TR.board(conn, now)["counts"]
    discovered = conn.execute("SELECT COUNT(*) FROM opportunities WHERE status='open'").fetchone()[0]
    waiting = [{"what": f"Email · {d['subject']}", "to": d["to_addrs"], "state": "ready"} for d in list_drafts(conn, "pending")]
    waiting += [{"what": f"LinkedIn post #{p['id']}", "to": "LinkedIn", "state": "scheduled" if p["status"] == "scheduled" else "ready",
                 "when": p.get("scheduled_at_local")} for p in P.listing(conn, "draft", 20) + P.listing(conn, "scheduled", 20)]
    nxt = None
    for j in X.routines().get("jobs", []):
        if "brief" in str(j.get("name", "")).lower() and j.get("state") == "active":
            nxt = {"name": j["name"], "next_run": j.get("next_run"), "last_run": j.get("last_run"), "schedule": j.get("schedule")}
            break
    try:
        from app.reply import followup as FU
        fus = [f for f in FU.followups(conn, now=now)["items"] if f["status"] == "due"][:3]
    except Exception:  # noqa: BLE001
        fus = []
    return {"followups_due": fus, "matches": {"strong": len(strong), "closing_3d": sum(1 for i in strong if i["days_left"] is not None and 0 <= i["days_left"] <= 3),
                        "ranked": bool(items)},
            "interviews": [{"when": e["due"], "subject": e["subject"], "thread_id": e["thread_id"]} for e in events[:3]],
            "interview_count": len(events), "replies_needed": len(replies),
            "research_leads": conn.execute("SELECT COUNT(*) FROM scholars").fetchone()[0],
            "pipeline": {"discovered": discovered, **board},
            "waiting_for_you": waiting[:6], "next_briefing": nxt}


def today(req):
    from app.briefing.build import compose
    from app.services.drafts import list_drafts
    from app.social import posts as P
    conn = connect()
    try:
        b = compose(conn, T._embedder_or_none(), mark=False, reading_limit=6)
        outbox = len(list_drafts(conn, "pending")) + len(P.listing(conn, "draft", 50)) + len(P.listing(conn, "scheduled", 50))
        from app.reply import spam_watch as SW
        return ok({"briefing": b, "outbox": outbox, "waiting": X.waiting_on_them(conn)[:5], "setup": setup(conn),
                   "activity": X.activity(8), "spam": SW.listing(conn), **_desk(conn)})
    finally:
        conn.close()


def spam_check(req):
    """Headers of recent Spam only; see app/reply/spam_watch.py for what is and is not read."""
    from app.reply import spam_watch as SW
    from app.services.gmail_client import GmailNotConfigured, get_gmail
    try:
        gmail = get_gmail()
    except GmailNotConfigured as e:
        return ok({"ok": False, "error": str(e)}, 400)
    conn = connect()
    try:
        out = SW.check(conn, gmail)
        audit.log("web_spam_check", scanned=out.get("scanned", 0), flagged=len(out.get("items", [])), ok=out["ok"])
        return ok(out, 200 if out["ok"] else 502)
    finally:
        conn.close()


def spam_list(req):
    from app.reply import spam_watch as SW
    conn = connect()
    try:
        return ok(SW.listing(conn))
    finally:
        conn.close()


def spam_dismiss(req):
    from app.reply import spam_watch as SW
    conn = connect()
    try:
        return ok(SW.dismiss(conn, req.path_params["message_id"]))
    finally:
        conn.close()


def sync(req):
    return ok(T.sync_mailbox(max_messages=_int(req.query_params.get("max"), 100, 1, 300)))


# ---------------- inbox ----------------

def inbox(req):
    from app.reading import items as RI
    days = _int(req.query_params.get("days"), 14, 1, 60)
    pri = T.priority_inbox(limit=30, days=days, include_low=False)
    needs = [i for i in pri["items"] if i["category"] not in ("newsletter", "promotion", "transactional")]
    conn = connect()
    try:
        waiting = X.waiting_on_them(conn)
        reads = RI.daily(conn, T._embedder_or_none(), limit=12, mark=False, include_seen=True)
    finally:
        conn.close()
    dates = T.upcoming_deadlines(days=30)["items"]
    from app.reply import obligations as OB
    from app.reply import updates as UP
    conn = connect()
    try:
        prom = OB.collect(conn)
        changes = UP.changes(conn)[:6]
    finally:
        conn.close()
    return ok({"needs": needs, "waiting": waiting, "dates": dates, "reading": reads, "promises": prom, "changes": changes,
               "counts": {"needs": len(needs), "waiting": len(waiting), "dates": len(dates),
                          "reading": sum(len(g["items"]) for g in reads["groups"])}})


def thread(req):
    tid = req.path_params["thread_id"]
    t = T.get_email_thread(tid, max_messages=10)
    if "error" in t:
        return ok(t, 404)
    dates = [d for d in T.upcoming_deadlines(days=120, include_past_days=7)["items"] if d["thread_id"] == tid]
    return ok({**t, "dates": dates})


async def new_draft(req):
    d = await body(req)
    blockers = [str(b) for b in d.get("blockers", [])][:8] if isinstance(d.get("blockers"), list) else None
    out = T.draft_email(body=str(d.get("body", "")), to=str(d.get("to", "")), subject=str(d.get("subject", "")),
                        cc=str(d.get("cc", "")), reply_to_message_id=d.get("reply_to_message_id") or None, blockers=blockers)
    return ok(out, 200 if out.get("ok") else 400)


async def ask(req):
    d = await body(req)
    q = str(d.get("question", "")).strip()
    if not q:
        return ok({"ok": False, "error": "Ask something."}, 400)
    audit.log("web_ask", chars=len(q))
    return ok(X.ask(q))


# ---------------- outbox (approvals) ----------------

def outbox(req):
    from app.services.drafts import list_drafts
    from app.social import linkedin as LI
    from app.social import posts as P
    conn = connect()
    try:
        emails = [{**d, "approval_hash": X.email_hash(d), "blockers": json.loads(d.get("blockers") or "[]")}
                  for d in list_drafts(conn, "pending")]
        posts = [{**p, "approval_hash": X.post_hash(p)} for p in P.listing(conn, "draft", 50) + P.listing(conn, "scheduled", 50)]
        recent = [dict(r) for r in conn.execute(
            "SELECT id, to_addrs, subject, status, decided_at, decided_via FROM drafts WHERE status != 'pending' "
            "ORDER BY decided_at DESC LIMIT 10")]
        return ok({"emails": emails, "posts": posts, "recent": recent, "linkedin": LI.status()})
    finally:
        conn.close()


async def email_decision(req):
    from app.core import config
    from app.services import gmail_send
    from app.services.drafts import decide, get_draft, sends_last_hour
    from app.services.gmail_client import GmailNotConfigured, get_gmail
    from app.services.status import gmail_status
    draft_id = _int(req.path_params["draft_id"], 0, 0, 10**9)
    d_in = await body(req)
    action = req.path_params["action"]
    if action not in ("approve", "reject"):
        return ok({"ok": False, "error": "Unknown action."}, 404)
    conn = connect()
    try:
        d = get_draft(conn, draft_id)
        if d is None or d["status"] != "pending":
            return ok({"ok": False, "error": "This draft is not waiting for approval."}, 409)
        if action == "reject":
            decide(conn, draft_id, "rejected", via="dashboard")
            audit.log("web_send_email", draft_id=draft_id, outcome="rejected")
            return ok({"ok": True, "status": "rejected"})
        if d_in.get("approval_hash") != X.email_hash(d):
            return ok({"ok": False, "error": "The draft changed since you looked at it. Review it again."}, 409)
        if not gmail_status()["can_send"]:
            return ok({"ok": False, "error": "The Gmail sign-in has no send permission."}, 400)
        if sends_last_hour(conn) >= config.MAX_SENDS_PER_HOUR:
            return ok({"ok": False, "error": "Hourly send limit reached; the draft stays pending."}, 429)
        try:
            gmail_id = gmail_send.send(get_gmail(), d)
        except (GmailNotConfigured, Exception) as e:  # noqa: BLE001
            decide(conn, draft_id, "failed", via="dashboard", error=str(e))
            audit.log("web_send_email", draft_id=draft_id, outcome="failed")
            return ok({"ok": False, "status": "failed", "error": str(e)}, 502)
        decide(conn, draft_id, "sent", via="dashboard", gmail_id=gmail_id)
        audit.log("web_send_email", draft_id=draft_id, outcome="sent", to=d["to_addrs"])
        return ok({"ok": True, "status": "sent"})
    finally:
        conn.close()


async def post_decision(req):
    from app.social import linkedin as LI
    from app.social import posts as P
    post_id = _int(req.path_params["post_id"], 0, 0, 10**9)
    d_in = await body(req)
    action = req.path_params["action"]
    if action not in ("approve", "reject"):
        return ok({"ok": False, "error": "Unknown action."}, 404)
    conn = connect()
    try:
        p = P.get(conn, post_id)
        if p is None or p["status"] not in ("draft", "scheduled"):
            return ok({"ok": False, "error": "This post is not waiting for approval."}, 409)
        if action == "reject":
            P.decide(conn, post_id, "rejected")
            audit.log("web_linkedin", post_id=post_id, outcome="rejected")
            return ok({"ok": True, "status": "rejected"})
        if d_in.get("approval_hash") != X.post_hash(p):
            return ok({"ok": False, "error": "The post changed since you looked at it. Review it again."}, 409)
        if not LI.status().get("can_post"):
            return ok({"ok": False, "error": "LinkedIn is not connected for posting."}, 400)
        try:
            when = P.parse_when(str(d_in.get("at", "")))
            P.approve(conn, post_id, when, via="dashboard")
            out = P.get(conn, post_id) if when else P.publish(conn, post_id)
        except P.PostError as e:
            return ok({"ok": False, "error": str(e)}, 400)
        audit.log("web_linkedin", post_id=post_id, outcome=out["status"])
        return ok({"ok": out["status"] in ("published", "scheduled"), "status": out["status"], "url": out.get("url"), "error": out.get("error")})
    finally:
        conn.close()


# ---------------- opportunities ----------------

def _lanes(conn) -> tuple[dict, dict, set]:
    """Per opportunity: where it was found, its tracker stage, and which orgs are watched labs."""
    from app.opportunities.pipeline import list_opportunities
    src = {o["opportunity_id"]: o for o in list_opportunities(conn, status=None, limit=500)}
    comps = {r["opportunity_id"]: json.loads(r["result"]).get("component_scores") for r in conn.execute(
        "SELECT opportunity_id, result FROM match_cache")}
    labs = {r[0].lower() for r in conn.execute("SELECT name FROM watchlist WHERE active=1 AND kind='lab'")}
    return src, comps, labs


def opportunities(req):
    m = T.match_opportunities(limit=30, include_ineligible=req.query_params.get("all") == "1")
    conn = connect()
    try:
        src, comps, labs = _lanes(conn)
        scholars = [{"author_id": r["id"], "name": r["name"], "institution": r["institution"], **json.loads(r["data"])}
                    for r in conn.execute("SELECT * FROM scholars ORDER BY fetched_at DESC LIMIT 30")]
    finally:
        conn.close()

    def enrich(o):
        s = src.get(o["opportunity_id"], {})
        lane = "research" if (o.get("org") or "").lower() in labs else "advertised"
        return {**o, "sources": s.get("sources", []), "application_status": s.get("application_status", "none"),
                "deadline": s.get("deadline"), "components": comps.get(o["opportunity_id"]), "lane": lane}
    if m.get("ok"):
        return ok({"ranked": True, **m, "items": [enrich(o) for o in m["items"]], "leads": scholars})
    f = T.find_opportunities(status="open", limit=30)
    return ok({"ranked": False, "note": m.get("error"), **f, "items": [enrich(o) for o in f["items"]], "leads": scholars})


def opportunity(req):
    oid = req.path_params["opp_id"]
    d = T.opportunity_detail(oid)
    if "error" in d:
        return ok(d, 404)
    e = T.explain_match(oid)
    return ok({"detail": d, "match": e if e.get("ok") else None})


async def rate(req):
    d = await body(req)
    r = d.get("rating")
    return ok(T.rate_match(req.path_params["opp_id"], int(r) if isinstance(r, int) else None, str(d.get("label", "")), str(d.get("note", ""))))


def deadlines(req):
    return ok(T.upcoming_deadlines(days=_int(req.query_params.get("days"), 30, 1, 120)))


def export_ics(req):
    return ok(T.export_deadlines_ics(days=60))


# ---------------- reads ----------------

def reads(req):
    from app.reading import items as RI
    conn = connect()
    try:
        return ok(RI.daily(conn, T._embedder_or_none(), limit=20, mark=False, include_seen=True))
    finally:
        conn.close()


def read_item(req):
    return ok(T.read_item(req.path_params["item_id"]))


async def read_feedback(req):
    d = await body(req)
    return ok(T.reading_feedback(str(d.get("signal", "")), str(d.get("item_id", "")), str(d.get("source", "")), str(d.get("topic", ""))))


# ---------------- you ----------------

def profile(req):
    from app.profile import store
    conn = connect()
    try:
        items = store.review_items(conn)
    finally:
        conn.close()
    conn = connect()
    try:
        facts = {r["status"]: r["n"] for r in conn.execute(
            "SELECT status, COUNT(*) AS n FROM profile_facts WHERE active=1 GROUP BY status")}
        cvs = [{"id": r["id"], "filename": r["filename"], "loaded": r["loaded_at"],
                "facts": conn.execute("SELECT COUNT(*) FROM profile_facts WHERE document_id=? AND active=1", (r["id"],)).fetchone()[0]}
               for r in conn.execute("SELECT id, filename, loaded_at FROM cv_documents ORDER BY loaded_at DESC LIMIT 6")]
    finally:
        conn.close()
    return ok({"profile": T.get_profile(), "review": items[:30], "style": T.writing_style(), "linkedin": T.linkedin_status(),
               "facts": facts, "cvs": cvs, "memory": X.hermes_memory()})


async def profile_review(req):
    from app.profile import store
    d = await body(req)
    accept = {str(x) for x in d.get("accept", [])}
    reject = {str(x) for x in d.get("reject", [])}
    conn = connect()
    try:
        items = store.review_items(conn)
        done = store.apply_review(conn, items, accept, reject)
        audit.log("review_profile", outcome="dashboard", **done)
        return ok({"ok": True, **done})
    finally:
        conn.close()


async def profile_update(req):
    d = await body(req)
    fields = d.get("fields") if isinstance(d.get("fields"), dict) else {}
    return ok(T.update_profile(fields))


# ---------------- search ----------------

def search(req):
    from app.reading import items as RI
    q = (req.query_params.get("q") or "").strip()
    if not q:
        return ok({"query": q, "mail": [], "reads": [], "opportunities": []})
    mail = T.search_emails(q, top_k=6)
    conn = connect()
    try:
        rd = RI.search(conn, q, T._embedder_or_none(), days=365, top_k=4)
    finally:
        conn.close()
    opp = T.find_opportunities(status="all", query=q, limit=4)
    from app.career import people as PE
    conn = connect()
    try:
        ppl = PE.contacts(conn, q, limit=4)
        words = [w for w in q.lower().split() if len(w) > 2]
        labs = [{"author_id": r["id"], "name": r["name"], "institution": r["institution"], "topic": json.loads(r["data"]).get("topic")}
                for r in conn.execute("SELECT * FROM scholars") if words and any(
                    w in f"{r['name']} {r['institution'] or ''} {r['data']}".lower() for w in words)][:4]
    finally:
        conn.close()
    return ok({"query": q, "mail": mail.get("results", []), "retrieval": mail.get("retrieval"), "confidence": mail.get("confidence"),
               "reads": rd["results"], "opportunities": opp["items"], "people": ppl, "labs": labs})


# ---------------- hermes ----------------

def hermes(req):
    from app.core import config
    from app.retrieval.temporal import fmt
    conn = connect()
    try:
        stats = {"db_mb": round(config.DB_FILE.stat().st_size / 1e6, 1) if config.DB_FILE.exists() else 0,
                 "messages": conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0],
                 "to_embed": conn.execute("SELECT COUNT(*) FROM chunks c LEFT JOIN chunk_vectors v ON v.chunk_id=c.id "
                                          "WHERE v.chunk_id IS NULL").fetchone()[0],
                 "last_sync": fmt(r[0]) if (r := conn.execute("SELECT MAX(synced_at) FROM messages").fetchone()) and r[0] else None,
                 "watching": conn.execute("SELECT COUNT(*) FROM watchlist WHERE active=1").fetchone()[0]}
    finally:
        conn.close()
    return ok({"routines": X.routines(), "connections": X.connections(), "activity": X.activity(120), "stats": stats})



def routine_action(req):
    out = X.routine_action(req.path_params["job_id"], req.path_params["action"])
    audit.log("web_routine", job=req.path_params["job_id"], action=req.path_params["action"], ok=out["ok"])
    return ok(out, 200 if out["ok"] else 400)


# ---------------- W1: career pipeline ----------------

def applications(req):
    from app.career import tracker as TR
    conn = connect()
    try:
        return ok({**TR.board(conn), "today": TR.today(conn),
                   "discovered": conn.execute("SELECT COUNT(*) FROM opportunities WHERE status='open'").fetchone()[0]})
    finally:
        conn.close()


async def set_stage(req):
    d = await body(req)
    out = T.applications(action="set", opportunity_id=req.path_params["opp_id"], stage=str(d.get("stage", "")),
                         note=str(d.get("note", "")))
    return ok(out, 200 if out.get("ok") else 400)


def prep(req):
    out = T.applications(action="prep", opportunity_id=req.path_params["opp_id"])
    return ok(out, 200 if out.get("ok") else 404)


def watch_list(req):
    from app.career import discovery as DS
    conn = connect()
    try:
        return ok({**T.watchlist(action="list"), "discovery": DS.history(conn, 10), "plan": DS.plan(conn)["queries"]})
    finally:
        conn.close()


async def watch_add(req):
    d = await body(req)
    kw = d.get("keywords") if isinstance(d.get("keywords"), list) else []
    out = T.watchlist(action="add", name=str(d.get("name", "")), url=str(d.get("url", "")),
                      kind=str(d.get("kind", "company")), keywords=[str(k) for k in kw][:10])
    return ok(out, 200 if out.get("ok") else 400)


async def watch_remove(req):
    d = await body(req)
    return ok(T.watchlist(action="remove", name=str(d.get("name", ""))))


def watch_check(req):
    return ok(T.watchlist(action="check"))


def research_search(req):
    q = req.query_params
    insts = [x.strip() for x in (q.get("institutions") or "").split(",") if x.strip()]
    out = T.academic_search(topic=q.get("topic", ""), institutions=insts, years=_int(q.get("years"), 3, 1, 10))
    return ok(out, 200 if out.get("ok") else 400)


def research_align(req):
    out = T.research_alignment(req.path_params["author_id"])
    return ok(out, 200 if out.get("ok") else 400)


def people_list(req):
    return ok(T.contacts(action="list", query=req.query_params.get("q", "")))


def person(req):
    return ok(T.contacts(action="get", email=req.path_params["email"]))


async def person_add(req):
    d = await body(req)
    out = T.contacts(action="add", **{k: str(d.get(k, "")) for k in ("email", "name", "org", "role", "note")})
    return ok(out, 200 if out.get("ok") else 400)


async def people_import(req):
    d = await body(req)
    out = T.contacts(action="import_csv", path=str(d.get("path", "")))
    return ok(out, 200 if out.get("ok") else 400)


def answers(req):
    return ok(T.answer_bank(action="list"))


async def answer_save(req):
    d = await body(req)
    tags = d.get("tags") if isinstance(d.get("tags"), list) else []
    out = T.answer_bank(action="save", question=str(d.get("question", "")), answer=str(d.get("answer", "")),
                        tags=[str(t) for t in tags][:8], answer_id=_int(d.get("id"), 0, 0, 10**9))
    return ok(out, 200 if out.get("ok") else 400)


def answer_delete(req):
    return ok(T.answer_bank(action="delete", answer_id=_int(req.path_params["answer_id"], 0, 0, 10**9)))


# ---------------- W2: Reply Desk ----------------

def obligations_list(req):
    return ok(T.obligations(action="list", days=_int(req.query_params.get("days"), 30, 1, 120)))


async def obligation_set(req):
    d = await body(req)
    out = T.obligations(action=str(d.get("state", "")), obligation_id=req.path_params["ob_id"], note=str(d.get("note", "")))
    return ok(out, 200 if out.get("ok") else 400)


def reply_ready(req):
    out = T.reply_readiness(req.path_params["thread_id"])
    return ok(out, 200 if out.get("ok") else 404)


def followups_list(req):
    return ok(T.followups())


def changes_list(req):
    return ok(T.mail_changes())


def documents_list(req):
    return ok(T.documents(query=req.query_params.get("q", "")))



# ---------------- several CVs (the dashboard is the user: decisions here are theirs) ----------------

def cv_vault(req):
    from app.candidate import categories as CATS
    from app.candidate import graph as G
    from app.candidate import pipeline as PL
    from app.candidate import vault as VA
    from app.candidate import views as V
    conn = connect()
    try:
        cand = conn.execute("SELECT meta FROM cv_views WHERE level='candidate' AND owner_id='me'").fetchone()
        stats = G.stats(conn)
        return ok({"cvs": VA.variants(conn), "not_filed": VA.unfiled(conn), "review": PL.review(conn),
                   "categories": CATS.menu(), "fields": V.domains(conn)[:8],
                   "emphasis": json.loads(cand["meta"]).get("emphasis") if cand else None,
                   "map": G.map_view(conn), "graph": stats,
                   "knowledge": {"projects_and_roles": conn.execute(
                       "SELECT COUNT(DISTINCT m.entity_id) FROM cand_members m JOIN cand_entities e ON e.id=m.entity_id "
                       "WHERE e.withdrawn=0").fetchone()[0],
                       "claims": len(V.live_claims(conn)), "skills": stats["nodes"].get("Skill", 0)}})
    finally:
        conn.close()


async def cv_file(req):
    from app.candidate import pipeline as PL
    from app.candidate import vault as VA
    d = await body(req)
    conn = connect()
    try:
        try:
            out = VA.file(conn, int(d.get("document_id") or 0), d.get("category") or None, d.get("variant_id") or None,
                          d.get("name") or None, d.get("custom_label") or None, use_for=d.get("use_for"))
        except VA.VaultError as e:
            return ok({"ok": False, "error": str(e)}, 400)
        if conn.execute("SELECT 1 FROM profile_facts WHERE document_id=? LIMIT 1", (out["document_id"],)).fetchone():
            out["cv_vault"] = PL.refresh(conn, out["document_id"], T._embedder_or_none())
        audit.log("web_cv_file", document_id=out["document_id"])
        return ok(out)
    finally:
        conn.close()


async def cv_variant(req):
    from app.candidate import pipeline as PL
    from app.candidate import vault as VA
    d = await body(req)
    vid = int(req.path_params["variant_id"])
    conn = connect()
    try:
        try:
            if d.get("archive"):
                out = VA.archive_variant(conn, vid)
            else:
                out = VA.update_variant(conn, vid, d.get("name") or None, d.get("category") or None,
                                        d.get("custom_label") or None, d.get("use_for"))
                conn.commit()
        except VA.VaultError as e:
            return ok({"ok": False, "error": str(e)}, 400)
        PL.after_decision(conn, T._embedder_or_none())
        audit.log("web_cv_variant", variant_id=vid)
        return ok(out)
    finally:
        conn.close()


async def cv_active(req):
    from app.candidate import pipeline as PL
    from app.candidate import vault as VA
    d = await body(req)
    conn = connect()
    try:
        try:
            out = VA.set_active(conn, int(d.get("document_id") or 0))
        except VA.VaultError as e:
            return ok({"ok": False, "error": str(e)}, 400)
        PL.after_decision(conn, T._embedder_or_none())
        audit.log("web_cv_set_active", document_id=d.get("document_id"))
        return ok(out)
    finally:
        conn.close()


def cv_compare(req):
    conn = connect()
    try:
        return ok(T._compare(conn, _int(req.query_params.get("a"), 0, 0, 10**9), _int(req.query_params.get("b"), 0, 0, 10**9)))
    finally:
        conn.close()


async def cv_decide(req):
    from app.candidate import changes as CH
    from app.candidate import pipeline as PL
    from app.candidate import resolve as RV
    d = await body(req)
    kind, item = req.path_params["kind"], int(req.path_params["item"])
    answer = str(d.get("answer") or "")
    conn = connect()
    try:
        if kind == "same_project" and answer in ("same", "different"):
            out = RV.decide(conn, item, answer == "same")
        elif kind == "left_out" and answer in ("keep", "withdraw"):
            out = CH.decide_removal(conn, item, answer == "keep")
        elif kind == "metric" and answer in ("separate", "a", "b"):
            out = CH.decide_conflict(conn, item, "separate" if answer == "separate" else "correction",
                                     None if answer == "separate" else answer)
        elif kind == "proficiency" and answer in ("accept", "dismiss"):
            out = CH.decide_conflict(conn, item, answer)
        else:
            return ok({"ok": False, "error": "Unknown question or answer."}, 400)
        out["after"] = PL.after_decision(conn, T._embedder_or_none())
        audit.log("web_cv_decide", kind=kind, answer=answer)
        return ok(out)
    finally:
        conn.close()


def cv_evidence(req):
    from app.candidate import retrieval as CR
    q = (req.query_params.get("q") or "").strip()
    if not q:
        return ok({"ok": True, "results": []})
    conn = connect()
    try:
        return ok(CR.search(conn, q[:300], T._embedder_or_none(), 8, None, req.query_params.get("history") == "1"))
    finally:
        conn.close()


def cv_recommend(req):
    from app.candidate import recommend as RC
    conn = connect()
    try:
        return ok(RC.recommend(conn, req.path_params["opp_id"], T._embedder_or_none(), req.query_params.get("task") or "jobs"))
    finally:
        conn.close()


def cv_project(req):
    from app.candidate import retrieval as CR
    conn = connect()
    try:
        return ok(CR.entity_card(conn, req.path_params["entity_id"]))
    finally:
        conn.close()


ROUTES = [
    Route("/api/status", status), Route("/api/today", today), Route("/api/sync", sync, methods=["POST"]),
    Route("/api/spam", spam_list), Route("/api/spam/check", spam_check, methods=["POST"]),
    Route("/api/spam/{message_id}/dismiss", spam_dismiss, methods=["POST"]),
    Route("/api/inbox", inbox), Route("/api/thread/{thread_id}", thread), Route("/api/drafts", new_draft, methods=["POST"]),
    Route("/api/ask", ask, methods=["POST"]),
    Route("/api/outbox", outbox), Route("/api/outbox/email/{draft_id}/{action:str}", email_decision, methods=["POST"]),
    Route("/api/outbox/post/{post_id}/{action:str}", post_decision, methods=["POST"]),
    Route("/api/opportunities", opportunities), Route("/api/opportunities/{opp_id}", opportunity),
    Route("/api/opportunities/{opp_id}/rate", rate, methods=["POST"]),
    Route("/api/deadlines", deadlines), Route("/api/deadlines/ics", export_ics, methods=["POST"]),
    Route("/api/reads", reads), Route("/api/reads/{item_id}", read_item), Route("/api/reads-feedback", read_feedback, methods=["POST"]),
    Route("/api/profile", profile), Route("/api/profile/review", profile_review, methods=["POST"]),
    Route("/api/cvs", cv_vault), Route("/api/cvs/file", cv_file, methods=["POST"]),
    Route("/api/cvs/active", cv_active, methods=["POST"]), Route("/api/cvs/compare", cv_compare),
    Route("/api/cvs/evidence", cv_evidence), Route("/api/cvs/recommend/{opp_id}", cv_recommend),
    Route("/api/cvs/project/{entity_id}", cv_project),
    Route("/api/cvs/variant/{variant_id:int}", cv_variant, methods=["POST"]),
    Route("/api/cvs/decide/{kind}/{item:int}", cv_decide, methods=["POST"]),
    Route("/api/profile/update", profile_update, methods=["POST"]),
    Route("/api/search", search), Route("/api/hermes", hermes),
    Route("/api/hermes/routines/{job_id}/{action:str}", routine_action, methods=["POST"]),
    Route("/api/applications", applications), Route("/api/applications/{opp_id}/stage", set_stage, methods=["POST"]),
    Route("/api/applications/{opp_id}/prep", prep),
    Route("/api/watchlist", watch_list), Route("/api/watchlist", watch_add, methods=["POST"]),
    Route("/api/watchlist/remove", watch_remove, methods=["POST"]), Route("/api/watchlist/check", watch_check, methods=["POST"]),
    Route("/api/research", research_search), Route("/api/research/{author_id}", research_align),
    Route("/api/people", people_list), Route("/api/people", person_add, methods=["POST"]),
    Route("/api/people/import", people_import, methods=["POST"]), Route("/api/people/{email}", person),
    Route("/api/answers", answers), Route("/api/answers", answer_save, methods=["POST"]),
    Route("/api/answers/{answer_id}/delete", answer_delete, methods=["POST"]),
    Route("/api/obligations", obligations_list), Route("/api/obligations/{ob_id}", obligation_set, methods=["POST"]),
    Route("/api/readiness/{thread_id}", reply_ready), Route("/api/followups", followups_list),
    Route("/api/changes", changes_list), Route("/api/documents", documents_list),
]

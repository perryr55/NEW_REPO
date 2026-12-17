"""Before a reply is written: what the latest message asks, and what is still
missing. Each ask gets a status:

  ready      the answer is in hand (free calendar slots, or evidence in your profile)
  needs_you  only you can settle it (which CV, a file to attach, a fact not on file)

A draft can still be written; its unresolved items travel with it to the
outbox, and approving it then asks the user about them explicitly."""
import json
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.core import config
from app.reply.obligations import extract
from app.retrieval.temporal import fmt

WORK_START, WORK_END, SLOT_MIN = 10, 18, 30


def _busy(calendar, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """Busy spans from events.list. It works with the calendar.events permission Gmail sign-in already asked for;
    freebusy.query would need a separate read permission. Events marked Free, and ones you declined, don't count."""
    tz = ZoneInfo(config.DISPLAY_TZ)
    spans, token = [], None
    while True:
        page = calendar.events().list(calendarId=config.CALENDAR_ID, timeMin=start.isoformat(), timeMax=end.isoformat(),
                                      singleEvents=True, orderBy="startTime", maxResults=250, pageToken=token).execute()
        for ev in page.get("items", []):
            if ev.get("status") == "cancelled" or ev.get("transparency") == "transparent":
                continue
            if any(a.get("self") and a.get("responseStatus") == "declined" for a in ev.get("attendees", [])):
                continue
            s, e = ev.get("start", {}), ev.get("end", {})
            if "dateTime" in s:
                spans.append((datetime.fromisoformat(s["dateTime"].replace("Z", "+00:00")),
                              datetime.fromisoformat(e["dateTime"].replace("Z", "+00:00"))))
            elif "date" in s:                                    # an all-day event marked Busy blocks the day
                spans.append((datetime.fromisoformat(s["date"]).replace(tzinfo=tz),
                              datetime.fromisoformat(e["date"]).replace(tzinfo=tz)))
        token = page.get("nextPageToken")
        if not token:
            return spans


def calendar_problem(e: Exception) -> str:
    """A plain sentence for the margin, never the raw Google error."""
    code = getattr(getattr(e, "resp", None), "status", None)
    if code in (401, 403):
        return "Google has not given calendar access. Sign in to Google again and tick the calendar box."
    if code == 404:
        return "Your primary calendar was not found."
    return "Your calendar could not be read just now (offline?)."


def free_slots(calendar, days: int = 7, want: int = 3, now: float | None = None) -> list[str]:
    """First free 30-minute slots on working days, 10:00-18:00 local, from the user's primary calendar."""
    tz = ZoneInfo(config.DISPLAY_TZ)
    start = datetime.fromtimestamp(now or time.time(), tz) + timedelta(hours=12)
    end = start + timedelta(days=days)
    spans = _busy(calendar, start, end)
    out, day = [], start.date()
    while day <= end.date() and len(out) < want:
        if day.weekday() < 5:
            t = datetime(day.year, day.month, day.day, WORK_START, 0, tzinfo=tz)
            while t.hour < WORK_END and len(out) < want:
                t2 = t + timedelta(minutes=SLOT_MIN)
                if t > start and not any(a < t2 and t < b for a, b in spans):
                    out.append(t.strftime("%a %d %b %H:%M"))
                    t += timedelta(hours=3)          # spread suggestions across the day
                else:
                    t = t2
        day += timedelta(days=1)
    return out


def _evidence_for(conn, sentence: str) -> list[str]:
    from app.profile import store
    from app.skills import background, taxonomy
    from app.skills.link import scan_all
    bg = background.build(store.evidence_items(conn), conn)
    shown = {r["id"]: r for r in bg["areas"] + bg["skills"]}
    found = []
    for m in scan_all(sentence, conn):
        for cid in [m["skill_id"], *taxonomy.ancestors(conn, m["skill_id"])]:
            if cid in shown:
                r = shown[cid]
                found.append(f"{r['label']} ({r['level']}): " + "; ".join(e["where"] for e in r["evidence"][:2]))
                break
    return found[:3]


def readiness(conn, thread_id: str, calendar=None, now: float | None = None) -> dict:
    msgs = conn.execute("SELECT * FROM messages WHERE thread_id=? ORDER BY internal_ts", (thread_id,)).fetchall()
    if not msgs:
        return {"ok": False, "error": f"No thread {thread_id} in the index."}
    last = next((m for m in reversed(msgs) if not m["is_sent"]), None)
    if last is None:
        return {"ok": True, "thread_id": thread_id, "asks": [], "blockers": [], "note": "Only your own messages in this thread."}
    asks = [o for o in extract(last) if o["direction"] == "i_owe" and o["how"] == "they asked"]
    cvs = [r["filename"] or f"CV {r['id']}" for r in conn.execute("SELECT id, filename FROM cv_documents ORDER BY loaded_at DESC")]
    out, slots, cal_error = [], None, None
    for n, a in enumerate(asks, start=1):
        item = {"n": n, "sentence": a["sentence"], "kind": a["kind"], "due": fmt(a["due_ts"]) if a["due_ts"] else None}
        if a["kind"] == "time":
            if calendar is not None and slots is None:
                try:
                    slots = free_slots(calendar, now=now)
                except Exception as e:  # noqa: BLE001 - no calendar permission or offline
                    cal_error, slots = calendar_problem(e), []
            if slots:
                item.update(status="ready", answer=f"Free: {', '.join(slots)}", source="your Google Calendar, read just now")
            else:
                item.update(status="needs_you", question="Which times suit you?",
                            why=cal_error or "Calendar is not connected, so check it yourself.")
        elif a["kind"] == "file":
            wants_cv = any(w in a["sentence"].lower() for w in ("cv", "resume", "résumé"))
            item.update(status="needs_you", options=cvs if wants_cv else [],
                        question=("Which CV should go?" if wants_cv and len(cvs) > 1 else "Attach the file yourself"),
                        why="Drafts here cannot carry attachments: send this reply from Gmail, or answer with a link.")
        elif a["kind"] == "question":
            ev = _evidence_for(conn, a["sentence"])
            if ev:
                item.update(status="ready", answer="Your evidence: " + " | ".join(ev), source="your confirmed profile")
            else:
                item.update(status="needs_you", question="What is your answer?", why="Nothing in your profile answers this")
        else:
            item.update(status="needs_you", question="Will you do this, and by when?", why="An action only you can commit to")
        out.append(item)
    blockers = [f"{i['n']}. {i['question']} ({i['sentence'][:80]})" for i in out if i["status"] == "needs_you"]
    return {"ok": True, "thread_id": thread_id, "message_id": last["id"], "from": last["sender"], "subject": last["subject"],
            "asks": out, "blockers": blockers,
            "note": ("Everything asked can be answered from what is on file." if not blockers else
                     "Write the reply, and pass the unresolved items as blockers to draft_email so the approval asks about them.")}


def attach_blockers(conn, draft_id: int, blockers: list[str]) -> None:
    conn.execute("UPDATE drafts SET blockers=? WHERE id=?", (json.dumps([str(b)[:200] for b in blockers][:8]), draft_id))
    conn.commit()

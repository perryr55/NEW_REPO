"""Google Calendar: put deadlines on the user's calendar, once each.

The event id is derived from the deadline chain's root id (hex digits are valid
base32hex), so adding the same deadline twice is impossible and a moved
deadline updates its existing event instead of creating a second one.
.ics export is the no-permission fallback: a file any calendar can import.
"""
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from googleapiclient.errors import HttpError

from app.core import config


def event_id(root_id: str) -> str:
    return f"hpa{root_id}"            # lowercase a-v and 0-9 only, 5-1024 chars


def _tz() -> ZoneInfo:
    return ZoneInfo(config.DISPLAY_TZ)


def event_body(d: dict) -> dict:
    label = "Deadline" if d["kind"] == "deadline" else "Event"
    due = datetime.fromtimestamp(d["due_ts"], _tz())
    body = {
        "id": event_id(d["root_id"]),
        "summary": f"[{label}] {d['subject']}"[:200],
        "description": f"{d['evidence']}\n\nFrom: {d['sender']}\n{d.get('gmail_url') or ''}\n"
                       "Added by the Hermes personal agent.",
        "reminders": {"useDefault": False,
                      "overrides": [{"method": "popup", "minutes": 24 * 60}, {"method": "popup", "minutes": 120}]},
        "extendedProperties": {"private": {"hermes_deadline_root": d["root_id"]}},
    }
    if d["all_day"]:
        body["start"] = {"date": due.strftime("%Y-%m-%d")}
        body["end"] = {"date": (due + timedelta(days=1)).strftime("%Y-%m-%d")}
    else:
        length = 30 if d["kind"] == "deadline" else 60
        start = due - timedelta(minutes=length) if d["kind"] == "deadline" else due
        body["start"] = {"dateTime": start.isoformat(), "timeZone": config.DISPLAY_TZ}
        body["end"] = {"dateTime": (start + timedelta(minutes=length)).isoformat(), "timeZone": config.DISPLAY_TZ}
    return body


def upsert_event(calendar, d: dict) -> dict:
    """Insert the event; if it already exists (409), patch it to the current date."""
    body = event_body(d)
    try:
        ev = calendar.events().insert(calendarId=config.CALENDAR_ID, body=body).execute()
        action = "created"
    except HttpError as e:
        if e.resp.status != 409:
            raise
        patch = {k: body[k] for k in ("summary", "description", "start", "end")}
        ev = calendar.events().patch(calendarId=config.CALENDAR_ID, eventId=body["id"], body=patch).execute()
        action = "updated"
    return {"action": action, "event_id": body["id"], "html_link": ev.get("htmlLink")}


def get_calendar():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    from app.services.gmail_client import GmailNotConfigured

    if not config.TOKEN_FILE.exists():
        raise GmailNotConfigured("No Google token. Run: python gmail_quickstart.py")
    creds = Credentials.from_authorized_user_file(str(config.TOKEN_FILE))
    if not creds.valid:
        creds.refresh(Request())
        config.TOKEN_FILE.write_text(creds.to_json())
    return build("calendar", "v3", credentials=creds, cache_discovery=False)


def _ics_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def to_ics(deadlines: list[dict]) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//hermes-personal-agent//deadlines//EN",
             "CALSCALE:GREGORIAN"]
    for d in deadlines:
        b = event_body(d)
        lines += ["BEGIN:VEVENT", f"UID:{b['id']}@hermes-personal-agent", f"DTSTAMP:{stamp}"]
        if "date" in b["start"]:
            lines += [f"DTSTART;VALUE=DATE:{b['start']['date'].replace('-', '')}",
                      f"DTEND;VALUE=DATE:{b['end']['date'].replace('-', '')}"]
        else:
            s = datetime.fromisoformat(b["start"]["dateTime"]).astimezone(ZoneInfo("UTC"))
            e = datetime.fromisoformat(b["end"]["dateTime"]).astimezone(ZoneInfo("UTC"))
            lines += [f"DTSTART:{s.strftime('%Y%m%dT%H%M%SZ')}", f"DTEND:{e.strftime('%Y%m%dT%H%M%SZ')}"]
        lines += [f"SUMMARY:{_ics_escape(b['summary'])}", f"DESCRIPTION:{_ics_escape(b['description'])}",
                  "BEGIN:VALARM", "ACTION:DISPLAY", "DESCRIPTION:Reminder", "TRIGGER:-P1D", "END:VALARM",
                  "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def record(conn, root_id: str, result: dict, due_ts: int) -> None:
    conn.execute(
        "INSERT INTO calendar_events (root_id, event_id, html_link, synced_due, updated_at) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(root_id) DO UPDATE SET html_link=excluded.html_link, synced_due=excluded.synced_due, "
        "updated_at=excluded.updated_at",
        (root_id, result["event_id"], result["html_link"], due_ts, int(time.time())))
    conn.commit()
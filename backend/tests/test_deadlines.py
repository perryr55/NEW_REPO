"""Deadline extraction, supersession, calendar sync and .ics export."""
import asyncio
import json
from datetime import datetime
from zoneinfo import ZoneInfo

import httplib2
import pytest
from fastmcp import Client
from googleapiclient.errors import HttpError

import mcp_server
from app.core import config
from app.ingestion.parser import parse_message
from app.insights.deadlines import extract, scan_messages, upcoming
from app.insights.priority import priority_inbox
from app.services import calendar_service as cal
from app.storage import repository as repo
from app.storage.db import connect
from tests.fake_gmail import make_message

IST = ZoneInfo("Asia/Kolkata")
SENT = int(datetime(2026, 12, 1, 10, 0, tzinfo=IST).timestamp())      # a Tuesday
NOW = int(datetime(2026, 12, 2, 9, 0, tzinfo=IST).timestamp())


def _local(ts):
    return datetime.fromtimestamp(ts, IST)


def _one(text):
    found = extract(text, SENT)
    assert len(found) == 1, found
    return found[0]


# ---------- extraction ----------

@pytest.mark.parametrize("text, date, all_day, kind", [
    ("Applications close on 20 December.", "2026-12-20", True, "deadline"),
    ("The deadline is 05/01/2027.", "2027-01-05", True, "deadline"),                # day-month order
    ("Register before Dec 18, 2026 at 6 PM", "2026-12-18 18:00", False, "deadline"),
    ("Submit by tomorrow 11:59 pm.", "2026-12-02 23:59", False, "deadline"),
    ("Last date: 7th Jan", "2027-01-07", True, "deadline"),
    ("Your interview is on Monday at 3 pm IST.", "2026-12-07 15:00", False, "event"),
    ("Exam on 12.12.2026 from 9:00 to 12:00", "2026-12-12 09:00", False, "event"),
    ("Hackathon registrations close this Sunday.", "2026-12-06", True, "deadline"),
])
def test_extracts_dates_in_common_formats(text, date, all_day, kind):
    d = _one(text)
    fmt = "%Y-%m-%d" if all_day else "%Y-%m-%d %H:%M"
    assert _local(d["due_ts"]).strftime(fmt) == date
    assert d["all_day"] is all_day and d["kind"] == kind


@pytest.mark.parametrize("text", [
    "This is a 2 months internship for the 2027 batch with 10 positions.",   # durations, years, counts
    "We will get back to you in 2 weeks.",                                    # 'We' is not Wednesday
    "Thanks, see you on Monday!",                                             # a date with no trigger word
    "The hackathon was held on 3 March 2025.",                                # far in the past
])
def test_ignores_things_that_are_not_deadlines(text):
    assert extract(text, SENT) == []


# ---------- supersession ----------

def _db(tmp_path, msgs):
    conn = connect(tmp_path / "d.db")
    for m in msgs:
        repo.save_parsed(conn, parse_message(m))
    conn.commit()
    return conn


THREAD = [
    make_message("a1", "t1", "Quant Research Internship", "Applications close on 20 December. Apply at our portal.",
                 sender="HR <hr@alphacap.example>", ts=SENT),
    make_message("a2", "t1", "Re: Quant Research Internship", "Update: the deadline has been extended to 27 December.",
                 sender="HR <hr@alphacap.example>", ts=SENT + 5 * 86400),
    make_message("b1", "t2", "Workshop", "The workshop is scheduled for 10 December at 4 pm.",
                 sender="Club <club@college.example>", ts=SENT),
]


def test_later_email_supersedes_and_keeps_history(tmp_path):
    conn = _db(tmp_path, THREAD)
    assert scan_messages(conn) == 3
    assert scan_messages(conn) == 0                                  # idempotent
    items = upcoming(conn, days=60, now=NOW)
    quant = [i for i in items if i["thread_id"] == "t1"]
    assert len(quant) == 1 and quant[0]["due"] == "2026-12-27"
    assert quant[0]["changed_from"] == ["2026-12-20"]
    roots = {r[0] for r in conn.execute("SELECT root_id FROM deadlines WHERE thread_id='t1'")}
    assert len(roots) == 1                                           # one chain, one calendar event
    assert any(i["thread_id"] == "t2" and i["kind"] == "event" for i in items)


def test_unrelated_dates_in_one_thread_do_not_supersede(tmp_path):
    msgs = [make_message("c1", "t3", "Course", "Assignment 1 is due on 10 December.", ts=SENT),
            make_message("c2", "t3", "Re: Course", "The guest lecture is scheduled for 15 December at 5 pm.",
                         ts=SENT + 86400)]
    conn = _db(tmp_path, msgs)
    scan_messages(conn)
    assert len(upcoming(conn, days=60, now=NOW)) == 2


def test_priority_inbox_boosts_imminent_deadlines(tmp_path):
    conn = _db(tmp_path, [make_message("s1", "t9", "Form", "Please submit the form by tomorrow 5 pm.",
                                       sender="Office <office@college.example>", ts=SENT)])
    scan_messages(conn)
    item = priority_inbox(conn, now=NOW, include_low=True)["items"][0]
    assert any(r.startswith("deadline in 0 days") or r.startswith("deadline in 1 day") for r in item["reasons"])


# ---------- calendar ----------

class FakeCalendar:
    def __init__(self):
        self.events_by_id = {}
        self.calls = []

    def events(self):
        return self

    def insert(self, calendarId, body):
        def run():
            self.calls.append(("insert", body["id"]))
            if body["id"] in self.events_by_id:
                raise HttpError(httplib2.Response({"status": 409}), b"duplicate")
            self.events_by_id[body["id"]] = body
            return {"htmlLink": f"https://calendar.example/{body['id']}"}
        return type("C", (), {"execute": lambda _s: run()})()

    def patch(self, calendarId, eventId, body):
        def run():
            self.calls.append(("patch", eventId))
            self.events_by_id[eventId].update(body)
            return {"htmlLink": f"https://calendar.example/{eventId}"}
        return type("C", (), {"execute": lambda _s: run()})()


def test_event_ids_are_valid_base32hex():
    eid = cal.event_id("0123456789abcdef0123")
    assert 5 <= len(eid) <= 1024 and set(eid) <= set("abcdefghijklmnopqrstuv0123456789")


def test_moved_deadline_updates_the_same_event(tmp_path):
    conn = _db(tmp_path, THREAD[:1])
    scan_messages(conn)
    fake = FakeCalendar()
    d = dict(conn.execute("SELECT d.*, m.subject, m.sender FROM deadlines d JOIN messages m ON m.id=d.message_id").fetchone())
    assert cal.upsert_event(fake, d)["action"] == "created"

    repo.save_parsed(conn, parse_message(THREAD[1]))                 # the extension arrives
    scan_messages(conn)
    d2 = dict(conn.execute("SELECT d.*, m.subject, m.sender FROM deadlines d JOIN messages m ON m.id=d.message_id "
                           "WHERE d.status='active'").fetchone())
    res = cal.upsert_event(fake, d2)
    assert res["action"] == "updated" and len(fake.events_by_id) == 1
    assert next(iter(fake.events_by_id.values()))["start"] == {"date": "2026-12-27"}


def test_timed_event_and_ics_export(tmp_path):
    conn = _db(tmp_path, THREAD[2:])
    scan_messages(conn)
    d = dict(conn.execute("SELECT d.*, m.subject, m.sender FROM deadlines d JOIN messages m ON m.id=d.message_id").fetchone())
    body = cal.event_body(d)
    assert body["start"]["dateTime"].startswith("2026-12-10T16:00") and body["start"]["timeZone"] == "Asia/Kolkata"
    ics = cal.to_ics([d])
    assert ics.startswith("BEGIN:VCALENDAR\r\n") and "DTSTART:20261210T103000Z" in ics and ics.count("BEGIN:VEVENT") == 1


@pytest.fixture
def mcp_env(tmp_path, monkeypatch):
    conn = _db(tmp_path, THREAD)
    scan_messages(conn)
    conn.close()
    token = tmp_path / "tok.json"
    token.write_text(json.dumps({"token": "x", "scopes": config.GOOGLE_SCOPES}))
    monkeypatch.setattr(config, "DB_FILE", tmp_path / "d.db")
    monkeypatch.setattr(config, "TOKEN_FILE", token)
    monkeypatch.setattr(config, "ICS_FILE", tmp_path / "deadlines.ics")
    fake = FakeCalendar()
    monkeypatch.setattr(cal, "get_calendar", lambda: fake)
    return {"fake": fake, "token": token, "tmp": tmp_path}


def _call(tool, args, answer=None):
    async def handler(message, response_type, params, context):
        handler.seen = message
        return answer
    handler.seen = None

    async def run():
        kwargs = {"elicitation_handler": handler} if answer is not None else {}
        async with Client(mcp_server.mcp, mode="legacy", **kwargs) as c:
            return (await c.call_tool(tool, args)).data
    return asyncio.run(run()), handler.seen


def test_calendar_tool_adds_only_after_approval(mcp_env):
    conn = connect(config.DB_FILE)
    ids = [r[0] for r in conn.execute("SELECT id FROM deadlines WHERE status='active'")]
    conn.close()
    data, prompt = _call("add_deadlines_to_calendar", {"deadline_ids": ids}, answer=False)
    assert data["status"] == "declined" and mcp_env["fake"].events_by_id == {}
    assert "Add 2 item(s)" in prompt
    data, _ = _call("add_deadlines_to_calendar", {"deadline_ids": ids}, answer=True)
    assert data["status"] == "added" and len(mcp_env["fake"].events_by_id) == 2
    listed, _ = _call("upcoming_deadlines", {"days": 365, "include_past_days": 365})
    assert all(i["on_calendar"] for i in listed["items"])


def test_calendar_tool_needs_the_calendar_scope(mcp_env):
    mcp_env["token"].write_text(json.dumps({"token": "x", "scopes": config.GMAIL_SCOPES}))
    data, prompt = _call("add_deadlines_to_calendar", {"deadline_ids": ["x"]}, answer=True)
    assert data["ok"] is False and "export_deadlines_ics" in data["error"] and prompt is None


def test_ics_tool_writes_a_file(mcp_env, monkeypatch):
    import time as _t
    monkeypatch.setattr(_t, "time", lambda: NOW)
    data, _ = _call("export_deadlines_ics", {"days": 60})
    ics = (mcp_env["tmp"] / "deadlines.ics").read_text()
    assert data["ok"] and data["events"] == 2 and ics.startswith("BEGIN:VCALENDAR")

# ---------- forwarded mail and cancellation ----------

def _fwd(body, orig_date, orig_from="HR <hr@alphacap.example>", subject="Quant Research Internship"):
    return (f"---------- Forwarded message ---------\nFrom: {orig_from}\nDate: {orig_date}\n"
            f"Subject: {subject}\nTo: <student@college.example>\n\n{body}")


def _ts(day, hour=10):
    return int(datetime(2026, 12, day, hour, 0, tzinfo=IST).timestamp())


def test_relative_dates_in_forwards_use_the_original_date(tmp_path):
    body = _fwd("Applications close tomorrow at 5 pm.", "Mon, 7 Dec 2026 at 09:00")
    conn = _db(tmp_path, [make_message("f1", "tf1", "Fwd: Quant Research Internship", body,
                                       sender="Me <me@example.com>", ts=_ts(14))])
    scan_messages(conn)
    row = conn.execute("SELECT due_ts, forwarded FROM deadlines").fetchone()
    assert _local(row[0]).strftime("%Y-%m-%d %H:%M") == "2026-12-08 17:00" and row[1] == 1


def test_stale_forward_cannot_undo_an_extension_and_cancellation_wins(tmp_path):
    """The case from the design review: original, extension, a late forward of the
    original, then cancellation. Each arrives as a separate forwarded thread."""
    msgs = [
        make_message("o", "t_o", "Fwd: Quant Research Internship",
                     _fwd("Application deadline: 22 December.", "Wed, 16 Dec 2026 at 10:00"),
                     sender="Me <me@example.com>", ts=_ts(16, 11)),
        make_message("e", "t_e", "Fwd: Re: Quant Research Internship",
                     _fwd("The deadline has been extended to 27 December.", "Fri, 18 Dec 2026 at 10:00"),
                     sender="Me <me@example.com>", ts=_ts(18, 11)),
        make_message("late", "t_late", "Fwd: Quant Research Internship",
                     _fwd("Application deadline: 22 December.", "Wed, 16 Dec 2026 at 10:00"),
                     sender="Me <me@example.com>", ts=_ts(19, 11)),
    ]
    conn = _db(tmp_path, msgs)
    scan_messages(conn)
    now = _ts(19, 12)
    active = upcoming(conn, days=30, now=now)
    assert [i["due"] for i in active] == ["2026-12-27"]
    assert active[0]["changed_from"] and set(active[0]["changed_from"]) == {"2026-12-22"}

    repo.save_parsed(conn, parse_message(make_message(
        "c", "t_c", "Fwd: Re: Quant Research Internship",
        _fwd("Unfortunately the recruitment has been cancelled.", "Sun, 20 Dec 2026 at 10:00"),
        sender="Me <me@example.com>", ts=_ts(20, 11))))
    scan_messages(conn)
    assert upcoming(conn, days=30, now=_ts(20, 12)) == []
    assert all(i["status"] == "cancelled"
               for i in upcoming(conn, days=30, now=_ts(20, 12), include_superseded=True)
               if i["due"] == "2026-12-27")
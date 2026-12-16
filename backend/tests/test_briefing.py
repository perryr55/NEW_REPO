"""8e daily briefing: sections since the last briefing, [SILENT] when empty,
runs recorded only by the scheduled job, and the MCP tool."""
import asyncio
import json

import pytest
from fastmcp import Client

import mcp_server
from app.briefing.build import compose, last_run
from app.core import config
from app.ingestion.parser import parse_message
from app.insights.deadlines import scan_messages
from app.opportunities.pipeline import process_messages
from app.reading import pipeline as PL
from app.storage import repository as repo
from app.storage.db import connect
from tests.fake_gmail import make_message
from tests.test_reading import LIST, MAILS, NOW

ME = "swastika@example.com"


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_FILE", tmp_path / "b.db")
    c = connect()
    repo.set_state(c, "my_email", ME)
    msgs = [make_message("p1", "tp1", "Interview slot",
                         "Hi Swastika, could you please confirm your availability? Please reply by tomorrow 5 pm.",
                         sender="Priya Sen <priya@firm.example>", ts=NOW - 3600, labels=("INBOX", "UNREAD"), to=ME),
            make_message("o1", "to1", "Data Analyst Intern at Zeta Analytics",
                         "We are hiring a Data Analyst Intern at Zeta Analytics in Mumbai. SQL and Excel are required. "
                         "Applications close on 30 December.", sender="Zeta Careers <careers@zeta.example>",
                         ts=NOW - 7200)]
    msgs += [make_message(mid, f"t{mid}", subj, html, sender=sender, ts=ts, html=True, extra_headers=LIST)
             for mid, subj, html, sender, ts in MAILS]
    for m in msgs:
        repo.save_parsed(c, parse_message(m))
    c.execute("INSERT INTO email_insights (message_id, category, confidence, margin, scores, method, computed_at) "
              "VALUES ('p1', 'action_needed', 0.9, 0.3, '{}', 'test', ?)", (NOW,))
    c.commit()
    scan_messages(c)
    process_messages(c)
    PL.process(c, None, NOW)
    yield c
    c.close()


def test_sections(conn):
    b = compose(conn, now=NOW)
    assert not b["empty"] and b["counts"]["deadlines"] >= 1
    assert b["sections"]["deadlines"][0]["what"] == "Interview slot"
    assert [m["subject"] for m in b["sections"]["priority_mail"]] == ["Interview slot"]
    opp = b["sections"]["opportunities"]
    assert not opp["ranked"] and opp["new"][0]["org"] == "Zeta Analytics"     # no profile: listed, not ranked
    assert b["counts"]["reading"] >= 5 and b["sections"]["reading"]["groups"]
    assert json.dumps(b)                                                       # plain JSON for the agent


def test_ranked_opportunities_with_a_profile(conn):
    from app.profile import store
    from app.profile.cv_reader import redact
    from tests.test_profile import CV, EXTRACTION
    doc = store.add_document(conn, {"text": redact(CV), "page_starts": [0]})
    store.submit_extraction(conn, doc, EXTRACTION)
    opp = compose(conn, now=NOW)["sections"]["opportunities"]
    assert opp["ranked"] and opp["new"][0]["org"] == "Zeta Analytics"
    assert opp["new"][0]["eligibility"] in ("eligible", "needs_verification") and "band" in opp["new"][0]


def test_preview_does_not_move_the_clock_but_the_job_does(conn):
    compose(conn, now=NOW)
    assert last_run(conn) is None
    first = compose(conn, mark=True, now=NOW)
    assert last_run(conn) == NOW and first["counts"]["reading"] > 0
    later = compose(conn, mark=True, now=NOW + 3600)
    assert later["counts"]["priority_mail"] == 0 and later["counts"]["opportunities"] == 0
    assert later["counts"]["reading"] == 0 or later["counts"]["reading"] < first["counts"]["reading"]
    assert later["counts"]["deadlines"] >= 1                                  # still due: reminded again


def test_empty_day_is_silent(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_FILE", tmp_path / "e.db")
    c = connect()
    b = compose(c, mark=True, now=NOW)
    assert b["empty"] and b["reply_exactly"] == "[SILENT]"
    assert last_run(c) is None                                                # an empty run is not "the last briefing"
    c.close()


def test_mcp_tool(conn, monkeypatch):
    monkeypatch.setattr(mcp_server, "_embedder_or_none", lambda: None)

    async def run():
        async with Client(mcp_server.mcp) as c:
            return (await c.call_tool("daily_briefing", {})).data
    out = asyncio.run(run())
    assert out["ok"] and "sections" in out and out["counts"]["deadlines"] >= 0
"""Tests run the MCP server in memory and also as a real subprocess over stdio,
the same way Hermes starts it. They use temporary files, not your real token."""
import asyncio
import json
import sys
from pathlib import Path

from fastmcp import Client

import mcp_server
from app.core import config
from app.services import status

SERVER = Path(__file__).resolve().parents[1] / "mcp_server.py"


def _token(tmp_path, scopes):
    p = tmp_path / "gmail_token.json"
    p.write_text(json.dumps({"token": "x", "scopes": scopes}))
    return p


def test_gmail_status_reads_scopes(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "TOKEN_FILE", _token(tmp_path, [config.GMAIL_READ]))
    assert status.gmail_status() == {"token": True, "can_read": True, "can_send": False, "can_calendar": False}

def test_gmail_status_without_token(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "TOKEN_FILE", tmp_path / "missing.json")
    assert status.gmail_status()["token"] is False


def test_ollama_down_is_reported_not_raised(monkeypatch):
    monkeypatch.setattr(config, "OLLAMA_URL", "http://127.0.0.1:9")
    assert status.ollama_status(timeout=0.5) == {"running": False, "embed_model": False}


def test_status_never_contains_token_value(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "TOKEN_FILE", _token(tmp_path, config.GMAIL_SCOPES))
    assert '"x"' not in json.dumps(status.system_status())


def test_tool_is_listed_and_callable_in_memory():
    async def run():
        async with Client(mcp_server.mcp) as c:
            names = [t.name for t in await c.list_tools()]
            result = await c.call_tool("email_system_status", {})
            return names, result.data
    names, data = asyncio.run(run())
    assert {"add_deadlines_to_calendar", "draft_email", "email_system_status",
                            "export_deadlines_ics", "get_email_thread", "priority_inbox", "search_emails",
                            "send_email", "sync_mailbox", "upcoming_deadlines", "send_email", "get_profile", "load_cv", "submit_cv_extraction", "update_profile", "review_profile",
                            "analyze_github_project", "find_opportunities", "opportunity_detail", "match_opportunities", "explain_match", "rate_match" } <= set(names)
    assert set(data) == {"system", "gmail", "ollama", "index", "rag_implemented"}


def test_tool_works_over_stdio_subprocess():
    from fastmcp.client.transports import StdioTransport
    transport = StdioTransport(command=sys.executable, args=[str(SERVER)])

    async def run():
        async with Client(transport) as c:
            return (await c.call_tool("email_system_status", {})).data
    assert asyncio.run(run())["system"] == "Personal Email Intelligence"


def test_sync_tool_without_token_explains_what_to_do(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "TOKEN_FILE", tmp_path / "missing.json")

    async def run():
        async with Client(mcp_server.mcp) as c:
            return (await c.call_tool("sync_mailbox", {"max_messages": 5})).data
    data = asyncio.run(run())
    assert data["ok"] is False and "gmail_quickstart" in data["error"]



def test_search_tool_end_to_end_keyword_only(tmp_path, monkeypatch):
    from tests.corpus import build
    conn, _ = build(tmp_path, embed=False)
    conn.close()
    monkeypatch.setattr(config, "DB_FILE", tmp_path / "corpus.db")
    monkeypatch.setattr(config, "OLLAMA_URL", "http://127.0.0.1:9")    # nothing listening

    async def run():
        async with Client(mcp_server.mcp) as c:
            found = (await c.call_tool("search_emails", {"query": "train tickets"})).data
            thread = (await c.call_tool("get_email_thread", {"thread_id": "t_trip"})).data
            bad = (await c.call_tool("search_emails", {"query": "x", "after": "16/12/2026"})).data
            return found, thread, bad
    found, thread, bad = asyncio.run(run())
    assert found["results"][0]["thread_id"] == "t_trip"
    assert found["retrieval"]["mode"] == "keyword_only"
    assert thread["messages"][0]["message_id"] == "tr"
    assert "YYYY-MM-DD" in bad["hint"]
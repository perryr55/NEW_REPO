"""Drafts and approval-gated sending.

The approval prompt is an MCP elicitation: the test client plays the user and
answers yes, no, or nothing. A fake Gmail records what would have been sent.

Clients connect in "legacy" (handshake-era) mode, the protocol era in which
Hermes documents its elicitation support. On the newest era (2026-07-28)
server-initiated prompts do not exist; a test checks that this fails safe.
"""
import asyncio
import base64
import email
import json

import pytest
from fastmcp import Client
from fastmcp.client.elicitation import ElicitResult

import mcp_server
from app.core import config
from app.services import drafts, gmail_send, gmail_client
from app.services.drafts import DraftError
from tests.corpus import build

GOOD_SCOPES = [config.GMAIL_READ, config.GMAIL_SEND]


class SendRecorder:
    def __init__(self):
        self.sent = []

    def users(self):
        return self

    def messages(self):
        return self

    def send(self, userId, body):
        self.sent.append(body)

        class _C:
            def execute(_):
                return {"id": f"sent{len(self.sent)}"}
        return _C()


@pytest.fixture
def env(tmp_path, monkeypatch):
    conn, _ = build(tmp_path, embed=False)
    conn.close()
    token = tmp_path / "gmail_token.json"
    token.write_text(json.dumps({"token": "x", "scopes": GOOD_SCOPES}))
    monkeypatch.setattr(config, "DB_FILE", tmp_path / "corpus.db")
    monkeypatch.setattr(config, "TOKEN_FILE", token)
    recorder = SendRecorder()
    monkeypatch.setattr(gmail_client, "get_gmail", lambda: recorder)
    return {"recorder": recorder, "token": token, "tmp": tmp_path}


def _call(tool, args, answer=None, mode="legacy"):
    """answer: True / False = user's choice, "decline", "cancel", or None = no handler."""
    async def handler(message, response_type, params, context):
        handler.seen = message
        if answer == "decline":
            return ElicitResult(action="decline")
        if answer == "cancel":
            return ElicitResult(action="cancel")
        return answer
    handler.seen = None

    async def run():
        kwargs = {"elicitation_handler": handler} if answer is not None else {}
        async with Client(mcp_server.mcp, mode=mode, **kwargs) as c:
            return (await c.call_tool(tool, args)).data
    return asyncio.run(run()), handler.seen


def _draft(**kw):
    data, _ = _call("draft_email", {"body": "Thank you, I confirm.", **kw})
    assert data["ok"], data
    return data["draft_id"]


# ---------- drafts ----------

def test_reply_draft_fills_recipient_subject_and_thread(env):
    data, _ = _call("draft_email", {"body": "Thanks, noted.", "reply_to_message_id": "q2"})
    assert data["to"] == "hr@alphacap.example"
    assert data["subject"] == "Re: Quant Research Internship at Alpha Capital"
    assert data["new_recipients"] is None
    assert "not sent" in data["status"]


def test_new_recipient_is_flagged(env):
    data, _ = _call("draft_email", {"body": "Hi", "to": "stranger@unknown.example", "subject": "Hello"})
    assert data["new_recipients"] == "stranger@unknown.example"


def test_invalid_drafts_are_refused(env):
    for args in ({"body": "x", "to": "not-an-address", "subject": "s"},
                 {"body": "x", "subject": "s"},
                 {"body": "   ", "to": "a@b.example", "subject": "s"},
                 {"body": "x", "reply_to_message_id": "missing"},
                 {"body": "x", "subject": "s", "to": ", ".join(f"p{i}@b.example" for i in range(6))}):
        data, _ = _call("draft_email", args)
        assert data["ok"] is False, args


def test_parse_recipients_dedupes_and_lowercases():
    assert drafts.parse_recipients("A <A@X.example>, a@x.example, b@y.example") == ["a@x.example", "b@y.example"]
    with pytest.raises(DraftError):
        drafts.parse_recipients("bob@nowhere")


# ---------- sending ----------

def test_send_only_after_user_says_yes(env):
    draft_id = _draft(reply_to_message_id="q2")
    data, prompt = _call("send_email", {"draft_id": draft_id}, answer=True)
    assert data["status"] == "sent"
    assert "To: hr@alphacap.example" in prompt and "Thank you, I confirm." in prompt
    sent = env["recorder"].sent
    assert len(sent) == 1 and sent[0]["threadId"] == "t_quant"
    msg = email.message_from_bytes(base64.urlsafe_b64decode(sent[0]["raw"]))
    assert msg["To"] == "hr@alphacap.example" and msg["Subject"].startswith("Re: ")
    again, _ = _call("send_email", {"draft_id": draft_id}, answer=True)
    assert again["ok"] is False and "already sent" in again["error"]       # no double send


def test_user_saying_no_rejects_and_sends_nothing(env):
    for answer in (False, "decline"):
        draft_id = _draft(to="hr@alphacap.example", subject="Question")
        data, _ = _call("send_email", {"draft_id": draft_id}, answer=answer)
        assert data["status"] == "rejected"
    assert env["recorder"].sent == []


def test_no_answer_leaves_draft_pending(env):
    draft_id = _draft(to="hr@alphacap.example", subject="Question")
    data, _ = _call("send_email", {"draft_id": draft_id}, answer="cancel")
    assert data["status"] == "pending" and env["recorder"].sent == []


def test_client_that_cannot_prompt_never_sends(env):
    draft_id = _draft(to="hr@alphacap.example", subject="Question")
    data, _ = _call("send_email", {"draft_id": draft_id}, answer=None)
    assert data["ok"] is False and data["status"] == "pending"
    assert env["recorder"].sent == []


def test_newest_protocol_without_prompts_fails_safe(env):
    draft_id = _draft(to="hr@alphacap.example", subject="Question")
    data, prompt = _call("send_email", {"draft_id": draft_id}, answer=True, mode="auto")
    assert data["status"] == "pending" and prompt is None and env["recorder"].sent == []


def test_new_recipient_warning_is_shown_in_the_prompt(env):
    draft_id = _draft(to="stranger@unknown.example", subject="Hi")
    _, prompt = _call("send_email", {"draft_id": draft_id}, answer=False)
    assert "WARNING: you have never emailed" in prompt and "stranger@unknown.example" in prompt


def test_missing_send_permission_is_caught_before_asking(env):
    env["token"].write_text(json.dumps({"token": "x", "scopes": [config.GMAIL_READ]}))
    draft_id = _draft(to="hr@alphacap.example", subject="Q")
    data, prompt = _call("send_email", {"draft_id": draft_id}, answer=True)
    assert data["ok"] is False and "send permission" in data["error"] and prompt is None


def test_hourly_limit(env, monkeypatch):
    monkeypatch.setattr(config, "MAX_SENDS_PER_HOUR", 1)
    first = _draft(to="hr@alphacap.example", subject="A")
    second = _draft(to="hr@alphacap.example", subject="B")
    assert _call("send_email", {"draft_id": first}, answer=True)[0]["status"] == "sent"
    data, prompt = _call("send_email", {"draft_id": second}, answer=True)
    assert "limit" in data["error"] and prompt is None


def test_audit_log_records_decisions_without_bodies(env):
    draft_id = _draft(to="hr@alphacap.example", subject="A")
    _call("send_email", {"draft_id": draft_id}, answer=False)
    lines = [json.loads(x) for x in config.AUDIT_LOG.read_text().splitlines()]
    assert [x["tool"] for x in lines][-2:] == ["draft_email", "send_email"]
    assert lines[-1]["outcome"] == "rejected"
    assert "Thank you" not in config.AUDIT_LOG.read_text()


def test_build_raw_reply_headers():
    raw = gmail_send.build_raw({"to_addrs": "a@x.example", "cc_addrs": "", "subject": "Re: Hi",
                                "body": "Hello", "in_reply_to": "<m1@x.example>", "thread_id": "t9"})
    msg = email.message_from_bytes(base64.urlsafe_b64decode(raw["raw"]))
    assert msg["In-Reply-To"] == msg["References"] == "<m1@x.example>" and raw["threadId"] == "t9"


def test_prompt_round_trip_over_stdio_with_the_official_mcp_client(tmp_path):
    """Closest to Hermes: a separate server process, the mcp SDK's ClientSession,
    and an elicitation callback standing in for Hermes's approval question."""
    import os
    import shutil
    import sys
    from pathlib import Path

    from mcp import ClientSession, StdioServerParameters, types
    from mcp.client.stdio import stdio_client

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    conn, _ = build(tmp_path, embed=False)
    draft_id = drafts.create_draft(conn, to="hr@alphacap.example", subject="Q", body="Hello")["id"]
    conn.close()
    shutil.move(tmp_path / "corpus.db", data_dir / "email_index.db")
    token = tmp_path / "tok.json"
    token.write_text(json.dumps({"token": "x", "scopes": GOOD_SCOPES}))
    server = Path(__file__).resolve().parents[1] / "mcp_server.py"
    seen = {}

    async def on_elicit(context, params):
        seen["message"] = params.message
        return types.ElicitResult(action="accept", content={"value": False})   # user says no

    async def run():
        p = StdioServerParameters(command=sys.executable, args=[str(server)],
                                  env={"PATH": os.environ.get("PATH", ""), "DATA_DIR": str(data_dir),
                                       "GOOGLE_TOKEN_FILE": str(token)})
        async with stdio_client(p) as (r, w):
            async with ClientSession(r, w, elicitation_callback=on_elicit) as s:
                await s.initialize()
                res = await s.call_tool("send_email", {"draft_id": draft_id})
                return json.loads(res.content[0].text)

    result = asyncio.run(run())
    assert "Send this email?" in seen["message"] and "hr@alphacap.example" in seen["message"]
    assert result["status"] == "rejected"
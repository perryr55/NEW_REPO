"""LinkedIn: formatting, sign-in, token file, post checks, approval-gated
publishing (now and scheduled), the cron path and the CLI's terminal guard.
LinkedIn itself is faked: no network."""
import asyncio
import io
import json
import os
import stat
import urllib.error
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastmcp import Client

import mcp_server
from app.core import config
from app.social import cli
from app.social import linkedin as LI
from app.social import linkedin_login as LOGIN
from app.social import posts as P
from app.social.ltf import to_little_text
from app.storage.db import connect

IST = ZoneInfo("Asia/Kolkata")
NOW = datetime(2026, 12, 17, 10, 0, tzinfo=IST).timestamp()


class Resp:
    def __init__(self, status=200, body=None, headers=None):
        self.status, self._body, self.headers = status, json.dumps(body or {}).encode(), headers or {}

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeLinkedIn:
    def __init__(self):
        self.calls, self.fail = [], None

    def __call__(self, req, timeout=20, context=None):
        self.calls.append(req)
        url = req.full_url
        if self.fail:
            raise urllib.error.HTTPError(url, self.fail, "err", {}, io.BytesIO(b'{"message": "nope"}'))
        if url == LI.TOKEN_URL:
            return Resp(body={"access_token": "tok123", "expires_in": 5184000, "scope": "openid,profile,w_member_social"})
        if url == LI.USERINFO_URL:
            return Resp(body={"sub": "abc", "name": "Swastika"})
        if url == LI.POSTS_URL:
            return Resp(201, {}, {"x-restli-id": f"urn:li:share:{len(self.calls)}"})
        raise AssertionError(url)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_FILE", tmp_path / "s.db")
    monkeypatch.setattr(config, "LINKEDIN_APP_FILE", tmp_path / "linkedin_app.json")
    monkeypatch.setattr(config, "LINKEDIN_TOKEN_FILE", tmp_path / "linkedin_token.json")
    monkeypatch.setattr(config, "AUDIT_LOG", tmp_path / "audit.jsonl")
    (tmp_path / "linkedin_app.json").write_text(json.dumps({"client_id": "cid", "client_secret": "sec"}))
    fake = FakeLinkedIn()
    monkeypatch.setattr(LI, "_open", fake)
    c = connect()
    yield {"conn": c, "fake": fake, "tmp": tmp_path}
    c.close()


def _connect(now=None):
    tok = LI.exchange("code1")
    return LI.save_token(tok, LI.userinfo(tok["access_token"]), now)


# ---------- formatting ----------

def test_little_text_escapes_and_hashtags():
    s = to_little_text("RAG (retrieval) works! email me@x.com #RAG #LLMs_2 a_b *bold* C#")
    assert "\\(retrieval\\)" in s and "me\\@x.com" in s and "a\\_b" in s and "\\*bold\\*" in s
    assert "{hashtag|\\#|RAG}" in s and "C\\#" in s
    assert to_little_text("plain text.") == "plain text."


def test_api_version_is_two_months_back(monkeypatch):
    monkeypatch.delenv("LINKEDIN_VERSION", raising=False)
    assert LI.api_version(datetime(2026, 12, 17).timestamp()) == "202610"
    assert LI.api_version(datetime(2027, 1, 5).timestamp()) == "202611"
    monkeypatch.setenv("LINKEDIN_VERSION", "202609")
    assert LI.api_version() == "202609"


# ---------- sign-in ----------

def test_sign_in_and_token_file(env):
    assert LI.status()["connected"] is False and LI.status()["app_configured"]
    url = LI.auth_url("st8")
    assert "w_member_social" in url and "state=st8" in url and "client_id=cid" in url
    rec = _connect()
    assert rec["person_urn"] == "urn:li:person:abc"
    mode = stat.S_IMODE(os.stat(config.LINKEDIN_TOKEN_FILE).st_mode)
    assert mode == 0o600
    s = LI.status()
    assert s["connected"] and s["can_post"] and s["days_left"] in (59, 60)
    assert "warning" in LI.status(now=rec["expires_at"] - 3 * 86400)
    assert LI.status(now=rec["expires_at"] + 1)["connected"] is False


def test_login_state_is_checked():
    assert LOGIN._parse("http://localhost:8765/linkedin/callback?code=c1&state=good", "good") == "c1"
    with pytest.raises(LI.LinkedInError):
        LOGIN._parse("http://localhost:8765/linkedin/callback?code=c1&state=evil", "good")
    with pytest.raises(LI.LinkedInError):
        LOGIN._parse("http://localhost:8765/x?error=user_cancelled_login&state=good", "good")


def test_errors_are_explained(env):
    env["fake"].fail = 401
    with pytest.raises(LI.LinkedInError, match="linkedin_login"):
        LI.exchange("c")
    env["fake"].fail = 403
    with pytest.raises(LI.LinkedInError, match="Share on LinkedIn"):
        LI.userinfo("t")


# ---------- checks ----------

def test_post_checks(env):
    c = env["conn"]
    c.execute("INSERT INTO github_evidence (url, project, data, fetched_at) VALUES ('u', 'rag', ?, 0)",
              (json.dumps({"readme": "Recall@5 improved to 0.82 on 1,200 emails"}),))
    ok = P.check(c, "Built a RAG system for my inbox: recall@5 of 0.82 on 1,200 emails in 2026. "
                    "3 lessons below. #RAG #LLM")
    assert ok["ok"] and not ok["warnings"]
    bad = P.check(c, "Reached 97% accuracy and 5000 users! Thanks @priya, mail me at a@b.co or +91 98765 43210 "
                     + " ".join(f"#t{i}" for i in range(7)))
    codes = {w["code"] for w in bad["warnings"]}
    assert {"unsupported_number", "many_hashtags", "mention_as_text", "contact_details"} <= codes
    assert set(next(w for w in bad["warnings"] if w["code"] == "unsupported_number")["numbers"]) >= {"97", "5000"}
    assert P.check(c, "  ")["ok"] is False
    assert P.check(c, "(x) " * 800)["ok"] is False                   # 3200 chars, longer once escaped
    src = P.check(c, "Read that India's GDP grew 8.2% last quarter.", sources=["GDP grew 8.2% in Q2"])
    assert not src["warnings"]


def test_schedule_time_parsing():
    assert P.parse_when("", NOW) is None
    ts = P.parse_when("2026-12-18 09:30", NOW)
    assert datetime.fromtimestamp(ts, IST).strftime("%H:%M") == "09:30"
    for bad in ("tomorrow 9am", "2026-12-16 09:00", "2027-03-01 09:00"):
        with pytest.raises(P.PostError):
            P.parse_when(bad, NOW)


# ---------- publishing ----------

def test_publish_only_approved_and_exact_text(env):
    c = env["conn"]
    _connect()
    p = P.create(c, "Shipped (finally) my email agent. #Hermes")
    with pytest.raises(P.PostError):
        P.publish(c, p["id"])                                        # not approved
    P.approve(c, p["id"], None, via="test")
    out = P.publish(c, p["id"])
    assert out["status"] == "published" and out["url"].startswith("https://www.linkedin.com/feed/update/urn:li:share:")
    sent = json.loads(env["fake"].calls[-1].data)
    assert sent["author"] == "urn:li:person:abc" and sent["commentary"] == "Shipped \\(finally\\) my email agent. {hashtag|\\#|Hermes}"
    hdrs = {k.lower(): v for k, v in env["fake"].calls[-1].header_items()}
    assert hdrs["x-restli-protocol-version"] == "2.0.0" and len(hdrs["linkedin-version"]) == 6


def test_publish_due_daily_limit_and_missed(env, monkeypatch):
    c = env["conn"]
    _connect(NOW - 86400)
    ids = [P.create(c, f"Post number {i}")["id"] for i in range(5)]
    at = int(NOW - 600)
    for i in ids[:4]:
        P.approve(c, i, at, via="test", now=NOW - 3600)
    P.approve(c, ids[4], int(NOW - 8 * 3600), via="test", now=NOW - 9 * 3600)   # laptop was asleep
    done = {d["id"]: d for d in P.publish_due(c, NOW)}
    assert sum(d["status"] == "published" for d in done.values()) == config.MAX_POSTS_PER_DAY
    assert done[ids[3]]["status"] == "scheduled" and "Daily limit" in done[ids[3]]["note"]
    assert done[ids[4]]["status"] == "failed" and done[ids[4]]["error"].startswith("missed")
    assert P.publish_due(c, NOW) == [{**P.get(c, ids[3]), "note": done[ids[3]]["note"]}]


def test_failure_is_recorded(env):
    c = env["conn"]
    _connect()
    p = P.create(c, "Hello LinkedIn")
    P.approve(c, p["id"], None, via="test")
    env["fake"].fail = 401
    out = P.publish(c, p["id"])
    assert out["status"] == "failed" and "linkedin_login" in out["error"]
    assert P.cancel(c, p["id"])["status"] == "cancelled"


def test_cli_needs_a_terminal(env, monkeypatch, capsys):
    p = P.create(env["conn"], "Hello")
    monkeypatch.setattr("sys.stdin", io.StringIO(f"{p['id']}\n"))      # not a TTY, as for an agent
    assert cli.main(["approve", str(p["id"])]) == 1
    assert P.get(env["conn"], p["id"])["status"] == "draft"


# ---------- MCP ----------

def _call(tool, args, answer=None):
    async def handler(message, response_type, params, context):
        handler.seen = message
        return answer
    handler.seen = None

    async def run():
        kw = {"elicitation_handler": handler} if answer is not None else {}
        async with Client(mcp_server.mcp, mode="legacy", **kw) as c:
            return (await c.call_tool(tool, args)).data
    return asyncio.run(run()), handler.seen


def test_mcp_flow(env):
    _connect()
    d, _ = _call("draft_linkedin_post", {"text": "Built an email RAG agent with 92% recall. #RAG"})
    assert d["ok"] and d["warnings"][0]["code"] == "unsupported_number"
    pid = d["post_id"]
    out, seen = _call("publish_linkedin_post", {"post_id": pid}, answer=False)
    assert out["status"] == "rejected" and "92% recall" in seen and "WARNING" in seen
    d2, _ = _call("draft_linkedin_post", {"text": "Second post"})
    out, seen = _call("publish_linkedin_post", {"post_id": d2["post_id"], "at": "2099-01-01 09:00"}, answer=True)
    assert out["ok"] is False and "days ahead" in out["error"] and seen is None    # refused before asking
    out, _ = _call("publish_linkedin_post", {"post_id": d2["post_id"]}, answer=True)
    assert out["status"] == "published" and out["url"]
    lst, _ = _call("linkedin_posts", {})
    assert [p["status"] for p in lst["posts"]] == ["published", "rejected"]
    st, _ = _call("linkedin_status", {})
    assert st["can_post"]


def test_mcp_without_sign_in_or_prompt(env):
    d, _ = _call("draft_linkedin_post", {"text": "Hello"})
    out, _ = _call("publish_linkedin_post", {"post_id": d["post_id"]}, answer=True)
    assert out["ok"] is False and "not connected" in out["error"]
    _connect()
    out, _ = _call("publish_linkedin_post", {"post_id": d["post_id"]})          # client cannot ask
    assert out["status"] == "draft" and "app.social.cli approve" in out["error"]
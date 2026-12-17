"""Dashboard API: the local-only guard, every screen's endpoint on the test
corpus, approvals bound to what was shown, and the Hermes helpers."""
import json

import pytest
from starlette.testclient import TestClient

import mcp_server
from app.core import config
from app.services import gmail_client
from app.web import extras as X
from tests.corpus import build
from tests.test_sending import GOOD_SCOPES, SendRecorder

H = {"X-Desk": "1"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    conn, _ = build(tmp_path, embed=False)
    conn.close()
    token = tmp_path / "gmail_token.json"
    token.write_text(json.dumps({"token": "x", "scopes": GOOD_SCOPES}))
    monkeypatch.setattr(config, "DB_FILE", tmp_path / "corpus.db")
    monkeypatch.setattr(config, "TOKEN_FILE", token)
    monkeypatch.setattr(config, "AUDIT_LOG", tmp_path / "audit.jsonl")
    monkeypatch.setattr(config, "LINKEDIN_TOKEN_FILE", tmp_path / "li_token.json")
    monkeypatch.setattr(config, "LINKEDIN_APP_FILE", tmp_path / "li_app.json")
    monkeypatch.setattr(mcp_server, "_embedder_or_none", lambda: None)
    monkeypatch.setattr(X, "HERMES_HOME", tmp_path / "hermes")
    monkeypatch.setattr(X, "HERMES_API_FILE", tmp_path / "hermes_api.json")
    rec = SendRecorder()
    monkeypatch.setattr(gmail_client, "get_gmail", lambda: rec)
    import web_api
    c = TestClient(web_api.create_app(), base_url="http://localhost")
    c.recorder = rec
    c.tmp = tmp_path
    return c


def test_guard(client):
    assert client.get("/api/status").status_code == 403                                # no header
    assert client.get("/api/status", headers={**H, "Origin": "https://evil.example"}).status_code == 403
    assert client.options("/api/status", headers=H).status_code == 403
    evil = TestClient(client.app, base_url="http://attacker.example")
    assert evil.get("/api/status", headers=H).status_code == 403                        # DNS rebinding
    assert client.get("/api/status", headers={**H, "Origin": "http://localhost:5173"}).status_code == 200


def test_overview_screens(client):
    s = client.get("/api/status", headers=H).json()
    assert s["gmail"]["can_send"] and {i["name"] for i in s["items"]} >= {"Gmail", "WhatsApp", "LinkedIn"}
    t = client.get("/api/today", headers=H).json()
    assert "briefing" in t and t["setup"]["steps"][0]["done"] is True and isinstance(t["outbox"], int)
    i = client.get("/api/inbox", headers=H).json()
    assert set(i["counts"]) == {"needs", "waiting", "dates", "reading"}
    th = client.get("/api/thread/t_quant", headers=H).json()
    assert th["messages"] and "dates" in th
    assert client.get("/api/thread/nope", headers=H).status_code == 404


def test_email_approval_is_bound_to_what_was_shown(client):
    d = client.post("/api/drafts", headers=H, json={"body": "Thanks, confirmed.", "reply_to_message_id": "q2"}).json()
    assert d["ok"]
    box = client.get("/api/outbox", headers=H).json()
    e = next(x for x in box["emails"] if x["id"] == d["draft_id"])
    bad = client.post(f"/api/outbox/email/{e['id']}/approve", headers=H, json={"approval_hash": "0" * 16})
    assert bad.status_code == 409 and client.recorder.sent == []
    assert client.post(f"/api/outbox/email/{e['id']}/explode", headers=H, json={}).status_code == 404
    good = client.post(f"/api/outbox/email/{e['id']}/approve", headers=H, json={"approval_hash": e["approval_hash"]}).json()
    assert good["status"] == "sent" and len(client.recorder.sent) == 1
    again = client.post(f"/api/outbox/email/{e['id']}/approve", headers=H, json={"approval_hash": e["approval_hash"]})
    assert again.status_code == 409                                                       # not sent twice
    d2 = client.post("/api/drafts", headers=H, json={"body": "No thanks.", "reply_to_message_id": "q2"}).json()
    assert client.post(f"/api/outbox/email/{d2['draft_id']}/reject", headers=H, json={}).json()["status"] == "rejected"
    assert client.get("/api/outbox", headers=H).json()["recent"][0]["decided_via"] == "dashboard"


def test_post_approval(client, monkeypatch):
    from app.social import linkedin as LI
    from app.social import posts as P
    from app.storage.db import connect
    conn = connect()
    p = P.create(conn, "Hello from the dashboard")
    conn.close()
    box = client.get("/api/outbox", headers=H).json()
    post = box["posts"][0]
    r = client.post(f"/api/outbox/post/{post['id']}/approve", headers=H, json={"approval_hash": post["approval_hash"]})
    assert r.status_code == 400 and "not connected" in r.json()["error"]
    monkeypatch.setattr(LI, "status", lambda now=None: {"can_post": True, "connected": True})
    monkeypatch.setattr(LI, "create_post", lambda text, now=None: "urn:li:share:9")
    r = client.post(f"/api/outbox/post/{p['id']}/approve", headers=H, json={"approval_hash": post["approval_hash"]}).json()
    assert r["status"] == "published" and r["url"].endswith("urn:li:share:9/")


def test_opportunities_search_reads_profile(client):
    o = client.get("/api/opportunities", headers=H).json()
    assert "items" in o and o["ranked"] is False                                         # no profile in the corpus
    s = client.get("/api/search", headers=H, params={"q": "quant internship"}).json()
    assert s["mail"] and "bm25_rank" in json.dumps(s["mail"][0])
    assert client.get("/api/reads", headers=H).json()["groups"] == []
    p = client.get("/api/profile", headers=H).json()
    assert p["profile"]["has_profile"] is False and "style" in p
    assert client.get("/api/deadlines", headers=H).json()["count"] >= 0


def test_hermes_helpers(client, monkeypatch):
    jobs = client.tmp / "hermes" / "cron"
    jobs.mkdir(parents=True)
    (jobs / "jobs.json").write_text(json.dumps({"jobs": [
        {"id": "abc123", "name": "Morning briefing", "schedule": {"display": "30 7 * * *"}, "skills": ["daily-briefing"]},
        {"id": "def456", "name": "LinkedIn publisher", "schedule": "every 15m", "no_agent": True, "paused": True}]}))
    h = client.get("/api/hermes", headers=H).json()
    assert [j["state"] for j in h["routines"]["jobs"]] == ["active", "paused"]
    assert h["routines"]["jobs"][1]["kind"] == "script" and h["routines"]["jobs"][0]["schedule"] == "30 7 * * *"
    assert client.post("/api/hermes/routines/bad id!/run", headers=H).status_code in (400, 404)
    calls = []
    monkeypatch.setattr(X, "_hermes_bin", lambda: "/usr/bin/hermes")
    monkeypatch.setattr(X.subprocess, "run", lambda args, **kw: calls.append(args) or type("P", (), {"returncode": 0, "stdout": "paused", "stderr": ""})())
    assert client.post("/api/hermes/routines/abc123/pause", headers=H).json()["ok"] and calls[0][-2:] == ["pause", "abc123"]
    assert client.post("/api/ask", headers=H, json={"question": "hi"}).json()["ok"] is False   # API server not configured
    tools = [a["tool"] for a in X.activity(20)]
    assert tools[:2] == ["web_ask", "web_routine"] and "question" not in json.dumps(X.activity(20))


def test_waiting_on_them(tmp_path):
    from app.storage.db import connect
    conn = connect(tmp_path / "w.db")
    now = 1_800_000_000
    conn.execute("INSERT INTO messages (id, thread_id, internal_ts, subject, body_clean, body_raw, is_sent, to_addrs, sender, sender_email, synced_at) "
                 "VALUES ('m1','t1',?, 'Eligibility question', 'Could you confirm whether 2nd years can apply?', '', 1, 'hr@x.example', 'me', 'me@x', 0)",
                 (now - 5 * 86400,))
    conn.execute("INSERT INTO messages (id, thread_id, internal_ts, subject, body_clean, body_raw, is_sent, to_addrs, sender, sender_email, synced_at) "
                 "VALUES ('m2','t2',?, 'Thanks', 'Thanks for the update.', '', 1, 'a@x.example', 'me', 'me@x', 0)", (now - 5 * 86400,))
    w = X.waiting_on_them(conn, now=now)
    assert [x["thread_id"] for x in w] == ["t1"] and w[0]["days_waiting"] == 5


def test_w1_routes(client, monkeypatch):
    from app.career import http
    monkeypatch.setattr(http, "OPENER", lambda url, headers: (200, "application/json", b'{"jobs": []}', url))
    r = client.post("/api/watchlist", headers=H, json={"name": "Omega", "url": "https://boards.greenhouse.io/omega"})
    assert r.json()["ats"] == "greenhouse"
    w = client.get("/api/watchlist", headers=H).json()
    assert [x["name"] for x in w["watching"]] == ["Omega"] and "plan" in w
    assert client.post("/api/watchlist/check", headers=H).json()["checked"] == 1
    a = client.get("/api/applications", headers=H).json()
    assert set(a["counts"]) == {"saved", "applied", "shortlisted", "offer", "rejected"} and "today" in a
    assert client.post("/api/applications/nope/stage", headers=H, json={"stage": "applied"}).status_code == 400
    assert client.post("/api/people", headers=H, json={"email": "not-an-email"}).status_code == 400
    assert client.post("/api/people", headers=H, json={"email": "prof@iit.example", "name": "Prof"}).json()["ok"]
    assert any(p["email"] == "prof@iit.example" for p in client.get("/api/people", headers=H).json()["people"])
    s = client.post("/api/answers", headers=H, json={"question": "Why this role?", "answer": "Because it fits my work."})
    aid = s.json()["id"]
    assert client.get("/api/answers", headers=H).json()["answers"][0]["id"] == aid
    assert client.post(f"/api/answers/{aid}/delete", headers=H).json()["ok"]
    assert client.get("/api/research?topic=x", headers=H).status_code == 400


def test_spam_rescue_routes(client, monkeypatch):
    from tests.test_spam_watch import SPAM, FakeGmail
    monkeypatch.setattr(gmail_client, "get_gmail", lambda: FakeGmail(SPAM))
    assert client.get("/api/today", headers=H).json()["spam"]["stale"] is True
    r = client.post("/api/spam/check", headers=H).json()
    assert r["ok"] and r["scanned"] == 5 and r["items"]
    mid = r["items"][0]["message_id"]
    assert client.post(f"/api/spam/{mid}/dismiss", headers=H).json()["ok"]
    assert mid not in {i["message_id"] for i in client.get("/api/spam", headers=H).json()["items"]}
    assert any(a["tool"] == "web_spam_check" and a["by"] == "you" for a in X.activity(20))


def test_cv_vault_routes(client):
    from app.profile import store
    from app.storage.db import connect
    from tests.test_cv_vault import FIN, FIN_X, RES, RES_X
    conn = connect()
    d1 = store.add_document(conn, {"text": FIN, "filename": "f.pdf"})
    store.submit_extraction(conn, d1, FIN_X)
    conn.close()
    v = client.get("/api/cvs", headers=H).json()
    assert v["not_filed"][0]["document_id"] == d1 and any(r["kind"] == "unfiled" for r in v["review"])
    assert client.post("/api/cvs/file", headers=H, json={"document_id": d1}).status_code == 400   # category first
    f = client.post("/api/cvs/file", headers=H, json={"document_id": d1, "category": "finance", "name": "Finance CV"}).json()
    assert f["ok"] and f["cv_vault"]["chunks"]["claim"] >= 3
    conn = connect()
    d2 = store.add_document(conn, {"text": RES, "filename": "r.pdf"})
    store.submit_extraction(conn, d2, RES_X)
    conn.close()
    client.post("/api/cvs/file", headers=H, json={"document_id": d2, "category": "research", "name": "Research CV"})
    v = client.get("/api/cvs", headers=H).json()
    assert [c["name"] for c in v["cvs"]] == ["Finance CV", "Research CV"] and v["graph"]["nodes"]["CV"] == 2
    # without embeddings, the shared dataset and loan count merge the two credit projects; their ROC-AUC differs
    q = next(r for r in v["review"] if r["kind"] == "metric")
    assert client.post(f"/api/cvs/decide/metric/{q['id']}", headers=H, json={"answer": "maybe"}).status_code == 400
    assert client.post(f"/api/cvs/decide/metric/{q['id']}", headers=H, json={"answer": "separate"}).json()["ok"]
    ev = client.get("/api/cvs/evidence?q=Freddie+Mac+loans", headers=H).json()
    assert "Freddie Mac" in ev["results"][0]["quote"] and ev["results"][0]["project_or_role"] == "Mortgage Default Risk Modelling"
    assert client.post(f"/api/cvs/variant/{v['cvs'][1]['variant_id']}", headers=H,
                       json={"use_for": ["research"]}).json()["ok"]

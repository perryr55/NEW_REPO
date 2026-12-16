"""8d-2 matching: four-state eligibility, fit components, ranking, cache, feedback."""
import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastmcp import Client

import mcp_server
from app.core import config
from app.ingestion.parser import parse_message
from app.insights.deadlines import scan_messages
from app.matching import fields as F
from app.matching import normalize as N
from app.matching import service
from app.opportunities.pipeline import process_messages
from app.profile import store
from app.profile.cv_reader import redact
from app.storage import repository as repo
from app.storage.db import connect
from tests.fake_gmail import make_message
from tests.test_profile import CV, EXTRACTION

IST = ZoneInfo("Asia/Kolkata")
POSTED = int(datetime(2026, 12, 1, 10, 0, tzinfo=IST).timestamp())
NOW = int(datetime(2026, 12, 5, 10, 0, tzinfo=IST).timestamp())


def post(mid, subject, body, sender):
    return make_message(mid, f"t_{mid}", subject, body, sender=sender, ts=POSTED)


POSTINGS = [
    post("a", "Quant Research Intern at Alpha Capital",
         "We are hiring a Quant Research Intern at Alpha Capital in Mumbai. "
         "Open to 2027 graduating B.Tech students from CSE, ECE and EE branches with a CGPA of 8.0 or above. "
         "Python and statistics are required. Familiarity with PyTorch is a plus. "
         "The internship runs May-July 2027 for 3 months. Stipend: Rs 80,000 per month. "
         "Applications close on 20 December.", "Alpha Capital Careers <careers@alphacap.example>"),
    post("b", "ML Intern at Beta AI",
         "We are hiring an ML Intern at Beta AI in Bengaluru. Open to pre-final year students. "
         "Python required. Experience with TensorFlow is a plus.", "Beta AI <jobs@betaai.example>"),
    post("c", "Research Intern at Gamma Labs",
         "We are hiring a Research Intern at Gamma Labs. Eligibility: CGPA of 9.0 or above. "
         "Signal processing is required.", "Gamma Labs <hr@gammalabs.example>"),
    post("d", "Data Analyst Intern at Delta Corp",
         "We are hiring a Data Analyst Intern at Delta Corp. Open to M.Tech students only. SQL required.",
         "Delta Corp <talent@deltacorp.example>"),
    post("e", "SDE Intern at Epsilon",
         "We are hiring an SDE Intern at Epsilon in Pune. Java is required. You must have Kubernetes experience.",
         "Epsilon Hiring <hiring@epsilon.example>"),
]


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_FILE", tmp_path / "m.db")
    c = connect()
    doc = store.add_document(c, {"text": redact(CV), "page_starts": [0]})
    store.submit_extraction(c, doc, EXTRACTION)
    store.update_from_user(c, {"branch": "Electrical Engineering", "target_roles": ["quant research", "machine learning"],
                               "locations": ["Mumbai"], "min_stipend_inr_month": 50000, "stipend_is_hard": False,
                               "availability": "May-July 2027"})
    for m in POSTINGS:
        repo.save_parsed(c, parse_message(m))
    c.commit()
    scan_messages(c)
    process_messages(c)
    yield c
    c.close()


def _by_org(results):
    return {r["org"]: r for r in results}


def test_normalisers():
    assert N.canonical_degree("B.Tech")["years"] == 4 and N.canonical_degree("Dual Degree")["class"] == "dual"
    assert F.canonical("Electronics and Electrical Communication Engineering") == ["0714"]
    assert N.window("summer 2027")["start"] == "2027-05"
    assert N.monthly_inr("12 LPA") == 100000 and N.monthly_inr("$4000 per month") is None
    assert N.study_year_now(2027, 4, POSTED) == 4 and N.study_year_phrase("pre-final", 4) == 3


def test_eligibility_states_and_reasons(conn):
    res = _by_org(service.run(conn, now=NOW))
    a = res["Alpha Capital"]["eligibility"]
    assert a["state"] == "eligible"
    states = {c["criterion"]: c["state"] for c in a["criteria"]}
    assert states["graduation batch"] == "pass" and states["field of study"] == "pass" and states["academic score"] == "pass"
    assert states["degree"] == "pass" and states["dates"] == "pass" and states["year of study"] == "not_stated"
    assert res["Beta AI"]["eligibility"]["state"] == "ineligible"          # final year, posting wants pre-final
    assert res["Gamma Labs"]["eligibility"]["state"] == "ineligible"       # CGPA 8.71 < 9.0
    assert res["Delta Corp"]["eligibility"]["state"] == "ineligible"       # M.Tech only
    assert res["Epsilon"]["eligibility"]["state"] == "eligible"            # nothing stated: not a gate


def test_unknown_when_profile_lacks_the_fact(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_FILE", tmp_path / "u.db")
    c = connect()
    doc = store.add_document(c, {"text": redact(CV), "page_starts": [0]})
    partial = {**EXTRACTION, "candidate": {k: v for k, v in EXTRACTION["candidate"].items() if k != "cgpa"}}
    store.submit_extraction(c, doc, partial)
    repo.save_parsed(c, parse_message(POSTINGS[0]))
    c.commit()
    scan_messages(c)
    process_messages(c)
    (r,) = service.run(c, now=NOW)
    e = r["eligibility"]
    assert e["state"] == "needs_verification"
    assert {"Your CGPA, and is it out of 10 or 4?", "When are you available (e.g. May-July 2027)?"} <= set(e["to_verify"])
    c.close()


def test_skill_credit_related_and_hard_gaps(conn):
    res = _by_org(service.run(conn, now=NOW))
    a = res["Alpha Capital"]["skills"]
    matched = {m["skill"]: m for m in a["matched"]}
    assert {"Python", "PyTorch"} <= set(matched) and matched["Python"]["claimable"]
    b = res["Beta AI"]["skills"]
    assert b["related"][0]["skill"] == "TensorFlow" and b["related"][0]["you_have"] == "PyTorch"
    e = res["Epsilon"]
    assert e["skills"]["hard_gaps"] == ["Docker / Kubernetes"]
    assert {m["skill"] for m in e["skills"]["missing_required"]} == {"Java", "Docker / Kubernetes"}
    assert res["Alpha Capital"]["fit"] > e["fit"]
    assert "Artificial intelligence" not in {m["skill"] for m in b["matched"]}   # "Beta AI" is a name, not a skill
    assert e["best_evidence"] == []                                              # nothing relevant to cite


def test_projects_preferences_and_ranking(conn):
    results = service.run(conn, now=NOW)
    a = _by_org(results)["Alpha Capital"]
    assert a["best_evidence"] and "Python" in a["best_evidence"][0]["covers"]
    assert a["preferences"]["parts"] == {"location": 1.0, "stipend": 1.0, "duration": 1.0}
    order = [r["org"] for r in results]
    assert order[0] == "Alpha Capital" and order.index("Epsilon") < order.index("Beta AI")
    assert a["days_left"] == pytest.approx(15.6, abs=0.1)          # 20 Dec, end of day


def test_cache_is_reused_until_the_profile_changes(conn):
    first = service.run(conn, now=NOW)
    stamp = dict(conn.execute("SELECT opportunity_id, computed_at FROM match_cache").fetchall())
    service.run(conn, now=NOW + 3600)
    assert dict(conn.execute("SELECT opportunity_id, computed_at FROM match_cache").fetchall()) == stamp
    store.update_from_user(conn, {"locations": ["Pune"]})
    second = _by_org(service.run(conn, now=NOW + 7200))
    assert second["Alpha Capital"]["preferences"]["parts"]["location"] == 0.0
    assert second["Alpha Capital"]["fit"] < _by_org(first)["Alpha Capital"]["fit"]


def test_feedback_is_validated_and_stored(conn):
    (a,) = [r for r in service.run(conn, now=NOW) if r["org"] == "Alpha Capital"]
    assert not service.feedback(conn, a["opportunity_id"], 7, None, None)["ok"]
    assert not service.feedback(conn, a["opportunity_id"], None, "meh", None)["ok"]
    assert service.feedback(conn, a["opportunity_id"], 4, "interested", "dream role")["ok"]
    row = conn.execute("SELECT rating, label, fit FROM match_feedback").fetchone()
    assert (row[0], row[1], row[2]) == (4, "interested", a["fit"])


def test_mcp_tools(conn, monkeypatch):
    monkeypatch.setattr(mcp_server, "_embedder_or_none", lambda: None)

    async def run():
        async with Client(mcp_server.mcp) as c:
            listed = (await c.call_tool("match_opportunities", {})).data
            assert listed["ok"] and listed["hidden_ineligible"] == 3
            assert [i["org"] for i in listed["items"]] == ["Alpha Capital", "Epsilon"]
            all_items = (await c.call_tool("match_opportunities", {"include_ineligible": True})).data
            assert all_items["count"] == 5
            gamma = next(i for i in all_items["items"] if i["org"] == "Gamma Labs")
            assert "academic score: fail" in gamma["eligibility_reasons"]
            detail = (await c.call_tool("explain_match", {"opportunity_id": listed["items"][0]["opportunity_id"]})).data
            assert detail["ok"] and detail["eligibility"]["criteria"]
            rated = (await c.call_tool("rate_match", {"opportunity_id": detail["opportunity_id"], "rating": 3})).data
            assert rated["ok"]
    asyncio.run(run())
    events = {r[0] for r in conn.execute("SELECT event FROM match_events")}
    assert events == {"shown", "opened"}
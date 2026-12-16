"""Opportunity finder: kinds, digests, fields, entity resolution, status history."""
import asyncio
import json
from datetime import datetime
from zoneinfo import ZoneInfo

from fastmcp import Client

import mcp_server
from app.core import config
from app.ingestion.parser import parse_message
from app.insights.deadlines import scan_messages
from app.opportunities import extract as X
from app.opportunities.pipeline import detail, list_opportunities, process_messages
from app.opportunities.resolve import estimate_u, match, record
from app.opportunities.sources import canonical_url, job_key
from app.storage import repository as repo
from app.storage.db import connect
from tests.fake_gmail import make_message

IST = ZoneInfo("Asia/Kolkata")


def ts(day, hour=10):
    return int(datetime(2026, 12, day, hour, 0, tzinfo=IST).timestamp())


NOW = ts(5)

HR_POST = make_message(
    "hr1", "t_hr", "Quant Research Internship at Alpha Capital",
    "We are hiring summer interns for the Quant Research Internship at Alpha Capital in Mumbai. "
    "Selected candidates receive Rs. 40,000 per month for 2 months. "
    "Open to 2027 and 2028 graduating students with a CGPA of 8.0 or above. "
    "Skills: Python, statistics and machine learning. "
    "Applications close on 20 December. Apply at https://jobs.alphacap.example/apply/42",
    sender="Alpha Capital Careers <careers@alphacap.example>", ts=ts(1))

ALERT = make_message(
    "li1", "t_li", "New jobs matching quantitative research",
    '<p><a href="https://www.linkedin.com/comm/jobs/view/3812345678/?trackingId=abc&refId=x">Quantitative Research Intern</a></p>'
    '<p>Alpha Capital · Mumbai</p>'
    '<p><a href="https://www.linkedin.com/comm/jobs/view/3899990000/?trk=eml">Data Science Intern</a></p>'
    '<p>Flipkart · Bengaluru</p>',
    sender="LinkedIn Job Alerts <jobalerts-noreply@linkedin.com>", ts=ts(2), html=True)

ALERT_AGAIN = make_message(
    "li2", "t_li2", "Jobs you may be interested in",
    '<p><a href="https://www.linkedin.com/comm/jobs/view/3899990000/?trk=other">Data Science Intern</a></p>'
    '<p>Flipkart · Bengaluru</p>'
    '<p><a href="https://www.linkedin.com/comm/jobs/view/3911112222/">Data Science Intern</a></p>'
    '<p>Flipkart · Hyderabad</p>',
    sender="LinkedIn Job Alerts <jobalerts-noreply@linkedin.com>", ts=ts(3), html=True)

CREDITED = make_message("pay", "t_pay", "Stipend credited", "Your internship stipend has been credited to your account.",
                        sender="Accounts <accounts@oldco.example>", ts=ts(3))

CLOSED = make_message("cl", "t_hr", "Re: Quant Research Internship at Alpha Capital",
                      "Applications are now closed for this internship. Thank you for your interest.",
                      sender="Alpha Capital Careers <careers@alphacap.example>", ts=ts(4))


def _db(tmp_path, msgs):
    conn = connect(tmp_path / "o.db")
    for m in msgs:
        repo.save_parsed(conn, parse_message(m))
    conn.commit()
    scan_messages(conn)
    return conn


# ---------- building blocks ----------

def test_message_kinds_beyond_keywords():
    assert X.message_kind("We are hiring ML interns.") == "posting"
    assert X.message_kind("Your previous internship stipend has been credited.") == "not_opportunity"
    assert X.message_kind("Applications will no longer be accepted.") == "closed"
    assert X.message_kind("You have been shortlisted for an interview.") == "shortlisted"
    assert X.message_kind("Professor Rao invites undergraduate researchers to apply to join her lab.") == "posting"
    assert X.message_kind("Thank you for applying to Beta Labs.") == "applied"


def test_conditional_stipends_keep_their_qualifier():
    found = X.stipends("Undergraduate interns receive ₹25,000 per month, while postgraduate interns receive ₹40,000 per month.")
    assert [(s["text"], s["applies_to"]) for s in found] == [("₹25,000 per month", "undergraduate"),
                                                              ("₹40,000 per month", "postgraduate")]


def test_eligibility_duration_location_skills():
    text = HR_POST["payload"]["parts"][0]["body"]["data"]
    body = parse_message(HR_POST)["message"]["body_clean"]
    e = X.eligibility(body)
    assert e["graduation_years"] == [2027, 2028] and e["min_cgpa"] == {"value": 8.0, "scale": 10.0}
    assert X.duration(body)["text"] == "2 months"
    assert X.location(body)["cities"] == ["mumbai"]
    assert {"python", "statistics", "machine_learning"} <= set(X.skills(body))
    req = {r["skill_id"]: r["strength"] for r in X.requirements(
        "Python and SQL are required. Familiarity with PyTorch is a plus. You will build dashboards in Excel.")}
    assert req == {"python": "required", "sql": "required", "pytorch": "desirable", "excel": "mentioned",
                   "data_visualization": "mentioned"}
    assert text  # body was base64 in the fake message

def test_job_keys_and_canonical_urls():
    assert job_key("https://www.linkedin.com/comm/jobs/view/3812345678/?trackingId=abc") == "linkedin:3812345678"
    assert job_key("https://example.com/careers") is None
    assert canonical_url("https://X.example/a/?utm_source=mail&id=7&trk=1") == "https://x.example/a?id=7"


def test_resolution_same_role_from_three_sources_and_not_across_firms():
    recs = [record({"title": "Quantitative Research Intern", "org": "JPMorgan Chase", "location": {"cities": ["mumbai"]}}),
            record({"title": "Quant Research Internship", "org": "JP Morgan", "location": {"cities": ["mumbai"]}}),
            record({"title": "Quantitative Research – Summer Intern", "org": "J.P. Morgan & Co.",
                    "location": {"cities": ["mumbai"]}}),
            record({"title": "Quantitative Research Intern", "org": "Goldman Sachs", "location": {"cities": ["mumbai"]}}),
            record({"title": "Quantitative Research Intern", "org": "JP Morgan", "location": {"cities": ["bengaluru"]}})]
    # u is estimated from postings known to be distinct, as in the pipeline
    distinct = [record({"title": t, "org": o, "location": {"cities": [c]}}) for t, o, c in [
        ("Software Engineering Intern", "Google", "bengaluru"), ("Data Science Intern", "Flipkart", "bengaluru"),
        ("Quantitative Research Intern", "Goldman Sachs", "mumbai"), ("Product Intern", "Zomato", "gurugram"),
        ("Research Intern", "Microsoft Research", "bengaluru"), ("Analyst Intern", "Barclays", "pune")]]
    u = estimate_u(distinct)
    assert match(recs[0], recs[1], u)["decision"] == "merge"
    assert match(recs[0], recs[2], u)["decision"] == "merge"
    assert match(recs[0], recs[3], u)["decision"] == "distinct"          # another firm
    assert match(recs[1], recs[4], u)["decision"] != "merge"             # same firm, another city: not automatic


def test_job_ids_are_hard_evidence():
    a = record({"title": "Data Science Intern", "org": "Flipkart", "job_key": "linkedin:1"})
    b = record({"title": "Data Science Intern", "org": "Flipkart", "job_key": "linkedin:2"})
    c = record({"title": "DS Intern", "org": "Flipkart", "job_key": "linkedin:1"})
    u = estimate_u([a, b, c])
    assert match(a, b, u)["decision"] == "distinct" and match(a, c, u)["probability"] == 1.0


# ---------- pipeline ----------

def test_pipeline_merges_sources_and_splits_digests(tmp_path):
    conn = _db(tmp_path, [HR_POST, ALERT, ALERT_AGAIN, CREDITED])
    stats = process_messages(conn)
    opps = list_opportunities(conn, status=None, now=NOW)
    titles = sorted((o["org"], o["title"]) for o in opps)
    assert stats["merged"] >= 2                                     # LinkedIn copy of the HR role + repeated alert
    alpha = [o for o in opps if (o["org"] or "").startswith("Alpha")]
    assert len(alpha) == 1 and set(alpha[0]["sources"]) == {"email", "linkedin"}
    assert alpha[0]["deadline"].startswith("2026-12-20") and alpha[0]["duration"] == "2 months"
    flipkart = [o for o in opps if o["org"] == "Flipkart"]
    assert len(flipkart) == 2                                       # Bengaluru and Hyderabad are different postings
    assert not any("oldco" in (o["org"] or "").lower() for o in opps), titles   # stipend credited is not a posting


def test_closed_update_changes_status_and_keeps_history(tmp_path):
    conn = _db(tmp_path, [HR_POST, CLOSED])
    process_messages(conn)
    (opp,) = list_opportunities(conn, status=None, now=NOW)
    assert opp["status"] == "closed"
    d = detail(conn, opp["opportunity_id"])
    assert [e["event"] for e in d["history"]] == ["SEEN", "CLOSED"]
    assert list_opportunities(conn, status="open", now=NOW) == []


def test_application_detected_from_confirmation_and_from_sent_mail(tmp_path):
    post = make_message("b1", "t_b", "Software Engineering Intern at Beta Labs",
                        "We are hiring a Software Engineering Intern at Beta Labs in Pune. Apply by 30 December.",
                        sender="Beta Labs Careers <careers@betalabs.example>", ts=ts(1))
    thanks = make_message("b2", "t_b2", "Your application", "Thank you for applying to Beta Labs.",
                          sender="Beta Labs Careers <careers@betalabs.example>", ts=ts(3))
    conn = _db(tmp_path, [post, thanks])
    process_messages(conn)
    assert list_opportunities(conn, status=None, now=NOW)[0]["application_status"] == "applied"

    (tmp_path / "second").mkdir()
    conn2 = _db(tmp_path / "second", [HR_POST])
    repo.save_parsed(conn2, parse_message(make_message(
        "s1", "t_s1", "Application for Quant Research Internship", "Please find my CV attached.",
        sender="Me <me@example.com>", ts=ts(2), labels=("SENT",), to="careers@alphacap.example")))
    process_messages(conn2)
    alpha = [o for o in list_opportunities(conn2, status=None, now=NOW) if (o["org"] or "").startswith("Alpha")][0]
    assert alpha["application_status"] == "applied"
    assert "inferred from sent mail" in json.dumps(detail(conn2, alpha["opportunity_id"])["history"])


def test_forwarded_posting_uses_original_sender(tmp_path):
    fwd = ("---------- Forwarded message ---------\nFrom: Gamma Quant <talent@gammaq.example>\n"
           "Date: Tue, 1 Dec 2026 at 09:00\nSubject: Research Internship\n\n"
           "We are hiring a Research Intern. Applications close on 15 December.")
    conn = _db(tmp_path, [make_message("f1", "t_f1", "Fwd: Research Internship", fwd,
                                       sender="Swastika <me.main@example.com>", ts=ts(3))])
    process_messages(conn)
    (opp,) = list_opportunities(conn, status=None, now=NOW)
    assert opp["org"] == "gammaq" and opp["deadline"].startswith("2026-12-15")


def test_processing_is_idempotent(tmp_path):
    conn = _db(tmp_path, [HR_POST, ALERT])
    process_messages(conn)
    before = conn.execute("SELECT COUNT(*) FROM opportunities").fetchone()[0]
    assert process_messages(conn)["messages"] == 0
    assert conn.execute("SELECT COUNT(*) FROM opportunities").fetchone()[0] == before


def test_mcp_opportunity_tools(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_FILE", tmp_path / "o.db")
    conn = _db(tmp_path, [HR_POST, ALERT])
    process_messages(conn)
    conn.close()

    async def run():
        async with Client(mcp_server.mcp) as c:
            names = {t.name for t in await c.list_tools()}
            assert {"find_opportunities", "opportunity_detail"} <= names
            r = (await c.call_tool("find_opportunities", {"status": "all", "query": "alpha"})).data
            assert r["count"] == 1
            d = (await c.call_tool("opportunity_detail", {"opportunity_id": r["items"][0]["opportunity_id"]})).data
            assert len(d["mentions"]) == 2
    asyncio.run(run())
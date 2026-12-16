"""Matching beyond engineering: commerce, B.Sc, arts graduates who work, and
fields the lists do not know. Fields of study (ISCED-F), UGC degree names,
percentages and backlogs, professional qualifications, career stage, and the
evidence component (articleship, society roles, competitions)."""
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pytest

from app.core import config
from app.ingestion.parser import parse_message
from app.insights.deadlines import scan_messages
from app.matching import fields as F
from app.matching import normalize as N
from app.matching import qualifications as Q
from app.matching import service
from app.opportunities import extract as X
from app.opportunities.pipeline import process_messages
from app.profile import store
from app.profile.cv_reader import redact
from app.skills import esco, taxonomy
from app.storage import repository as repo
from app.storage.db import connect
from tests.esco_fixture import write
from tests.fake_gmail import make_message

IST = ZoneInfo("Asia/Kolkata")
POSTED = int(datetime(2026, 12, 1, 10, 0, tzinfo=IST).timestamp())
NOW = int(datetime(2026, 12, 5, 10, 0, tzinfo=IST).timestamp())


def post(mid, subject, body, sender):
    return make_message(mid, f"t_{mid}", subject, body, sender=sender, ts=POSTED)


POSTINGS = [
    post("k", "Audit Intern at Kappa Assurance",
         "We are hiring an Audit Intern at Kappa Assurance in Mumbai. Open to B.Com, BBA and BMS students with 60% "
         "throughout and no active backlogs. CA Inter cleared candidates preferred. Excel and financial modelling "
         "are required. Stipend: Rs 20,000 per month.", "Kappa Careers <careers@kappa.example>"),
    post("l", "Data Analyst Intern at Lambda Insights",
         "We are hiring a Data Analyst Intern at Lambda Insights. Eligibility: B.Sc in Statistics or Mathematics, "
         "2nd or 3rd year students. Python and statistics are required.", "Lambda <jobs@lambda.example>"),
    post("m", "Policy Research Associate at Mu Foundation",
         "We are hiring a Policy Research Associate at Mu Foundation in Delhi. Graduates from any discipline can apply; "
         "2025 or earlier pass-outs. Minimum 2 years of work experience.", "Mu Foundation <hr@mu.example>"),
    post("n", "Equity Research Intern at Nu Capital",
         "We are hiring an Equity Research Intern at Nu Capital. Open to students pursuing a degree in Economics, "
         "Finance or Commerce. CFA Level I candidates or CA Inter cleared candidates are eligible. "
         "Financial modelling is required.", "Nu Capital <talent@nucap.example>"),
]

CV = """Riya Sharma
riya.sharma@example.com
EDUCATION
B.Com (Hons) in Accounting and Finance, Example College of Commerce, 2024-2027
Aggregate: 78% | Class XII: 91% | Class X: 88%
CERTIFICATIONS
CA Intermediate (cleared, both groups)
SKILLS
Microsoft Excel, financial modelling, Tally
EXPERIENCE
Articled Assistant
Mehta and Co. Chartered Accountants, Jan 2025 - Jun 2025
Assisted in statutory audit of 3 manufacturing clients and built financial models for loan appraisal.
POSITIONS OF RESPONSIBILITY
Finance Head
College Commerce Society, 2025
Managed a budget of Rs 2 lakh for the annual fest.
ACHIEVEMENTS
Winner, National Case Competition 2025 on market research for a D2C brand.
"""

EXTRACTION = {
    "candidate": {
        "name": {"value": "Riya Sharma", "evidence": "Riya Sharma"},
        "email": {"value": "riya.sharma@example.com", "evidence": "riya.sharma@example.com"},
        "degree": {"value": "B.Com (Hons)", "evidence": "B.Com (Hons) in Accounting and Finance"},
        "major": {"value": "Accounting and Finance", "evidence": "B.Com (Hons) in Accounting and Finance"},
        "graduation_year": {"value": 2027, "evidence": "2024-2027"},
        "percentage": {"value": 78, "evidence": "Aggregate: 78%"},
        "class12_percent": {"value": 91, "evidence": "Class XII: 91%"},
        "class10_percent": {"value": 88, "evidence": "Class X: 88%"},
        "status": {"value": "alumna", "evidence": "2024-2027"},
    },
    "skills": [{"name": "financial modelling", "evidence": "built financial models for loan appraisal",
                "used_in": "Mehta and Co. Chartered Accountants"}],
    "experience": [
        {"org": "Mehta and Co. Chartered Accountants", "role": "Articled Assistant", "kind": "articleship",
         "period": "Jan 2025 - Jun 2025", "evidence": "Assisted in statutory audit",
         "highlights": ["Assisted in statutory audit of 3 manufacturing clients"]},
        {"org": "College Commerce Society", "role": "Finance Head", "kind": "position",
         "highlights": ["Managed a budget of Rs 2 lakh for the annual fest"], "evidence": "Managed a budget"},
    ],
    "achievements": [{"text": "Winner, National Case Competition 2025",
                      "evidence": "Winner, National Case Competition 2025 on market research for a D2C brand"}],
    "qualifications": [{"text": "CA Intermediate (cleared, both groups)", "evidence": "CA Intermediate (cleared, both groups)"},
                       {"text": "Advanced Tally course", "evidence": "Tally"}],
}


class FieldEmbedder:
    """Stand-in for bge-m3: 'story/narrative' texts point the same way as literature."""
    model = "field-stub"

    def embed(self, texts):
        out = []
        for t in texts:
            v = np.random.default_rng(abs(hash(t)) % 2**32).normal(size=16) * 0.05
            if any(k in t.lower() for k in ("narrative", "literature")):
                v[0] += 1.0
            out.append(v / np.linalg.norm(v))
        return np.array(out, dtype=np.float32)


def _db(tmp_path, monkeypatch, name):
    monkeypatch.setattr(config, "DB_FILE", tmp_path / f"{name}.db")
    write(tmp_path / "esco")
    c = connect()
    esco.clear_caches()
    taxonomy.clear()
    esco.import_csv(c, tmp_path / "esco")
    return c


def _with_postings(c):
    for m in POSTINGS:
        repo.save_parsed(c, parse_message(m))
    c.commit()
    scan_messages(c)
    process_messages(c)


@pytest.fixture
def commerce(tmp_path, monkeypatch):
    c = _db(tmp_path, monkeypatch, "com")
    doc = store.add_document(c, {"text": redact(CV), "page_starts": [0]})
    store.submit_extraction(c, doc, EXTRACTION)
    store.update_from_user(c, {"programme_years": 3, "active_backlogs": 0, "target_roles": ["audit", "equity research"]})
    _with_postings(c)
    yield c
    esco.clear_caches()
    taxonomy.clear()
    c.close()


def _user_profile(tmp_path, monkeypatch, name, facts):
    c = _db(tmp_path, monkeypatch, name)
    r = store.update_from_user(c, facts)
    assert r["ok"], r["errors"]
    _with_postings(c)
    return c


def _by_org(results):
    return {r["org"]: r for r in results}


def _states(res):
    return {c["criterion"]: c["state"] for c in res["eligibility"]["criteria"]}


# ---------- vocabularies ----------

def test_fields_degrees_and_qualifications_vocabularies():
    assert F.canonical("Accounting and Finance") == ["0411", "0412"] and F.canonical("E&ECE") == ["0714"]
    assert F.covers(["041"], ["0411"]) == "pass" and F.covers(["0411"], ["041"]) == "unknown"
    assert F.covers(["07", "061"], ["0613"]) == "pass" and F.covers(["0311"], ["0312"]) == "fail"
    assert F.fields_in("Open to Commerce graduates") == (["041"], False)
    assert F.fields_in("Students from any discipline") == ([], True)
    assert F.fields_in("Strong finance knowledge is a plus") == ([], False)     # no eligibility context
    assert F.fields_in("Candidates with strong statistics knowledge are preferred.") == ([], False)   # a skill
    assert F.fields_in("Students with experience in marketing can apply.") == ([], False)
    assert N.degrees_in("Open to B.Com (Hons), BBA and BMS students") == ["bcom", "bba", "bms"]
    assert N.degrees_in("Apply by March. BE students only") == ["btech"]        # "March" is not M.Arch
    assert N.degree_meets(N.degree_info("integrated_mba"), ["mba"]) and not N.degree_meets(N.degree_info("bba"), ["bcom"])
    assert N.canonical_degree("B.Com")["years"] is None                           # 3 or 4 years under NEP: ask
    assert Q.parse("cfa level ii candidate") == {"qid": "cfa", "stage": "level 2", "status": "pursuing",
                                                 "raw": "cfa level ii candidate"}
    have = [{"qid": "cfa", "stage": "level 2", "status": "pursuing"}]
    assert Q.meets(have, {"qid": "cfa", "stage": "level 1", "need": "cleared"}) == "pass"   # at L2 means L1 cleared
    assert Q.meets([{"qid": "ca", "stage": "foundation", "status": "cleared"}],
                   {"qid": "ca", "stage": "intermediate", "need": "pursuing"}) == "fail"
    assert Q.meets([{"qid": "ca", "stage": "intermediate", "status": None}],
                   {"qid": "ca", "stage": "intermediate", "need": "cleared"}) == "unknown"
    assert X.qualifications("Our office is in San Jose, CA. We need Excel.") == []


def test_posting_extraction_for_commerce_and_graduate_roles():
    e = X.eligibility("Open to B.Com, BBA and BMS students with 60% throughout and no active backlogs.")
    assert {m["scope"] for m in e["marks"]} == {"10th", "12th", "graduation"} and e["max_backlogs"] == 0
    e = X.eligibility("Students in their 6th semester with CGPA 7/10 or 70% in graduation; minimum 75% in 12th.")
    assert e["study_years"] == ["sem6"] and e["min_cgpa"] == {"value": 7.0, "scale": 10.0}
    assert {(m["scope"], m["min_percent"]) for m in e["marks"]} == {("graduation", 70.0), ("12th", 75.0)}
    e = X.eligibility("Graduates from any discipline can apply; 2025 or earlier pass-outs. Minimum 2 years of work experience.")
    assert e["all_fields"] and e["graduation_rule"] == "or_earlier" and e["career"] == "graduate"
    assert e["min_experience_years"] == 2.0


# ---------- CV side ----------

def test_cv_facts_for_a_commerce_profile(commerce):
    facts = {(f["entity_type"], f["field"]): f for f in store.facts(commerce) if f["active"]}
    assert facts[("candidate", "field_of_study")]["value"] == "Accounting and Finance"       # "major" alias
    assert facts[("candidate", "percentage")]["status"] == "source_matched"
    assert facts[("candidate", "status")]["status"] == "unverified"                         # not a known status
    q = [f for f in store.facts(commerce) if f["entity_type"] == "qualification"]
    assert {(f["entity_key"], f["status"]) for f in q} == {("ca", "source_matched"), ("Advanced Tally course", "unverified")}
    kinds = {f["entity_key"]: f["value"] for f in store.facts(commerce) if f["field"] == "kind"}
    assert kinds == {"Mehta and Co. Chartered Accountants": "articleship", "College Commerce Society": "position"}
    soc = [f for f in store.facts(commerce) if f["entity_key"] == "College Commerce Society" and f["field"] == "highlight"]
    assert soc[0]["status"] == "source_matched"            # region found under POSITIONS OF RESPONSIBILITY
    assert store.view(commerce)["qualifications"][0]["stage"] == "intermediate"


# ---------- matching ----------

def test_commerce_student(commerce):
    res = _by_org(service.run(commerce, now=NOW))
    k = res["Kappa Assurance"]
    assert k["eligibility"]["state"] == "eligible", k["eligibility"]["criteria"]
    st = _states(k)
    assert st["10th marks"] == st["12th marks"] == st["academic score"] == st["backlogs"] == st["degree"] == "pass"
    quals = [m for m in k["skills"]["matched"] if m.get("kind") == "qualification"]
    assert quals and "Intermediate" in quals[0]["skill"]                         # "preferred" counts in fit
    assert k["best_evidence"][0]["kind"] == "articleship"
    n = res["Nu Capital"]
    assert n["eligibility"]["state"] == "eligible", n["eligibility"]["criteria"]
    assert _states(n)["field of study"] == "pass" and _states(n)["professional qualification"] == "pass"
    assert res["Lambda Insights"]["eligibility"]["state"] == "ineligible"        # B.Sc only
    m = res["Mu Foundation"]
    assert _states(m)["graduation batch"] == "fail" and _states(m)["current student or graduate"] == "fail"
    assert _states(m)["work experience"] == "unknown"


def test_bsc_student(tmp_path, monkeypatch):
    c = _user_profile(tmp_path, monkeypatch, "bsc", {"degree": "B.Sc", "field_of_study": "Statistics",
                                                     "graduation_year": 2028, "programme_years": 3})
    res = _by_org(service.run(c, now=NOW))
    lam = res["Lambda Insights"]
    assert lam["eligibility"]["state"] == "eligible" and _states(lam)["year of study"] == "pass"
    assert res["Kappa Assurance"]["eligibility"]["state"] == "ineligible"
    nu = res["Nu Capital"]
    assert _states(nu)["field of study"] == "fail" and _states(nu)["professional qualification"] == "unknown"
    c.close()


def test_working_graduate_and_qualifications_said_none(tmp_path, monkeypatch):
    c = _user_profile(tmp_path, monkeypatch, "ba", {"degree": "BA", "field_of_study": "Political Science",
                                                    "graduation_year": 2023, "status": "working",
                                                    "work_experience_years": 3, "qualifications": "none"})
    res = _by_org(service.run(c, now=NOW))
    mu = res["Mu Foundation"]
    assert mu["eligibility"]["state"] == "eligible", mu["eligibility"]["criteria"]
    assert _states(res["Nu Capital"])["professional qualification"] == "fail"
    assert not store.update_from_user(c, {"status": "retired"})["ok"]
    assert not store.update_from_user(c, {"qualifications": ["Grand Master of Chess"]})["ok"]
    c.close()


def test_unrecognised_field_is_unknown_with_a_suggestion(tmp_path, monkeypatch):
    c = _user_profile(tmp_path, monkeypatch, "lib", {"degree": "BA", "field_of_study": "Narrative Craft",
                                                     "graduation_year": 2027, "programme_years": 4})
    (nu,) = [r for r in service.run(c, embedder=FieldEmbedder(), now=NOW) if r["org"] == "Nu Capital"]
    crit = next(x for x in nu["eligibility"]["criteria"] if x["criterion"] == "field of study")
    assert crit["state"] == "unknown" and "Literature and linguistics" in crit["question"]
    c.close()


def test_profile_questions_are_not_engineering_only(tmp_path, monkeypatch):
    c = _db(tmp_path, monkeypatch, "q")
    store.update_from_user(c, {"degree": "B.Com"})
    qs = {q["field"]: q["question"] for q in store.view(c)["questions"]}
    assert "programme_years" in qs and "B.Com" in qs.get("degree", "B.Com")
    assert "field_of_study" in qs and "Accounting" in qs["field_of_study"]
    c.close()
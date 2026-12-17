"""Several CVs: categories, contextual chunks, multi-view vectors, cross-CV entity
resolution, version changes, conflicts, the knowledge graph, evidence search and
CV recommendation. Fields other than engineering are covered on purpose."""
import json
import time

import pytest

from app.candidate import categories, changes, chunking, graph, pipeline, recommend, resolve, retrieval, vault, views
from app.profile import store
from app.storage.db import connect
from tests.corpus import FakeEmbedder

FIN = """Asha Verma
asha.verma@example.com
EDUCATION
B.Com (Hons), Shri Ram College of Commerce, 2022-2025
PROJECTS
Mortgage Default Risk Modelling
Built a default prediction model on 545,000 Freddie Mac loans; achieved ROC-AUC of 0.82 with Platt scaling calibration.
Options Volatility Surface
Fitted an implied volatility surface for NIFTY options using the SVI parameterisation.
EXPERIENCE
Equity Research Intern
Alpha Capital, May 2025 - July 2025
Prepared DCF valuation models for 6 mid-cap companies and presented buy ratings to the desk.
SKILLS
Tools: Excel, Python, Bloomberg; familiar with SQL
"""
FIN_X = {
 "candidate": {"name": {"value": "Asha Verma", "evidence": "Asha Verma"}},
 "projects": [
  {"name": "Mortgage Default Risk Modelling", "description": "Default model on Freddie Mac loans.",
   "evidence": "Built a default prediction model on 545,000 Freddie Mac loans", "outcomes": ["achieved ROC-AUC of 0.82 with Platt scaling calibration"]},
  {"name": "Options Volatility Surface", "description": "Implied volatility surface.",
   "evidence": "Fitted an implied volatility surface for NIFTY options"}],
 "experience": [{"org": "Alpha Capital", "role": "Equity Research Intern", "period": "May 2025 - July 2025",
   "highlights": ["Prepared DCF valuation models for 6 mid-cap companies"], "evidence": "Prepared DCF valuation models for 6 mid-cap companies", "kind": "internship"}],
}
RES = """Asha Verma
asha.verma@example.com
RESEARCH INTERESTS
Probability calibration and reliable machine learning for credit risk.
PROJECTS
Imbalanced Credit Default Classification
Studied class imbalance on 545,000 Freddie Mac loans; calibrated probabilities with Platt scaling and reached ROC-AUC of 0.87.
Retrieval-Augmented Course Assistant
Built a retrieval-augmented generation assistant over course notes using BM25 and dense retrieval.
EXPERIENCE
Research Intern
Example Signal Lab, May 2024 - July 2024
Implemented a Kalman filter for sensor fusion in Python, reducing error by 23%.
"""
RES_X = {
 "candidate": {"name": {"value": "Asha Verma", "evidence": "Asha Verma"}},
 "projects": [
  {"name": "Imbalanced Credit Default Classification", "description": "Class imbalance study.",
   "evidence": "Studied class imbalance on 545,000 Freddie Mac loans", "outcomes": ["reached ROC-AUC of 0.87"]},
  {"name": "Retrieval-Augmented Course Assistant", "description": "RAG assistant.",
   "evidence": "Built a retrieval-augmented generation assistant over course notes"}],
 "experience": [{"org": "Example Signal Lab", "role": "Research Intern", "period": "May 2024 - July 2024",
   "highlights": ["Implemented a Kalman filter for sensor fusion in Python, reducing error by 23%"],
   "evidence": "Implemented a Kalman filter for sensor fusion in Python", "kind": "research"}],
}
FIN2 = FIN.replace("""Options Volatility Surface
Fitted an implied volatility surface for NIFTY options using the SVI parameterisation.
""", """Retail Credit Card Churn Study
Segmented 12,000 card holders by spending patterns and wrote a retention memo for the product team.
""").replace("6 mid-cap", "8 mid-cap").replace("familiar with SQL", "advanced SQL")
FIN2_X = {
 "candidate": {"name": {"value": "Asha Verma", "evidence": "Asha Verma"}},
 "projects": [FIN_X["projects"][0],
  {"name": "Retail Credit Card Churn Study", "description": "Churn segmentation.", "evidence": "Segmented 12,000 card holders by spending patterns"}],
 "experience": [{"org": "Alpha Capital", "role": "Equity Research Intern", "period": "May 2025 - July 2025",
   "highlights": ["Prepared DCF valuation models for 8 mid-cap companies"], "evidence": "Prepared DCF valuation models for 8 mid-cap companies", "kind": "internship"}],
}
MKT = """Riya Sen
riya.sen@example.com
EDUCATION
BA (Hons) English, Jadavpur University, 2021-2024
EXPERIENCE
Social Media Intern
Bloom Cosmetics, Jan 2024 - Apr 2024
Led an Instagram campaign for a festive launch that grew followers by 35%.
Drafted weekly newsletters for 40,000 subscribers and ran A/B tests on subject lines.
POSITIONS OF RESPONSIBILITY
Head of Publicity, Literary Society
Organised a three-day literature festival with 1,200 attendees.
"""


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "vault.db")
    yield c
    c.close()


E = FakeEmbedder()


def _add(conn, text, name, extraction, **filing):
    d = store.add_document(conn, {"text": text, "filename": name})
    vault.file(conn, d, **filing)
    assert store.submit_extraction(conn, d, extraction, embedder=E)["ok"]
    return d, pipeline.refresh(conn, d, E)


def _two(conn):
    d1, _ = _add(conn, FIN, "Asha_Finance_CV.pdf", FIN_X, category="finance", new_name="Finance CV")
    d2, rep = _add(conn, RES, "Asha_Research_CV.pdf", RES_X, category="research", new_name="Research CV",
                   use_for=["research", "outreach"])
    return d1, d2, rep


def _merge_credit_projects(conn):
    pair = next(i for i in pipeline.review(conn) if i["kind"] == "same_project" and "Mortgage" in i["question"])
    resolve.decide(conn, pair["id"], True)
    pipeline.after_decision(conn, E)


def test_categories_cover_any_field_and_the_user_chooses():
    keys = {c["category"] for c in categories.menu()}
    assert {"law", "health", "design", "marketing", "education", "core_engineering", "research", "other"} <= keys
    assert categories.suggest(MKT)[0]["category"] == "marketing"
    assert categories.suggest(FIN)[0]["category"] == "finance"


def test_filing_needs_a_category_and_names_are_unique(conn):
    d = store.add_document(conn, {"text": FIN, "filename": "x.pdf"})
    with pytest.raises(vault.VaultError, match="category"):
        vault.file(conn, d)
    vault.file(conn, d, category="other", new_name="Policy CV", custom_label="Public policy fellowships")
    assert vault.label(conn, d) == "Policy CV v1 (Public policy fellowships)"
    d2 = store.add_document(conn, {"text": RES, "filename": "y.pdf"})
    with pytest.raises(vault.VaultError, match="already a CV called"):
        vault.file(conn, d2, category="research", new_name="policy cv")


def test_contextual_chunks_for_a_non_engineering_cv(conn):
    facts = [{"entity_type": "experience", "entity_key": "Bloom Cosmetics", "field": "role", "value": "Social Media Intern"},
             {"entity_type": "experience", "entity_key": "Bloom Cosmetics", "field": "period", "value": "Jan 2024 - Apr 2024"}]
    rows = chunking.build({"id": 9, "text": MKT}, facts, "Marketing CV (Marketing and communications)")
    claims = {r["original_text"]: r for r in rows if r["level"] == "claim"}
    led = claims["Led an Instagram campaign for a festive launch that grew followers by 35%."]
    assert led["claim_kind"] == "outcome" and led["entity_key"] == "Bloom Cosmetics" and "35%" in led["numbers"]
    assert "Role: Bloom Cosmetics (Social Media Intern" in led["context_text"] and "Section: EXPERIENCE" in led["context_text"]
    assert claims["Drafted weekly newsletters for 40,000 subscribers and ran A/B tests on subject lines."]["claim_kind"] == "method"
    assert claims["Organised a three-day literature festival with 1,200 attendees."]["claim_kind"] == "responsibility"
    assert not any("@" in t for t in claims)                       # contact lines are not claims
    for r in rows:                                                  # every claim is the CV's exact words
        if r["level"] == "claim":
            assert MKT[r["span_start"]:r["span_end"]].strip() == r["original_text"]


def test_two_cvs_one_project_resolution_and_metric_conflict(conn):
    d1, d2, rep = _two(conn)
    assert rep["resolution"]["new"] >= 2
    qs = [i for i in pipeline.review(conn) if i["kind"] == "same_project"]
    assert len(qs) == 1 and "Imbalanced Credit Default Classification" in qs[0]["question"]
    assert resolve.review_pairs(conn)[0]["shared"]                  # shows why: shared datasets / skills
    lab = [r for r in conn.execute("SELECT * FROM cand_pairs WHERE entity_key='Example Signal Lab'")]
    assert all(r["verdict"] == "different" for r in lab)            # different organisation and dates
    _merge_credit_projects(conn)
    names = [p["name"] for p in store.view(conn)["projects"]]
    assert sum(n in ("Mortgage Default Risk Modelling", "Imbalanced Credit Default Classification") for n in names) == 1
    conflict = next(i for i in pipeline.review(conn) if i["kind"] == "metric")
    assert "0.82" in conflict["question"] and "0.87" in conflict["question"]
    held = conn.execute("SELECT COUNT(*) FROM profile_facts WHERE status='conflicting' AND active=1").fetchone()[0]
    assert held >= 2                                                # neither value is used until the user says
    d = conflict["detail"]["detail"]
    keep = "a" if d["a"] == "0.87" else "b"
    changes.decide_conflict(conn, conflict["id"], "correction", keep)
    vals = [json.loads(r[0]) for r in conn.execute("SELECT value FROM profile_facts WHERE active=1 AND field='outcome'")]
    assert any("0.87" in v for v in vals) and not any("0.82" in v for v in vals)


def test_new_version_diff_reuse_omission_and_rollback(conn):
    d1, d2, _ = _two(conn)
    d3 = store.add_document(conn, {"text": FIN2, "filename": "Asha_Finance_CV.pdf"})
    sug = vault.lineage_suggestions(conn, d3)[0]
    assert sug["name"] == "Finance CV" and sug["likely_update"]
    vault.file(conn, d3, variant_id=sug["variant_id"])
    store.submit_extraction(conn, d3, FIN2_X, embedder=E)
    rep = pipeline.refresh(conn, d3, E)
    assert rep["embeddings"]["reused"] >= 2                         # unchanged bullets are not embedded again
    ch = rep["changes"]
    assert [m["numbers_added"] for m in ch["modified"] if "DCF" in m["after"]] == [["8"]]
    assert any("12,000 card holders" in a for a in ch["added"])
    assert [e["name"] for e in ch["removed_entities"]] == ["Options Volatility Surface"]
    names = lambda: {p["name"] for p in store.view(conn)["projects"]}  # noqa: E731
    assert "Options Volatility Surface" in names()                  # left out is not withdrawn
    left = next(i for i in pipeline.review(conn) if i["kind"] == "left_out")
    assert "still true" in left["question"]
    assert any(i["kind"] == "proficiency" and "SQL" in i["question"] for i in pipeline.review(conn))
    vault.set_active(conn, d1)                                      # rollback
    pipeline.after_decision(conn, E)
    assert "Retail Credit Card Churn Study" not in names() and "Options Volatility Surface" in names()
    vault.set_active(conn, d3)
    changes.decide_removal(conn, left["id"], keep=False)            # withdraw everywhere
    pipeline.after_decision(conn, E)
    assert "Options Volatility Surface" not in names()
    assert conn.execute("SELECT COUNT(*) FROM kg_edges WHERE retracted_at IS NOT NULL").fetchone()[0] > 0


def test_views_graph_and_evidence_search(conn):
    _two(conn)
    _merge_credit_projects(conn)
    levels = {r[0] for r in conn.execute("SELECT DISTINCT level FROM cv_views")}
    assert {"claim", "entity", "document", "domain", "candidate"} <= levels
    assert views.domains(conn)[0]["strength"] >= views.domains(conn)[-1]["strength"]
    st = graph.stats(conn)
    assert {"Candidate", "CV", "CVVersion", "Project", "Role", "Claim", "Skill", "Domain"} <= set(st["nodes"])
    assert {"HAS_CV", "DESCRIBES", "HAS_CLAIM", "DERIVED_FROM", "SUPPORTS", "BROADER", "FOR_DOMAIN"} <= set(st["edges"])
    paths = graph.evidence_paths(conn, ["model_evaluation"])        # broader than what the CVs say
    assert paths and any(p["inference"] and p["route"] == "narrower" for p in paths)
    res = retrieval.search(conn, "probability calibration for credit risk", E, k=5)
    top = res["results"][0]
    assert top["project_or_role"] in ("Mortgage Default Risk Modelling", "Imbalanced Credit Default Classification")
    assert len(top["found_by"]) >= 2 and res["confidence"] in ("high", "medium")
    assert top["quote"] in FIN or top["quote"] in RES               # quotes are the CV's own words
    assert "Kind:" in top["context_written_by_code"] and "Kind:" not in top["quote"]
    hist = retrieval.search(conn, "NIFTY volatility surface", E, include_history=True)
    assert hist["results"] and "NIFTY" in hist["results"][0]["quote"]


def test_recommend_cv_with_representation_gaps(conn):
    d1, d2, _ = _two(conn)
    _merge_credit_projects(conn)
    reqs = [{"skill_id": "calibration", "label": "Probability calibration", "strength": "required",
             "evidence": "experience with probability calibration"},
            {"skill_id": "rag", "label": "Retrieval-augmented generation", "strength": "required",
             "evidence": "built retrieval-augmented generation systems"},
            {"skill_id": "valuation", "label": "Valuation", "strength": "desirable", "evidence": "valuation basics"}]
    now = int(time.time())
    conn.execute("INSERT INTO opportunities (id, title, org, fields, first_seen, last_seen) VALUES (?,?,?,?,?,?)",
                 ("o1", "AI in Finance Research Intern", "Quant Lab", json.dumps({"requirements": reqs}), now, now))
    conn.commit()
    out = recommend.recommend(conn, "o1", E, task="jobs", variant_id=1)
    assert out["ok"] and out["recommended"].startswith("Finance CV")
    fits = {c["cv"].split(" v")[0]: c for c in out["cvs"]}
    assert out["candidate_fit"] >= max(c["fit"] for c in out["cvs"])
    assert any(g["requirement"] == "Retrieval-augmented generation" and any("Research CV" in s for s in g["shown_in"])
               for g in out["representation_gaps"])
    add = out["suggested_additions"]
    assert add and "retrieval-augmented" in add[0]["quote"] and add[0]["from_cv"].startswith("Research CV")
    assert not fits["Research CV"]["allowed_for_task"]               # the user kept it for research only
    best = recommend.recommend(conn, "o1", E, task="research")
    assert best["recommended"].startswith("Research CV")
    vault.snapshot(conn, "o1", d1)
    assert vault.snapshot_for(conn, "o1")["label"].startswith("Finance CV v1")


def test_unfiled_single_cv_behaviour_is_unchanged(conn):
    a = store.add_document(conn, {"text": FIN, "filename": "a.pdf"})
    store.submit_extraction(conn, a, FIN_X, embedder=E)
    b = store.add_document(conn, {"text": RES, "filename": "b.pdf"})
    store.submit_extraction(conn, b, RES_X, embedder=E)
    names = {p["name"] for p in store.view(conn)["projects"]}
    assert "Options Volatility Surface" not in names and "Retrieval-Augmented Course Assistant" in names
    assert any(i["kind"] == "unfiled" for i in pipeline.review(conn))


def test_mcp_tools_file_extract_search(tmp_path, monkeypatch):
    import asyncio

    from fastmcp import Client

    import mcp_server
    from app.core import config
    monkeypatch.setattr(config, "DB_FILE", tmp_path / "m.db")
    monkeypatch.setattr(mcp_server, "_embedder_or_none", lambda: E)

    async def go():
        async with Client(mcp_server.mcp) as c:
            first = (await c.call_tool("load_cv", {"text": RES})).data
            assert first["filing"]["needs_user_choice"] and first["filing"]["suggested_categories"]
            filed = (await c.call_tool("cvs", {"action": "file", "document_id": first["document_id"],
                                               "category": "research", "cv_name": "Research CV"})).data
            assert filed["ok"] and filed["version"] == 1
            sub = (await c.call_tool("submit_cv_extraction", {"document_id": first["document_id"], "extraction": RES_X})).data
            assert sub["cv_vault"]["chunks"]["claim"] >= 3
            second = (await c.call_tool("load_cv", {"text": FIN, "category": "finance", "cv_name": "Finance CV"})).data
            assert second["filing"]["ok"] and second["filing"]["label"].startswith("Finance CV v1")
            await c.call_tool("submit_cv_extraction", {"document_id": second["document_id"], "extraction": FIN_X})
            lst = (await c.call_tool("cvs", {"action": "list"})).data
            assert [v["name"] for v in lst["cvs"]] == ["Research CV", "Finance CV"] and lst["to_review"] >= 1
            ev = (await c.call_tool("candidate_evidence", {"query": "Kalman filter sensor fusion"})).data
            assert ev["results"][0]["quote"].startswith("Implemented a Kalman filter")
            m = (await c.call_tool("cvs", {"action": "map"})).data
            assert m["stats"]["nodes"]["CV"] == 2
    asyncio.run(go())

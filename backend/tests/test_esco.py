"""ESCO backbone: import, labels, hierarchy, linking for any field, occupations."""
import numpy as np
import pytest

from app.core import config
from app.profile import store
from app.skills import esco, taxonomy
from app.skills.link import resolve, scan_all
from app.storage.db import connect
from tests.esco_fixture import write

CONSULTING_CV = """Riya Sen
riya.sen@example.com
EDUCATION
B.Tech in Mechanical Engineering, Indian Institute of Technology Example, 2022-2026
SKILLS
Microsoft Excel, PowerPoint, stakeholder management, strategic planning
EXPERIENCE
Business Analyst Intern
Example Consulting Group, May 2025 - July 2025
Estimated the market size for a D2C brand's entry into Tier-2 cities and built a business case for the board.
Presented findings to the client's leadership team of 6.
PROJECTS
Campus Food Delivery Study
Conducted market research with 200 students and recommended a pricing strategy.
"""

EXTRACTION = {
    "candidate": {"name": {"value": "Riya Sen", "evidence": "Riya Sen"},
                  "graduation_year": {"value": 2026, "evidence": "2022-2026"}},
    "skills": [
        {"name": "market sizing", "evidence": "Estimated the market size for a D2C brand's entry into Tier-2 cities",
         "used_in": "Example Consulting Group"},
        {"name": "stakeholder management", "evidence": "stakeholder management"},
        {"name": "business case development", "evidence": "built a business case for the board",
         "used_in": "Example Consulting Group"},
        {"name": "market research", "evidence": "Estimated the market size", "used_in": "Campus Food Delivery Study"},
    ],
    "projects": [{"name": "Campus Food Delivery Study", "description": "Market research with 200 students.",
                  "evidence": "Conducted market research with 200 students"}],
    "experience": [{"org": "Example Consulting Group", "role": "Business Analyst Intern",
                    "highlights": ["built a business case for the board"], "evidence": "Estimated the market size"}],
}


class TopicEmbedder:
    """Deterministic stand-in for bge-m3: texts about market sizing/research share a direction."""
    model = "topic-stub"

    def embed(self, texts):
        out = []
        for t in texts:
            v = np.random.default_rng(abs(hash(t)) % 2**32).normal(size=32) * 0.05
            low = t.lower()
            if any(k in low for k in ("market size", "market sizing", "market research")):
                v[0] += 1.0
            out.append(v / np.linalg.norm(v))
        return np.array(out, dtype=np.float32)


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_FILE", tmp_path / "e.db")
    write(tmp_path / "esco")
    c = connect()
    esco.clear_caches()
    taxonomy.clear()
    counts = esco.import_csv(c, tmp_path / "esco")
    assert counts["skills"] == 14 and counts["occupations"] == 4 and counts["groups"] == 12
    yield c
    esco.clear_caches()
    taxonomy.clear()
    c.close()


def test_hierarchy_and_labels(conn):
    assert esco.exact(conn, "Stakeholder Management") == ["esco:stake"]
    assert esco.exact(conn, "python") == ["esco:py"]                   # "(computer programming)" dropped for lookup
    assert esco.ancestors(conn, "esco:mr") == {"esco:g-s2-2": 1, "esco:g-s2": 2, "esco:g-s": 3}
    assert taxonomy.is_area(conn, "esco:g-s2-2") and not taxonomy.is_area(conn, "esco:g-s2")


def test_scan_finds_any_field_but_not_generic_single_words(conn):
    found = {m["skill_id"] for m in scan_all("Led market research and stakeholder management; strong communication.", conn)}
    assert {"esco:mr", "esco:stake"} <= found and "esco:comm" not in found
    inflected = {m["skill_id"] for m in scan_all("Presented findings to the board; conducted market research.", conn)}
    assert {"esco:present", "esco:mr"} <= inflected


def test_curated_names_win_and_are_tied_to_esco(conn):
    assert resolve("Microsoft Excel", conn=conn)[0]["skill_id"] == "excel"
    assert "esco:sheet" in taxonomy.same_as(conn, "excel")              # unique alternative label
    assert "esco:fin" in taxonomy.same_as(conn, "valuation")
    assert resolve("strategy development", conn=conn)[0] == {"skill_id": "esco:strat", "decision": "auto",
                                                             "method": "esco_label"}


def test_index_is_resumable(conn):
    emb = TopicEmbedder()
    assert esco.index(conn, emb, batch=5, limit=10, progress=lambda m: None) == 10
    assert esco.index(conn, emb, batch=5, progress=lambda m: None) == 16
    assert esco.index(conn, emb, progress=lambda m: None) == 0


def test_consulting_cv_gets_a_consulting_background(conn):
    emb = TopicEmbedder()
    esco.index(conn, emb, progress=lambda m: None)
    doc = store.add_document(conn, {"text": CONSULTING_CV, "page_starts": [0]})
    r = store.submit_extraction(conn, doc, EXTRACTION, embedder=emb)
    facts = {f["entity_key"]: f for f in store.facts(conn) if f["field"] == "skill"}
    sizing = facts["market sizing"]
    assert sizing["status"] == "source_matched" and sizing["method"] == "inferred"
    assert sizing["value"]["links"][0]["skill_id"] == "esco:mr" and sizing["value"]["claimable"] is False
    assert facts["business case development"]["method"] == "named"
    assert facts["market research"]["status"] == "unverified"          # quote is not under that project
    v = store.view(conn)
    occ = [o["occupation"] for o in v["closest_occupations"]]
    assert occ[0] == "management consultant" and "data scientist" not in occ
    top = v["closest_occupations"][0]
    assert "perform market research" in top["matched"] and "present reports" in top["matched"]
    assert top["missing_essential"] == ["communicate"]
    areas = {a["label"] for a in v["background"]}
    assert {"developing objectives and strategies", "analysing and evaluating information and data"} <= areas
    assert "business case development" in v["claimable_skills"] and "market sizing" not in v["claimable_skills"]
    assert r["closest_occupations"][0] == "management consultant"
    review = store.review_items(conn)
    assert any("market sizing" in i["text"] and "inferred" in i["text"] for i in review)


def test_works_without_esco(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_FILE", tmp_path / "n.db")
    c = connect()
    assert not esco.available(c) and resolve("market research", conn=c)[0]["decision"] == "nil"
    assert esco.status(c)["imported"] is False
    c.close()
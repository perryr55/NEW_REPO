"""cover letters: evidence pack, deterministic checks, writing style from
sent mail and from the user's edits, saved versions and files, MCP tools."""
import asyncio
from pathlib import Path

import numpy as np
import pytest
from fastmcp import Client

import mcp_server
from app.core import config
from app.ingestion.parser import parse_message
from app.letters import check as CK
from app.letters import pack as PK
from app.letters import store as LS
from app.letters import style as ST
from app.storage import repository as repo
from tests.fake_gmail import make_message
from tests.test_matching import conn  # noqa: F401  (fixture: Asha's profile and five postings)


def _oid(c, org):
    return c.execute("SELECT id FROM opportunities WHERE org=?", (org,)).fetchone()[0]


def ids(pack, about=None, kind=None, contains=None):
    return [e["id"] for e in pack["evidence"] if (about is None or about in e["about"]) and
            (kind is None or e["kind"] == kind) and (contains is None or contains in e["text"])]


def pid(pack, contains):
    return next(p["id"] for p in pack["posting"] if contains in p["text"])


def good_letter(p):
    cr_text = ids(p, "Credit Risk", "cv_text")[0]
    auc = ids(p, "Credit Risk", "outcome", "0.82")[0]
    sharpe = ids(p, "Tactical", "cv_text")[0]
    lab_role, lab_hi = ids(p, "Signal Lab", "role")[0], ids(p, "Signal Lab", "highlight", "23%")[0]
    torch = ids(p, kind="skills_list", contains="PyTorch")[0]
    bot = ids(p, "Campus", "cv_text")[0]
    who, avail = ids(p, kind="identity")[0], ids(p, kind="availability")[0]
    return f"""Dear Hiring Team,

I am applying for the Quant Research Intern role at Alpha Capital [{pid(p, 'Quant Research Intern at')}]. The posting asks for Python and statistics [{pid(p, 'Python and statistics')}], which is the core of the modelling work I have done.

In my Credit Risk Modelling project, I built a gradient boosting default model with probability calibration in Python and scikit-learn [{cr_text}], and it reached a ROC-AUC of 0.82 [{auc}]. In Tactical Asset Allocation, a momentum-based allocation across 12 ETFs reached a Sharpe ratio of 1.6 in backtests [{sharpe}].

As a Research Intern at Example Signal Lab [{lab_role}], I implemented a Kalman filter for sensor fusion in Python, reducing error by 23% [{lab_hi}]. I have also used PyTorch [{torch}], which the role lists as a plus [{pid(p, 'PyTorch')}]. In a team of 3, we built a retrieval-augmented generation chatbot over course notes [{bot}].

I am a B.Tech student in Electrical Engineering, graduating in 2027 [{who}], and I am available from May to July 2027 [{avail}]. I would welcome the chance to discuss the role.

Regards,
Asha Verma"""


@pytest.fixture
def alpha(conn):  # noqa: F811
    return PK.build(conn, _oid(conn, "Alpha Capital"))


# ---------- pack ----------

def test_pack_is_grounded_and_honest(conn, alpha):  # noqa: F811
    p = alpha
    assert p["ok"] and p["format"] == "letter" and p["opportunity"]["org"] == "Alpha Capital"
    cr = [e for e in p["evidence"] if e["kind"] == "cv_text" and "Credit Risk" in e["about"]][0]
    assert "probability calibration" in cr["text"] and "0.82" in cr["numbers"]
    assert all(e["team"] for e in p["evidence"] if "Campus" in e["about"])          # team of 3
    stats = [e for e in p["evidence"] if e["kind"] == "skills_list" and "Statistics" in e["text"]][0]
    assert stats["text"].startswith("R is listed") and "say R, not Statistics" in stats["text"]
    assert p["posting"][0] == {"id": "P1", "kind": "role", "text": "Quant Research Intern at Alpha Capital"}
    claim = {c["skill"]: c for c in p["skills"]["claimable"]}
    assert claim["Python"]["shown_by"] and claim["PyTorch"]["shown_by"]
    eps = PK.build(conn, _oid(conn, "Epsilon"))
    avoid = {d["skill"]: d["why"] for d in eps["skills"]["do_not_claim"]}
    assert "must" in avoid["Docker / Kubernetes"] and "Java" in avoid
    assert p["_claimable_ids"] and "pytorch" in p["_claimable_ids"]


# ---------- checks ----------

def test_good_letter_passes_and_tags_are_removed(conn, alpha):  # noqa: F811
    r = CK.check(conn, alpha, good_letter(alpha))
    assert r["ok"], r["errors"]
    assert "[" not in r["clean_letter"] and "ROC-AUC of 0.82." in r["clean_letter"]
    assert r["coverage"]["not_addressed"] == [] and r["stats"]["tagged"] >= 8


def _codes(r):
    return {e["code"] for e in r["errors"]}


def test_each_kind_of_error_is_caught(conn, alpha):  # noqa: F811
    good = good_letter(alpha)
    bad = {
        "unsupported_number": good.replace("ROC-AUC of 0.82", "ROC-AUC of 0.91"),
        "untagged_claim": good.replace(f" [{ids(alpha, 'Tactical', 'cv_text')[0]}]", ""),
        "unknown_tag": good.replace("[E1]", "[E99]") if "[E1]" in good else good.replace("Regards", "Regards [E99]"),
        "team_as_solo": good.replace("In a team of 3, we built", "I built"),
        "placeholder": good.replace("discuss the role", "discuss the role at [Company]"),
        "unknown_link": good.replace("discuss the role.", "discuss the role (see https://evil.example/x)."),
        "unclaimable_skill": good.replace("I have also used PyTorch", "I have also used PyTorch and Kubernetes"),
    }
    for code, letter in bad.items():
        assert code in _codes(CK.check(conn, alpha, letter)), code
    epsilon = PK.build(conn, _oid(conn, "Epsilon"))
    who = ids(epsilon, kind="identity")[0]
    r = CK.check(conn, epsilon, f"I have production experience with Kubernetes and Java [{who}].")
    assert "unclaimable_skill" in _codes(r)
    alpha["eligibility"]["unverified"] = ["Your CGPA, and is it out of 10 or 4?"]
    marks = ids(alpha, kind="marks")[0]
    assert "unverified_fact" in _codes(CK.check(conn, alpha, f"My CGPA is 8.71 out of 10 [{marks}]."))


def test_warnings_for_wrong_entity_and_cliche(conn, alpha):  # noqa: F811
    lab = ids(alpha, "Signal Lab", "highlight")[0]
    r = CK.check(conn, alpha, f"I am passionate about Credit Risk Modelling, where I reduced error by 23% [{lab}].")
    codes = {w["code"] for w in r["warnings"]}
    assert {"wrong_entity", "cliche"} <= codes


class FarEmbedder:
    model = "far"

    def embed(self, texts):
        out = [np.random.default_rng(abs(hash(t)) % 2**32).normal(size=32) for t in texts]
        return np.array([v / np.linalg.norm(v) for v in out], dtype=np.float32)


def test_weak_support_is_a_warning_not_an_error(conn, alpha):  # noqa: F811
    who = ids(alpha, kind="identity")[0]
    r = CK.check(conn, alpha, f"I am a B.Tech student in Electrical Engineering [{who}].", embedder=FarEmbedder())
    assert r["ok"] and any(w["code"] == "weak_support" for w in r["warnings"])


def test_web_sources_can_be_cited(conn, alpha):  # noqa: F811
    letter = "Alpha Capital runs systematic strategies across Asian markets [W1]."
    assert "unknown_tag" in _codes(CK.check(conn, alpha, letter))
    ok = CK.check(conn, alpha, letter, [{"id": "W1", "url": "https://alphacap.example/about",
                                         "excerpt": "We run systematic strategies across Asian markets."}])
    assert ok["ok"]


# ---------- style ----------

SENT = [
    ("Application for summer internship", "Dear Sir/Ma'am,\n\nI am writing regarding the summer internship. I have "
     "organised two workshops and analysed survey data for the society. I would be grateful for a chance to discuss "
     "it.\n\nRegards,\nAsha"),
    ("Query regarding the research project", "Dear Prof. Sen,\n\nThank you for your reply. I have summarised the "
     "papers you suggested and visualised the results in a short report. Could we meet on Friday?\n\nRegards,\nAsha"),
    ("Request for recommendation", "Dear Sir/Ma'am,\n\nI am applying for the quant programme and would be grateful "
     "for a recommendation. I have attached my CV and a summary of the coursework.\n\nRegards,\nAsha"),
    ("Project update", "Hi Rohan,\n\nI have optimised the backtest and organised the code into modules. The "
     "results are in the shared folder for review.\n\nRegards,\nAsha"),
    ("Interview slot", "Dear Hiring Team,\n\nThank you for the invitation. I can attend the interview on Monday at "
     "10 am, and I will join from the campus library.\n\nRegards,\nAsha"),
    ("Meeting notes", "Hi all,\n\nI have summarised the meeting and organised the tasks by owner. Please check the "
     "colour codes in the sheet before Thursday.\n\nRegards,\nAsha"),
]


def _add_sent(c):
    for i, (subj, body) in enumerate(SENT):
        m = make_message(f"s{i}", f"ts{i}", subj, body, sender="Asha Verma <asha.verma@example.com>",
                         labels=("SENT",), to="someone@iitx.ac.in")
        repo.save_parsed(c, parse_message(m))
    c.commit()


def test_style_card_from_sent_mail(conn):  # noqa: F811
    assert ST.card(conn)["enough_data"] is False
    _add_sent(conn)
    card = ST.card(conn, "summer internship application")
    assert card["enough_data"] and card["spelling"] == "british" and not card["uses_contractions"]
    assert card["greeting_formal"] == "Dear Sir/Ma'am," and card["signoff_formal"] == "Regards"
    assert 1 <= len(card["examples"]) <= 2 and card["sentence_words"]["median"] > 5
    p = PK.build(conn, _oid(conn, "Alpha Capital"))
    who = ids(p, kind="identity")[0]
    r = CK.check(conn, p, f"I'm a B.Tech student and I optimized my models [{who}].")
    codes = {w["code"] for w in r["warnings"]}
    assert {"spelling", "contractions"} <= codes
    assert "optimized -> optimised" in next(w["fix"] for w in r["warnings"] if w["code"] == "spelling")


# ---------- saving, edits, files ----------

def test_save_versions_learn_edits_and_write_files(conn, alpha, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(config, "LETTERS_DIR", tmp_path / "letters")
    refused = LS.save(conn, alpha, good_letter(alpha).replace("0.82", "0.91"))
    assert not refused["ok"]
    v1 = LS.save(conn, alpha, good_letter(alpha))
    assert v1["ok"] and v1["version"] == 1 and Path(v1["files"]["word"]).exists()
    assert Path(v1["files"]["markdown"]).read_text().startswith("Dear Hiring Team")
    edited = v1["letter"].replace("I would welcome the chance", "I would be glad of the chance")
    v2 = LS.save(conn, alpha, edited, edited_by_user=True)
    assert v2["ok"] and v2["version"] == 2 and v2["learned_edits"] == [{"old": "welcome", "new": "be glad of"}]
    again = CK.check(conn, PK.build(conn, alpha["opportunity"]["id"]), good_letter(alpha))
    assert any(w["code"] == "repeated_edit" for w in again["warnings"])
    assert [h["source"] for h in LS.history(conn, alpha["opportunity"]["id"])] == ["agent", "user_edit"]


# ---------- MCP ----------

def test_mcp_tools(conn, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(mcp_server, "_embedder_or_none", lambda: None)
    monkeypatch.setattr(config, "LETTERS_DIR", tmp_path / "letters")
    oid = _oid(conn, "Alpha Capital")

    async def run():
        async with Client(mcp_server.mcp) as c:
            p = (await c.call_tool("letter_pack", {"opportunity_id": oid})).data
            assert p["ok"] and not any(k.startswith("_") for k in p) and p["previous_versions"] == []
            letter = good_letter(PK.build(conn, oid))
            r = (await c.call_tool("check_letter", {"opportunity_id": oid, "letter": letter})).data
            assert r["ok"], r["errors"]
            s = (await c.call_tool("save_letter", {"opportunity_id": oid, "letter": letter})).data
            assert s["ok"] and s["version"] == 1
            w = (await c.call_tool("writing_style", {})).data
            assert w["enough_data"] is False
            p2 = (await c.call_tool("letter_pack", {"opportunity_id": oid})).data
            assert p2["latest_text"].startswith("Dear Hiring Team") and len(p2["previous_versions"]) == 1
    asyncio.run(run())
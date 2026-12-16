"""Priority inbox: bulk detection, the few-shot classifier and the score."""
import json

import numpy as np

from app.ingestion.parser import bulk_signals, parse_message
from app.insights.classify import classify, compute_insights
from app.insights.priority import priority_inbox, score
from app.retrieval.embeddings import embed_pending, normalise
from app.storage import repository as repo
from app.storage.db import connect
from tests.corpus import NOW, ts
from tests.fake_gmail import make_message

# A tiny embedder whose dimensions are the categories, so the classifier's
# mechanics can be tested without bge-m3.
KEYWORDS = {
    "reply": 0, "confirm": 0, "review": 0, "please": 0,
    "internship": 1, "hiring": 1, "apply": 1,
    "workshop": 2, "deadline": 2, "interview": 2,
    "digest": 3, "newsletter": 3, "issue": 3,
    "sale": 4, "discount": 4, "offer": 4,
    "otp": 5, "receipt": 5, "password": 5,
}
PROTOS = {
    "action_needed": ["please reply confirm", "please review"],
    "opportunity": ["internship hiring", "apply internship"],
    "event_deadline": ["workshop deadline", "interview deadline"],
    "newsletter": ["weekly digest newsletter", "newsletter issue"],
    "promotion": ["sale discount", "discount offer"],
    "transactional": ["otp password", "receipt"],
}


class KeywordEmbedder:
    model = "kw"

    def embed(self, texts):
        out = np.full((len(texts), 8), 0.01, dtype=np.float32)
        for i, t in enumerate(texts):
            for w in "".join(ch.lower() if ch.isalnum() else " " for ch in t).split():
                if w in KEYWORDS:
                    out[i, KEYWORDS[w]] += 1
        return normalise(out)


def _row(subject, body, bulk=0):
    return {"subject": subject, "body_clean": body, "is_bulk": bulk}


def _db(tmp_path, messages):
    conn = connect(tmp_path / "p.db")
    repo.set_state(conn, "my_email", "me@example.com")
    for m in messages:
        repo.save_parsed(conn, parse_message(m))
    conn.commit()
    return conn


# ---------- bulk detection ----------

def test_bulk_signals_from_headers_labels_and_noreply():
    assert bulk_signals({"list-unsubscribe": "<https://x.example/u?id=1>, <mailto:u@x.example>"}, [], "a@x.example") \
        == (True, "https://x.example/u?id=1")
    assert bulk_signals({}, ["CATEGORY_PROMOTIONS"], "a@x.example")[0]
    assert bulk_signals({}, [], "no-reply@bank.example")[0]
    assert bulk_signals({"precedence": "bulk"}, [], "a@x.example")[0]
    assert not bulk_signals({}, ["INBOX"], "priya@college.example")[0]


def test_parser_keeps_to_and_cc_separate():
    m = make_message("m1", "t1", "Hi", "Body", to="Me <me@example.com>",
                     extra_headers={"Cc": "Boss <boss@x.example>"})
    row = parse_message(m)["message"]
    assert row["to_addrs"] == "me@example.com" and row["cc_addrs"] == "boss@x.example"
    assert row["recipients"] == "me@example.com, boss@x.example"


# ---------- classifier ----------

def test_embeddings_decide_the_category():
    emb = KeywordEmbedder()
    vec = emb.embed(["We are hiring internship apply now"])[0]
    res = classify(_row("Hiring", "We are hiring, apply now"), vec, emb, prototypes=PROTOS)
    assert res["category"] == "opportunity" and res["method"] == "embedding+rules"
    assert abs(sum(res["scores"].values()) - 1) < 1e-3 and res["margin"] > 0


def test_priors_steer_bulk_mail_away_from_action_needed():
    emb = KeywordEmbedder()
    vec = emb.embed(["please review this weekly digest newsletter issue"])[0]
    # a soft temperature keeps both probabilities visible; priors matter most near ties
    personal = classify(_row("Please review", "please review", bulk=0), vec, emb, prototypes=PROTOS, temperature=0.5)
    bulk = classify(_row("Please review", "please review", bulk=1), vec, emb, prototypes=PROTOS, temperature=0.5)
    assert bulk["scores"]["action_needed"] < personal["scores"]["action_needed"]
    assert bulk["scores"]["newsletter"] > personal["scores"]["newsletter"]


def test_rules_only_when_no_embedding():
    res = classify(_row("Your OTP", "Your one-time password is 1234", bulk=1), None)
    assert res["method"] == "rules" and res["category"] == "transactional"


# ---------- pipeline and score ----------

MESSAGES = [
    make_message("ask", "t_ask", "Lab report", "Could you please confirm the corrected lab report by Friday?",
                 sender="Prof Sen <sen@college.example>", ts=ts(15), labels=("INBOX", "UNREAD")),
    make_message("news", "t_news", "Weekly digest", "This week's newsletter issue. Unsubscribe here.",
                 sender="Digest <news@digest.example>", ts=ts(15),
                 extra_headers={"List-Unsubscribe": "<https://digest.example/u>"}),
    make_message("job", "t_job", "Internship hiring", "We are hiring interns, apply by 20 Dec.",
                 sender="HR <hr@alphacap.example>", ts=ts(14)),
    make_message("old", "t_old", "Old question", "Could you send the file?",
                 sender="Prof Sen <sen@college.example>", ts=ts(20, month=11)),
    make_message("ask2", "t_done", "Quick question", "Can you share the slides?",
                 sender="Riya <riya@college.example>", ts=ts(13)),
    make_message("me1", "t_done", "Re: Quick question", "Sure, attached.",
                 sender="Me <me@example.com>", ts=ts(13) + 3600, labels=("SENT",),
                 to="riya@college.example"),
]


def test_compute_insights_classifies_received_mail_only(tmp_path):
    conn = _db(tmp_path, MESSAGES)
    assert compute_insights(conn, None) == {"classified": 0, "rules_only": 5}    # sent mail skipped
    emb = KeywordEmbedder()
    embed_pending(conn, emb)
    assert compute_insights(conn, emb) == {"classified": 5, "rules_only": 0}    # upgraded with embeddings
    assert compute_insights(conn, emb) == {"classified": 0, "rules_only": 0}    # nothing left to do


def test_priority_ranks_a_direct_question_above_a_newsletter(tmp_path):
    conn = _db(tmp_path, MESSAGES)
    compute_insights(conn, None)
    res = priority_inbox(conn, now=NOW, days=7, include_low=True)
    order = [i["message_id"] for i in res["items"]]
    assert order.index("ask") < order.index("news")
    ask = next(i for i in res["items"] if i["message_id"] == "ask")
    assert any("asks you something" in r for r in ask["reasons"])
    assert any("sent directly to you" in r for r in ask["reasons"])
    assert "old" not in order                                         # outside the 7-day window


def test_already_replied_threads_drop_and_low_items_are_hidden_by_default(tmp_path):
    conn = _db(tmp_path, MESSAGES)
    compute_insights(conn, None)
    full = priority_inbox(conn, now=NOW, days=7, include_low=True)
    asked = next(i for i in full["items"] if i["message_id"] == "ask2")
    assert any("you already replied" in r for r in asked["reasons"])
    default = priority_inbox(conn, now=NOW, days=7)
    assert all(i["level"] != "low" for i in default["items"])
    assert sum(sum(v.values()) for v in default["counts_by_category"].values()) == 4


def test_sender_affinity_rewards_people_you_answer(tmp_path):
    msgs = MESSAGES + [make_message("ask3", "t_new", "Another one", "Can you check this?",
                                    sender="Riya <riya@college.example>", ts=ts(15))]
    conn = _db(tmp_path, msgs)
    compute_insights(conn, None)
    item = next(i for i in priority_inbox(conn, now=NOW, include_low=True)["items"] if i["message_id"] == "ask3")
    assert any("you reply to this sender 50%" in r for r in item["reasons"])


def test_old_database_gets_new_columns(tmp_path):
    import sqlite3
    old = sqlite3.connect(tmp_path / "old.db")
    old.execute("CREATE TABLE messages (id TEXT PRIMARY KEY, thread_id TEXT NOT NULL, internal_ts INTEGER NOT NULL, "
                "sender TEXT, sender_email TEXT, recipients TEXT, subject TEXT, snippet TEXT, body_raw TEXT NOT NULL, "
                "body_clean TEXT NOT NULL, labels TEXT, is_sent INTEGER NOT NULL DEFAULT 0, is_unread INTEGER NOT NULL "
                "DEFAULT 0, risk_level TEXT NOT NULL DEFAULT 'none', risk_detail TEXT, rfc822_id TEXT, synced_at INTEGER NOT NULL)")
    old.close()
    conn = connect(tmp_path / "old.db")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(messages)")}
    assert {"to_addrs", "cc_addrs", "is_bulk", "list_unsubscribe"} <= cols
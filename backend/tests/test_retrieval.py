"""Retrieval tests on a synthetic inbox with a deterministic fake embedder."""
import numpy as np

from app.ingestion.parser import parse_message
from app.retrieval import sparse
from app.retrieval.embeddings import embed_pending
from app.retrieval.fusion import mmr, rrf
from app.retrieval.hybrid import search
from app.retrieval.temporal import recency_boost, wants_recent
from app.retrieval.threads import get_thread, gmail_url
from app.retrieval.vector_index import load_index
from app.storage import repository as repo
from tests.corpus import MESSAGES, NOW, DownEmbedder, build


def _threads(res):
    return [r["thread_id"] for r in res["results"]]


# ---------- building blocks ----------

def test_rrf_rewards_agreement():
    scores = rrf([["a", "b", "c"], ["b", "a", "d"]])
    assert scores["a"] == scores["b"] > scores["c"] == scores["d"]
    assert abs(scores["a"] - (1 / 61 + 1 / 62)) < 1e-12


def test_mmr_trades_relevance_for_diversity():
    v = {"a": np.array([1.0, 0.0]), "b": np.array([0.94, 0.34]), "c": np.array([0.0, 1.0])}
    rel = {"a": 1.0, "b": 0.95, "c": 0.7}
    assert mmr(["a", "b", "c"], rel, v, top_k=2, lam=0.5)[0] == ["a", "c"]
    assert mmr(["a", "b", "c"], rel, v, top_k=2, lam=1.0)[0] == ["a", "b"]


def test_mmr_holds_back_exact_duplicates_until_needed():
    v = {"a": np.array([1.0, 0.0]), "a2": np.array([1.0, 0.0]), "c": np.array([0.0, 1.0])}
    rel = {"a": 1.0, "a2": 1.0, "c": 0.2}
    assert mmr(["a", "a2", "c"], rel, v, top_k=2) == (["a", "c"], 1)
    assert mmr(["a", "a2", "c"], rel, v, top_k=3) == (["a", "c", "a2"], 0)


def test_fts_query_is_sanitised():
    assert sparse.query_terms('C++ "intern" NEAR( AND date') == ["intern", "near"]
    assert sparse.to_fts_query(["intern", "near"]) == '"intern" OR "near"'


def test_recency_rules():
    assert wants_recent("latest deadline for Alpha") and not wants_recent("Alpha Capital JD")
    assert recency_boost(int(NOW), NOW) == 1.3
    assert abs(recency_boost(int(NOW - 30 * 86400), NOW) - 1.15) < 1e-9


# ---------- indexing ----------

def test_embed_pending_only_embeds_missing_and_reembeds_changed(tmp_path):
    conn, emb = build(tmp_path)
    total = repo.counts(conn)["chunks"]
    assert conn.execute("SELECT COUNT(*) FROM chunk_vectors").fetchone()[0] == total
    assert embed_pending(conn, emb) == 0                       # nothing new
    repo.save_parsed(conn, parse_message(next(m for m in MESSAGES if m["id"] == "tr")))
    assert embed_pending(conn, emb) == 1                       # re-saved chunk lost its vector


def test_vector_index_reloads_when_vectors_change(tmp_path):
    conn, emb = build(tmp_path)
    first = load_index(conn, emb.model)
    assert load_index(conn, emb.model) is first                # cached
    conn.execute("DELETE FROM messages WHERE id='tr'")         # cascades to its vector
    assert len(load_index(conn, emb.model).chunk_ids) == len(first.chunk_ids) - 1


# ---------- hybrid search ----------

def test_semantic_search_finds_paraphrase_keywords_miss(tmp_path):
    conn, emb = build(tmp_path)
    assert sparse.bm25_search(conn, "traineeship due") == []
    res = search(conn, "traineeship due", embedder=emb, now=NOW)
    assert res["retrieval"]["mode"] == "hybrid"
    assert res["results"][0]["thread_id"] == "t_quant"
    assert res["results"][0]["why"]["bm25_rank"] is None


def test_keyword_only_fallback_when_ollama_is_down(tmp_path):
    conn, _ = build(tmp_path)
    res = search(conn, "Alpha Capital internship", embedder=DownEmbedder(), now=NOW)
    assert res["retrieval"]["mode"] == "keyword_only"
    assert "unavailable" in res["retrieval"]["detail"]
    assert res["results"][0]["thread_id"] == "t_quant"


def test_one_result_per_thread(tmp_path):
    conn, emb = build(tmp_path)
    res = search(conn, "quant internship deadline", embedder=emb, now=NOW, top_k=5)
    assert _threads(res).count("t_quant") == 1


def test_thread_context_flags_a_later_update(tmp_path):
    conn, emb = build(tmp_path)
    res = search(conn, "applications close", embedder=emb, now=NOW, top_k=1)
    top = res["results"][0]
    assert top["message_id"] == "q1"
    assert top["thread"]["newer_messages_after_match"] == 1
    assert "extended to 27 December" in top["next"]["text"]
    assert top["links"][0]["domain"] == "jobs.alphacap.example"


def test_exact_duplicate_newsletters_do_not_fill_the_results(tmp_path):
    conn, emb = build(tmp_path)
    res = search(conn, "weekly digest", embedder=emb, now=NOW, top_k=3)
    digests = [t for t in _threads(res) if t.startswith("t_d")]
    assert len(digests) == 1
    assert res["retrieval"]["near_duplicates_hidden"] == 2


def test_recency_picks_the_newest_copy_when_asked(tmp_path):
    conn, emb = build(tmp_path)
    res = search(conn, "latest weekly digest", embedder=emb, now=NOW, top_k=1)
    assert res["filters"]["prefer_recent"] is True
    assert res["results"][0]["thread_id"] == "t_d3"


def test_filters_by_sender_and_date(tmp_path):
    conn, emb = build(tmp_path)
    assert set(_threads(search(conn, "internship", sender="betalabs", embedder=emb, now=NOW))) == {"t_offer"}
    res = search(conn, "hackathon results", after="2026-12-01", embedder=emb, now=NOW)
    assert "t_old" not in _threads(res)
    res = search(conn, "hackathon results", before="2026-03-31", embedder=emb, now=NOW)
    assert _threads(res) == ["t_old"]


def test_low_confidence_with_rewrite_hints_for_unrelated_query(tmp_path):
    conn, emb = build(tmp_path)
    res = search(conn, "zebra quokka", embedder=emb, now=NOW)
    assert res["confidence"]["level"] in ("low", "none")
    assert res["confidence"]["terms_not_in_any_email"] == ["zebra", "quokka"]
    assert res["confidence"]["suggestions"]


def test_agreement_raises_confidence(tmp_path):
    conn, emb = build(tmp_path)
    res = search(conn, "train tickets Kolkata", embedder=emb, now=NOW)
    assert res["results"][0]["thread_id"] == "t_trip"
    sig = res["confidence"]["signals"]
    assert sig["best_in_bm25_top5"] and sig["best_in_dense_top5"]
    assert res["confidence"]["level"] in ("high", "medium")


def test_results_are_labelled_untrusted_with_risk_and_timing(tmp_path):
    conn, emb = build(tmp_path)
    res = search(conn, "offer letter", embedder=emb, now=NOW)
    assert "untrusted" in res["note"]
    top = res["results"][0]
    assert {"untrusted_text", "risk", "why", "thread"} <= set(top)
    assert top["risk"]["level"] == "none"
    assert res["retrieval"]["timing"]["total_ms"] >= 0


def test_get_thread_returns_original_text_in_order(tmp_path):
    conn, _ = build(tmp_path)
    t = get_thread(conn, "t_quant")
    assert [m["message_id"] for m in t["messages"]] == ["q1", "q2"]
    assert "https://jobs.alphacap.example/apply" in t["messages"][0]["untrusted_text"]   # raw keeps full URL
    assert get_thread(conn, "nope") is None


def test_gmail_url_uses_message_id_header():
    assert gmail_url("<abc@mail.example>") == \
        "https://mail.google.com/mail/u/0/#search/rfc822msgid%3Aabc%40mail.example"
    assert gmail_url("") is None
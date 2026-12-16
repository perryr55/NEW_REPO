"""Few-shot email classifier: bge-m3 prototypes + rule-based priors.

score(class) = mean of the two highest cosine similarities between the email and
that class's prototype sentences. Scores become probabilities with a softmax at
temperature T, multiplied by priors from signals the text model cannot see well:
mailing-list headers, Gmail category labels, OTP/receipt keywords, a direct
question from a person. Without embeddings (Ollama down) the priors alone decide,
and the result is marked method="rules".
"""
import json
import math
import re
import sqlite3
import time

import numpy as np

from app.core import config
from app.insights.categories import CATEGORIES
from app.retrieval.embeddings import EmbeddingUnavailable, from_blob

_TRANSACTIONAL = re.compile(r"\b(otp|one[- ]time password|verification code|receipt|invoice|order (?:id|number|confirmed)|"
                            r"payment (?:received|successful)|booking (?:id|confirmed)|pnr|reset your password)\b", re.I)
_OPPORTUNITY = re.compile(r"\b(internship|intern\b|hiring|job opening|apply (?:now|by|before|here)|stipend|"
                          r"fellowship|scholarship|recruit\w*|placement|vacanc\w+|we are hiring)\b", re.I)
_EVENT = re.compile(r"\b(deadline|due (?:date|by)|last date|webinar|workshop|register|scheduled|exam|"
                    r"hackathon|interview|meeting)\b", re.I)
REQUEST = re.compile(r"(\?|\b(could you|can you|would you|please (?:confirm|reply|let me know|send|share|review)|"
                     r"kindly|let me know|get back to me|awaiting your)\b)", re.I)

_proto_cache: dict[str, tuple[list[str], np.ndarray, np.ndarray]] = {}


def _prototypes(embedder, prototypes: dict[str, list[str]]):
    key = f"{embedder.model}|{hash(json.dumps(prototypes, sort_keys=True))}"
    if key not in _proto_cache:
        labels = [c for c, texts in prototypes.items() for _ in texts]
        matrix = embedder.embed([t for texts in prototypes.values() for t in texts])
        _proto_cache[key] = (list(prototypes), np.array(labels), matrix)
    return _proto_cache[key]


def priors(msg: sqlite3.Row, categories: list[str]) -> dict[str, float]:
    text = f"{msg['subject']}\n{msg['body_clean'][:2000]}"
    p = {c: 1.0 for c in categories}

    def mul(cat, f):
        if cat in p:
            p[cat] *= f

    if msg["is_bulk"]:
        for c, f in (("action_needed", 0.3), ("personal", 0.2), ("newsletter", 1.5),
                     ("promotion", 1.5), ("update", 1.3), ("transactional", 1.2)):
            mul(c, f)
    else:
        for c, f in (("action_needed", 1.3), ("personal", 1.5), ("newsletter", 0.4), ("promotion", 0.4)):
            mul(c, f)
        if REQUEST.search(text):
            mul("action_needed", 1.5)
    if _TRANSACTIONAL.search(text):
        mul("transactional", 2.5)
    if _OPPORTUNITY.search(text):
        mul("opportunity", 2.0)
    if _EVENT.search(text):
        mul("event_deadline", 1.4)
    if "unsubscribe" in text.lower():
        mul("newsletter", 1.3)
        mul("promotion", 1.3)
    return p


def classify(msg: sqlite3.Row, email_vec: np.ndarray | None, embedder=None,
             prototypes: dict[str, list[str]] = CATEGORIES,
             temperature: float | None = None) -> dict:
    t = temperature or config.CLASSIFIER_TEMPERATURE
    cats = list(prototypes)
    prior = priors(msg, cats)
    logits = {c: math.log(prior[c]) for c in cats}
    method = "rules"
    if email_vec is not None and embedder is not None:
        names, labels, matrix = _prototypes(embedder, prototypes)
        sims = matrix @ email_vec
        for c in names:
            top2 = np.sort(sims[labels == c])[-2:]
            logits[c] += float(top2.mean()) / t
        method = "embedding+rules"
    m = max(logits.values())
    exp = {c: math.exp(v - m) for c, v in logits.items()}
    total = sum(exp.values())
    probs = {c: v / total for c, v in exp.items()}
    ranked = sorted(probs, key=probs.get, reverse=True)
    return {
        "category": ranked[0],
        "confidence": round(probs[ranked[0]], 4),
        "margin": round(probs[ranked[0]] - probs[ranked[1]], 4),
        "scores": {c: round(probs[c], 4) for c in ranked},
        "method": method,
    }


def compute_insights(conn: sqlite3.Connection, embedder=None, limit: int | None = None) -> dict:
    """Classify messages that have no insight yet, or only a rules-only one when
    embeddings are now available. Sent mail is skipped (it needs no triage)."""
    model = getattr(embedder, "model", None)
    rows = conn.execute(
        "SELECT m.id, m.subject, m.body_clean, m.is_bulk, v.vector FROM messages m "
        "LEFT JOIN email_insights i ON i.message_id = m.id "
        "LEFT JOIN chunk_vectors v ON v.chunk_id = m.id || ':email:0' AND v.model = ? "
        "WHERE m.is_sent = 0 AND (i.message_id IS NULL OR (i.method = 'rules' AND v.vector IS NOT NULL)) "
        "ORDER BY m.internal_ts DESC" + (f" LIMIT {int(limit)}" if limit else ""), (model,)).fetchall()
    done = {"classified": 0, "rules_only": 0}
    for r in rows:
        vec = from_blob(r["vector"]) if r["vector"] is not None else None
        try:
            res = classify(r, vec, embedder if vec is not None else None)
        except EmbeddingUnavailable:
            res = classify(r, None)
        conn.execute(
            "INSERT INTO email_insights (message_id, category, confidence, margin, scores, method, model, computed_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(message_id) DO UPDATE SET category=excluded.category, "
            "confidence=excluded.confidence, margin=excluded.margin, scores=excluded.scores, "
            "method=excluded.method, model=excluded.model, computed_at=excluded.computed_at",
            (r["id"], res["category"], res["confidence"], res["margin"], json.dumps(res["scores"]),
             res["method"], model if res["method"] != "rules" else None, int(time.time())))
        done["rules_only" if res["method"] == "rules" else "classified"] += 1
    conn.commit()
    return done
"""Today's reading: rank, diversify, group by topic.

score = 0.55 relevance + 0.20 recency + 0.25 source weight      (starting weights)
  relevance  cosine between the item and an interest vector: the user's profile
             areas, target roles and followed topics (bge-m3), moved towards
             items they opened, asked about, noted or liked, and away from items
             they skipped (Rocchio relevance feedback: q + 0.5 mean(pos) - 0.25
             mean(neg)). Without embeddings: word overlap with the same texts.
  recency    halves every 24 hours.
  source     the source's weight (1.0 at start; "more/less from X" moves it).
Then MMR (as in email search) so one topic does not fill the list, at most
PER_SOURCE items from one newsletter in the top of the list, and topic
groups: greedy clustering of item vectors (cosine >= 0.6 to a group's centre),
each group named by its most distinctive words (class-based TF-IDF, the idea
behind BERTopic). Without vectors, items are grouped by newsletter.
"""
import json
import math
import re
import time
from collections import Counter

import numpy as np

from app.retrieval.embeddings import from_blob
from app.retrieval.fusion import mmr

W_REL, W_REC, W_SRC = 0.55, 0.20, 0.25
CLUSTER_COS = 0.6
MMR_LAMBDA = 0.65
PER_SOURCE = 3
POSITIVE = ("opened", "asked", "noted", "liked", "fetched")
NEGATIVE = ("skipped",)
_STOP = set("the a an and or of to in on for with at by from is are was were be been it this that as how why what "
            "your you we our their its into about after over new more most than not but can will just why when "
            "who which there they them have has had do does did i my me he she his her one two three".split())


def interest_texts(conn) -> list[str]:
    from app.profile import store
    texts = []
    try:
        v = store.view(conn)
        texts += [a["label"] for a in v.get("background", [])[:8]]
        texts += [str(x) for x in v.get("preferences", {}).get("target_roles", [])]
    except Exception:  # noqa: BLE001 - no profile yet
        pass
    row = conn.execute("SELECT value FROM reading_settings WHERE key='topics'").fetchone()
    texts += json.loads(row["value"]) if row else []
    return [t for t in texts if t]


def _vectors(conn, ids) -> dict:
    out = {}
    for r in conn.execute(f"SELECT item_id, vector FROM reading_vectors WHERE item_id IN ({','.join('?' * len(ids))})",
                          list(ids)):
        out[r["item_id"]] = from_blob(r["vector"])
    return out


def interest_vector(conn, embedder) -> np.ndarray | None:
    texts = interest_texts(conn)
    q = None
    if embedder is not None and texts:
        try:
            q = np.asarray(embedder.embed(texts)).mean(axis=0)
        except Exception:  # noqa: BLE001
            q = None
    pos = [r["item_id"] for r in conn.execute(
        f"SELECT DISTINCT item_id FROM reading_events WHERE event IN ({','.join('?' * len(POSITIVE))}) "
        "AND item_id IS NOT NULL ORDER BY id DESC LIMIT 50", POSITIVE)]
    neg = [r["item_id"] for r in conn.execute(
        "SELECT DISTINCT item_id FROM reading_events WHERE event='skipped' AND item_id IS NOT NULL "
        "ORDER BY id DESC LIMIT 50")]
    pv, nv = _vectors(conn, pos), _vectors(conn, neg)
    if q is None and not pv:
        return None
    q = q if q is not None else np.zeros(next(iter(pv.values())).shape, dtype=np.float32)
    if pv:
        q = q + 0.5 * np.mean(list(pv.values()), axis=0)
    if nv:
        q = q - 0.25 * np.mean(list(nv.values()), axis=0)
    n = np.linalg.norm(q)
    return q / n if n else None


def _words(t: str) -> list[str]:
    return [w for w in re.findall(r"[a-z][a-z0-9+#-]{2,}", t.lower()) if w not in _STOP]


def score(conn, items: list[dict], embedder, now: float) -> tuple[dict, dict]:
    vecs = _vectors(conn, [i["id"] for i in items]) if items else {}
    q = interest_vector(conn, embedder)
    terms = set(_words(" ".join(interest_texts(conn))))
    scores = {}
    for it in items:
        v = vecs.get(it["id"])
        if q is not None and v is not None:
            rel = (float(v @ q) + 1) / 2
        else:
            w = set(_words(it["title"] + " " + " ".join(it["lead"])))
            rel = len(w & terms) / (len(w) or 1) if terms else 0.5
        rec = 0.5 ** (max(0.0, now - it["published_ts"]) / 86400)
        src = min(1.0, it["weight"] / 2)
        scores[it["id"]] = W_REL * rel + W_REC * rec + W_SRC * src
    return scores, vecs


def order(conn, items: list[dict], embedder, now: float | None = None, top: int = 10) -> tuple[list[dict], dict]:
    now = now or time.time()
    scores, vecs = score(conn, items, embedder, now)
    ranked = sorted(items, key=lambda i: -scores[i["id"]])
    chosen, _ = mmr([i["id"] for i in ranked], scores, vecs, len(ranked), lam=MMR_LAMBDA)
    by_id = {i["id"]: i for i in items}
    mmr_order = [by_id[c] for c in chosen] + [i for i in ranked if i["id"] not in set(chosen)]
    head, tail, per = [], [], {}
    for i in mmr_order:
        if len(head) < top and per.get(i["source"], 0) < PER_SOURCE:
            head.append(i)
            per[i["source"]] = per.get(i["source"], 0) + 1
        else:
            tail.append(i)
    out = head + tail
    for i in out:
        i["score"] = round(scores[i["id"]], 3)
    return out, vecs


def topics(items: list[dict], vecs: dict) -> list[dict]:
    """Group items; each group keeps the items' rank order."""
    if not items:
        return []
    if not vecs or any(i["id"] not in vecs for i in items):
        groups: dict[str, list] = {}
        for i in items:
            groups.setdefault(i["source"], []).append(i)
        return [{"topic": k, "items": v} for k, v in groups.items()]
    clusters: list[dict] = []
    for i in items:
        v = vecs[i["id"]]
        best = max(clusters, key=lambda c: float(v @ c["centre"]), default=None)
        if best is not None and float(v @ best["centre"]) >= CLUSTER_COS:
            best["items"].append(i)
            c = np.mean([vecs[x["id"]] for x in best["items"]], axis=0)
            best["centre"] = c / (np.linalg.norm(c) or 1)
        else:
            clusters.append({"items": [i], "centre": v})
    big = [c for c in clusters if len(c["items"]) >= 2]
    rest = [i for c in clusters if len(c["items"]) < 2 for i in c["items"]]
    labels = _ctfidf([[w for i in c["items"] for w in _words(i["title"])] for c in big],
                     _display_forms([i["title"] for c in big for i in c["items"]]))
    out = [{"topic": lab, "items": c["items"]} for lab, c in zip(labels, big)]
    if rest:
        out.append({"topic": "More reads", "items": rest})
    return out


def _display_forms(titles: list[str]) -> dict:
    """How each word is written in the titles: acronyms stay in capitals (RBI, LLM)."""
    forms = {}
    for t in titles:
        for tok in re.findall(r"[A-Za-z][A-Za-z0-9+#-]{2,}", t):
            low = tok.lower()
            if tok.isupper() or low not in forms:
                forms[low] = tok if tok.isupper() else tok.capitalize()
    return forms


def _ctfidf(docs: list[list[str]], forms: dict | None = None, k: int = 2) -> list[str]:
    """Class-based TF-IDF: a word's frequency in its group times log(1 + average
    words per group / the word's frequency across all groups)."""
    if not docs:
        return []
    tfs = [Counter(d) for d in docs]
    total = Counter()
    for tf in tfs:
        total.update(tf)
    avg = sum(len(d) for d in docs) / len(docs)
    labels = []
    for tf in tfs:
        n = sum(tf.values()) or 1
        best = sorted(tf, key=lambda w: -(tf[w] / n) * math.log(1 + avg / total[w]))[:k]
        labels.append(" · ".join((forms or {}).get(w, w.capitalize()) for w in best) or "Reads")
    return labels
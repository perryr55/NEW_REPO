"""Rank fusion and diversity.

RRF (Cormack et al., 2009): score(d) = sum over rankers of 1 / (k + rank(d)).
It uses only ranks, so BM25 scores (unbounded) and cosines (-1..1) never need to
be put on one scale. k = 60 is the value from the original paper.

MMR (Carbonell & Goldstein, 1998): pick, one at a time, the candidate with the
best  lambda * relevance - (1 - lambda) * max similarity to those already picked.
Candidates almost identical to one already picked (cosine >= 0.95: the same
newsletter sent to two addresses, a forwarded copy) are held back and used only
if nothing else is left.
"""
import numpy as np

RRF_K = 60


def rrf(rankings: list[list[str]], k: int = RRF_K) -> dict[str, float]:
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, doc in enumerate(ranking, start=1):
            scores[doc] = scores.get(doc, 0.0) + 1.0 / (k + rank)
    return scores


DUPLICATE_COS = 0.95


def mmr(candidates: list[str], relevance: dict[str, float], vectors: dict[str, np.ndarray],
        top_k: int, lam: float = 0.7) -> tuple[list[str], int]:
    """candidates in relevance order; items without a vector count as dissimilar.
    Returns (chosen, number of near-duplicates held back)."""
    if not candidates:
        return [], 0
    top = max(relevance[c] for c in candidates) or 1.0
    rel = {c: relevance[c] / top for c in candidates}

    def max_sim(c, chosen):
        v = vectors.get(c)
        if v is None:
            return 0.0
        return max((float(v @ vectors[s]) for s in chosen if s in vectors), default=0.0)

    chosen: list[str] = []
    held_back: list[str] = []
    pool = list(candidates)
    while pool and len(chosen) < top_k:
        best = max(pool, key=lambda c: lam * rel[c] - (1 - lam) * max_sim(c, chosen))
        pool.remove(best)
        if chosen and max_sim(best, chosen) >= DUPLICATE_COS:
            held_back.append(best)
            continue
        chosen.append(best)
    hidden = len(held_back)
    while held_back and len(chosen) < top_k:
        chosen.append(held_back.pop(0))
        hidden -= 1
    return chosen, hidden
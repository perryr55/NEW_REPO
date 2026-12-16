"""Exact (brute-force) vector search over all chunk embeddings, held in memory.

At inbox scale (thousands of chunks x 1024 dims) one matrix-vector product
takes milliseconds and is exact, so an approximate index (HNSW, Pinecone) would
add moving parts without a measurable benefit. The matrix is reloaded only when
the chunk_vectors table changes.
"""
import sqlite3
from dataclasses import dataclass

import numpy as np

from app.retrieval.embeddings import from_blob


@dataclass
class VectorIndex:
    chunk_ids: list[str]
    thread_ids: np.ndarray
    ts: np.ndarray
    senders: np.ndarray          # lower-case "name <email>"
    matrix: np.ndarray           # (n, dim), rows L2-normalised
    row_of: dict

    def vector(self, chunk_id: str) -> np.ndarray | None:
        i = self.row_of.get(chunk_id)
        return None if i is None else self.matrix[i]

    def search(self, query_vec: np.ndarray, mask: np.ndarray | None, limit: int) -> list[tuple[str, float]]:
        if not self.chunk_ids:
            return []
        scores = self.matrix @ query_vec.astype(np.float32)
        if mask is not None:
            scores = np.where(mask, scores, -np.inf)
        k = min(limit, len(scores))
        top = np.argpartition(-scores, k - 1)[:k]
        top = top[np.argsort(-scores[top])]
        return [(self.chunk_ids[i], float(scores[i])) for i in top if np.isfinite(scores[i])]

    def mask(self, after_ts: int | None, before_ts: int | None, sender: str | None) -> np.ndarray | None:
        if after_ts is None and before_ts is None and not sender:
            return None
        m = np.ones(len(self.chunk_ids), dtype=bool)
        if after_ts is not None:
            m &= self.ts >= after_ts
        if before_ts is not None:
            m &= self.ts <= before_ts
        if sender:
            m &= np.char.find(self.senders, sender.lower()) >= 0
        return m


_cache: dict[str, tuple[tuple, VectorIndex]] = {}


def _signature(conn: sqlite3.Connection, model: str) -> tuple:
    return tuple(conn.execute(
        "SELECT COUNT(*), COALESCE(MAX(rowid), 0) FROM chunk_vectors WHERE model=?", (model,)).fetchone())


def load_index(conn: sqlite3.Connection, model: str) -> VectorIndex:
    db_key = conn.execute("PRAGMA database_list").fetchone()[2] + "|" + model
    sig = _signature(conn, model)
    hit = _cache.get(db_key)
    if hit and hit[0] == sig:
        return hit[1]
    rows = conn.execute(
        "SELECT v.chunk_id, v.vector, c.thread_id, c.internal_ts, m.sender "
        "FROM chunk_vectors v JOIN chunks c ON c.id = v.chunk_id JOIN messages m ON m.id = c.message_id "
        "WHERE v.model = ?", (model,)).fetchall()
    if rows:
        matrix = np.vstack([from_blob(r["vector"]) for r in rows])
    else:
        matrix = np.zeros((0, 1), dtype=np.float32)
    index = VectorIndex(
        chunk_ids=[r["chunk_id"] for r in rows],
        thread_ids=np.array([r["thread_id"] for r in rows]),
        ts=np.array([r["internal_ts"] for r in rows], dtype=np.int64),
        senders=np.array([(r["sender"] or "").lower() for r in rows], dtype=str),
        matrix=matrix,
        row_of={r["chunk_id"]: i for i, r in enumerate(rows)},
    )
    _cache[db_key] = (sig, index)
    return index
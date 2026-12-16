"""bge-m3 embeddings through the local Ollama server.

Vectors are L2-normalised before storage, so cosine similarity is a dot product.
Each chunk is embedded together with its header (subject, sender, date): the
same contextual text the keyword index sees.

Run from backend/ to embed everything not yet embedded:
    python -m app.retrieval.embeddings
"""
import json
import logging
import sqlite3
import sys
import urllib.error
import urllib.request

import numpy as np

from app.core import config

log = logging.getLogger("embeddings")


class EmbeddingUnavailable(RuntimeError):
    """Ollama is not running, the model is missing, or the call failed."""


class OllamaEmbedder:
    def __init__(self, url: str | None = None, model: str | None = None,
                 timeout: float | None = None):
        self.url = (url or config.OLLAMA_URL).rstrip("/")
        self.model = model or config.EMBED_MODEL
        self.timeout = timeout or config.EMBED_TIMEOUT

    def embed(self, texts: list[str]) -> np.ndarray:
        body = json.dumps({"model": self.model, "input": texts}).encode()
        req = urllib.request.Request(f"{self.url}/api/embed", data=body,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                vectors = json.load(r)["embeddings"]
        except (urllib.error.URLError, TimeoutError, KeyError, ValueError, OSError) as e:
            raise EmbeddingUnavailable(f"Ollama embedding failed: {e}") from e
        return normalise(np.asarray(vectors, dtype=np.float32))


def normalise(m: np.ndarray) -> np.ndarray:
    m = np.atleast_2d(m).astype(np.float32)
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    return m / np.where(norms == 0, 1, norms)


def to_blob(v: np.ndarray) -> bytes:
    return np.asarray(v, dtype=np.float32).tobytes()


def from_blob(b: bytes) -> np.ndarray:
    return np.frombuffer(b, dtype=np.float32)


def chunk_text_for_embedding(header: str, content: str) -> str:
    return f"{header}\n\n{content}"


def embed_pending(conn: sqlite3.Connection, embedder, limit: int | None = None,
                  batch: int | None = None) -> int:
    """Embed chunks that have no vector yet (or one from another model).
    Commits after each batch, so an interrupted run keeps its progress."""
    batch = batch or config.EMBED_BATCH
    sql = ("SELECT c.id, c.header, c.content FROM chunks c "
           "LEFT JOIN chunk_vectors v ON v.chunk_id = c.id "
           "WHERE v.chunk_id IS NULL OR v.model != ? ORDER BY c.internal_ts DESC")
    rows = conn.execute(sql + (f" LIMIT {int(limit)}" if limit else ""), (embedder.model,)).fetchall()
    done = 0
    for i in range(0, len(rows), batch):
        part = rows[i:i + batch]
        vectors = embedder.embed([chunk_text_for_embedding(r["header"], r["content"]) for r in part])
        conn.executemany(
            "INSERT INTO chunk_vectors (chunk_id, model, dim, vector) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(chunk_id) DO UPDATE SET model=excluded.model, dim=excluded.dim, vector=excluded.vector",
            [(r["id"], embedder.model, v.shape[0], to_blob(v)) for r, v in zip(part, vectors)],
        )
        conn.commit()
        done += len(part)
        log.info("embedded %d / %d chunks", done, len(rows))
    return done


def main() -> None:
    from app.storage.db import connect

    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(message)s")
    conn = connect()
    try:
        print({"embedded": embed_pending(conn, OllamaEmbedder())})
    finally:
        conn.close()


if __name__ == "__main__":
    main()
"""Classify newly synced emails. Run from backend/:  python -m app.insights.run"""
import logging
import sys

from app.retrieval.embeddings import OllamaEmbedder
from app.storage.db import connect
from app.insights.classify import compute_insights


def main() -> None:
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(message)s")
    conn = connect()
    try:
        print(compute_insights(conn, OllamaEmbedder()))
    finally:
        conn.close()


if __name__ == "__main__":
    main()
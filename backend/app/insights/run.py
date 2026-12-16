"""Classify newly synced emails and extract their deadlines.
Run from backend/:  python -m app.insights.run"""
import logging
import sys

from app.retrieval.embeddings import OllamaEmbedder
from app.storage.db import connect
from app.insights.classify import compute_insights
from app.insights.deadlines import scan_messages


def main() -> None:
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(message)s")
    conn = connect()
    try:
        print({"insights": compute_insights(conn, OllamaEmbedder()),
               "new_deadlines": scan_messages(conn)})
    finally:
        conn.close()


if __name__ == "__main__":
    main()
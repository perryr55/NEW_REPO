"""A small synthetic inbox and a deterministic stand-in for bge-m3.

FakeEmbedder maps synonyms to the same dimension ("internship", "traineeship"),
so tests can check that semantic search finds paraphrases keyword search misses.
"""
import zlib
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np

from app.ingestion.parser import parse_message
from app.retrieval.embeddings import EmbeddingUnavailable, embed_pending, normalise
from app.storage import repository as repo
from app.storage.db import connect
from tests.fake_gmail import make_message

IST = ZoneInfo("Asia/Kolkata")
NOW = datetime(2026, 12, 16, 12, 0, tzinfo=IST).timestamp()


def ts(day: int, month: int = 12) -> int:
    return int(datetime(2026, month, day, 10, 0, tzinfo=IST).timestamp())


CONCEPTS = {
    "internship": 0, "intern": 0, "traineeship": 0, "placement": 0,
    "deadline": 1, "due": 1, "close": 1, "closes": 1,
    "extended": 2, "postponed": 2, "moved": 2,
    "digest": 3, "newsletter": 3, "weekly": 3,
    "ticket": 4, "tickets": 4, "train": 4, "travel": 4, "trip": 4,
    "offer": 5, "letter": 5,
    "quant": 6, "quantitative": 6, "trading": 6, "research": 6,
}
DIM = 64


class FakeEmbedder:
    model = "fake-embed"

    def __init__(self):
        self.calls = 0

    def embed(self, texts):
        self.calls += 1
        out = np.zeros((len(texts), DIM), dtype=np.float32)
        for i, t in enumerate(texts):
            for w in "".join(ch.lower() if ch.isalnum() else " " for ch in t).split():
                d = CONCEPTS.get(w)
                if d is None:
                    d = 8 + zlib.crc32(w.encode()) % (DIM - 8)
                    out[i, d] += 0.2      # unrelated words: small weight, spread out
                else:
                    out[i, d] += 1.0
        return normalise(out)


class DownEmbedder:
    model = "fake-embed"

    def embed(self, texts):
        raise EmbeddingUnavailable("connection refused")


DIGEST = "Weekly AI digest: three new open models were released this week, plus benchmark results."

MESSAGES = [
    make_message("q1", "t_quant", "Quant Research Internship at Alpha Capital",
                 "We are hiring quant research interns for summer 2027. Applications close on 20 December. "
                 "Apply at https://jobs.alphacap.example/apply",
                 sender="Alpha Capital HR <hr@alphacap.example>", ts=ts(1)),
    make_message("q2", "t_quant", "Re: Quant Research Internship at Alpha Capital",
                 "Update: the deadline has been extended to 27 December.",
                 sender="Alpha Capital HR <hr@alphacap.example>", ts=ts(10)),
    make_message("d1", "t_d1", "Weekly AI digest", DIGEST, sender="Digest <news@digest.example>", ts=ts(2)),
    make_message("d2", "t_d2", "Weekly AI digest", DIGEST, sender="Digest <news@digest.example>", ts=ts(9)),
    make_message("d3", "t_d3", "Weekly AI digest", DIGEST, sender="Digest <news@digest.example>", ts=ts(15)),
    make_message("tr", "t_trip", "Your train tickets to Kolkata",
                 "Booking confirmed: Howrah express, coach B2, seat 34.",
                 sender="Rail Bookings <tickets@rail.example>", ts=ts(5)),
    make_message("of", "t_offer", "Offer letter - Software Engineering Intern",
                 "Congratulations! Please find your offer letter attached. Kindly sign and return it by 18 December.",
                 sender="Beta Labs Careers <careers@betalabs.example>", ts=ts(12)),
    make_message("old", "t_old", "Hackathon results",
                 "Thanks for taking part in the hackathon in March.",
                 sender="Club <club@college.example>", ts=ts(20, month=3)),
]


def build(tmp_path, embed=True):
    conn = connect(tmp_path / "corpus.db")
    for m in MESSAGES:
        repo.save_parsed(conn, parse_message(m))
    conn.commit()
    embedder = FakeEmbedder()
    if embed:
        embed_pending(conn, embedder)
    return conn, embedder
"""Newsletter emails -> separate reading items, deduplicated, with key sentences,
embeddings and a keyword index.

Runs after each sync, for senders that are included or still candidates
(excluded senders are skipped and their mail is left unprocessed, so including
them later picks it up). Key sentences: for full-text items, the most central
sentences by bge-m3 similarity to the rest of the article, chosen with MMR so
they do not repeat each other, kept in reading order (an extractive summary, no
model call). Without embeddings, the first sentences. Duplicates: the same
article from two newsletters (same link, or near-identical title within 14 days)
is kept once; the copy points to the first and adds its source. Titles that
differ in a number ("Issue 12" / "Issue 13") are never merged, and two different
links need an identical title (a cross-post) to count as the same article.
"""
import hashlib
import json
import re
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import numpy as np
from rapidfuzz import fuzz

from app.ingestion.text_utils import sentences
from app.reading import sources as S
from app.reading import split as SP
from app.retrieval.embeddings import EmbeddingUnavailable, to_blob

_TRACK = re.compile(r"^(utm_\w+|source|ref\w*|mc_\w+|ck_subscriber_id|sk|token|trk\w*|_hs\w+|fbclid|gclid|s|r|"
                    r"post_id|publication_id|isFreemail|triedRedirect|email\w*)$", re.I)
DUP_DAYS = 14
DUP_TITLE = 92
LEAD_K = 3


def canonical(url: str | None) -> str | None:
    if not url:
        return None
    p = urlsplit(url.strip())
    q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not _TRACK.match(k)]
    return urlunsplit((p.scheme.lower(), p.netloc.lower().removeprefix("www."), p.path.rstrip("/"), urlencode(q), ""))


def _id(*parts) -> str:
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:16]


def key_sentences(text: str, embedder=None, k: int = LEAD_K) -> list[str]:
    sents = [s for s in sentences(text) if 6 <= len(s.split()) <= 60][:60]
    if len(sents) <= k or embedder is None:
        return sents[:k]
    try:
        v = np.asarray(embedder.embed(sents))
    except (EmbeddingUnavailable, Exception):  # noqa: BLE001 - no embeddings: lead sentences
        return sents[:k]
    sim = v @ v.T
    central = (sim.sum(axis=1) - 1) / (len(sents) - 1)
    chosen: list[int] = []
    while len(chosen) < k:
        best = max((i for i in range(len(sents)) if i not in chosen),
                   key=lambda i: 0.7 * central[i] - 0.3 * max((sim[i, j] for j in chosen), default=0.0))
        chosen.append(best)
    return [sents[i] for i in sorted(chosen)]


def _duplicate(conn, title: str, url_c: str | None, ts: int, exclude_msg: str) -> str | None:
    since = ts - DUP_DAYS * 86400
    if url_c:
        r = conn.execute("SELECT id FROM reading_items WHERE url_canonical=? AND dup_of IS NULL AND message_id!=? "
                         "AND published_ts>=? ORDER BY published_ts LIMIT 1", (url_c, exclude_msg, since)).fetchone()
        if r:
            return r["id"]
    if len(title.split()) < 4:
        return None
    norm = SP._norm(title)
    digits = re.findall(r"\d+", norm)
    for r in conn.execute("SELECT id, title, url_canonical FROM reading_items WHERE dup_of IS NULL AND message_id!=? "
                          "AND published_ts>=?", (exclude_msg, since)):
        other = SP._norm(r["title"])
        if re.findall(r"\d+", other) != digits:          # "Roundup #12" is not "Roundup #13"
            continue
        if url_c and r["url_canonical"] and url_c != r["url_canonical"]:
            same = other == norm                          # two different links: only an identical title
        else:
            same = fuzz.ratio(norm, other) >= DUP_TITLE
        if same:
            return r["id"]
    return None


def process(conn, embedder=None, now: float | None = None) -> dict:
    S.discover(conn, now)
    rows = conn.execute(
        "SELECT m.id, m.subject, m.body_raw, m.internal_ts, m.risk_level, s.id AS source_id, b.blocks "
        "FROM messages m JOIN reading_sources s ON s.sender_email = m.sender_email AND s.status != 'exclude' "
        "LEFT JOIN reading_scans r ON r.message_id = m.id LEFT JOIN message_blocks b ON b.message_id = m.id "
        "WHERE r.message_id IS NULL AND m.is_sent = 0 ORDER BY m.internal_ts").fetchall()
    stats = {"emails": 0, "items": 0, "duplicates": 0, "embedded": 0}
    new_ids = []
    for m in rows:
        links = [dict(r) for r in conn.execute("SELECT anchor, url FROM links WHERE message_id=? ORDER BY position",
                                               (m["id"],))]
        blocks = json.loads(m["blocks"]) if m["blocks"] else None
        shape, items = SP.split(m["subject"], blocks, links, m["body_raw"])
        with conn:
            for pos, it in enumerate(items):
                iid = _id(m["id"], pos)
                url_c = canonical(it["url"])
                dup = _duplicate(conn, it["title"], url_c, m["internal_ts"], m["id"])
                lead = key_sentences(it["text"], embedder) if it["text_kind"] == "full" and not dup else \
                    ([it["text"]] if it["text"] else [])
                conn.execute(
                    "INSERT OR REPLACE INTO reading_items (id, message_id, source_id, position, title, url, url_canonical, "
                    "author, read_minutes, text, text_kind, lead, published_ts, dup_of, risk) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (iid, m["id"], m["source_id"], pos, it["title"][:300], it["url"], url_c, it["author"],
                     it["read_minutes"], it["text"], it["text_kind"], json.dumps(lead), m["internal_ts"], dup,
                     m["risk_level"] or "none"))
                conn.execute("DELETE FROM reading_fts WHERE item_id=?", (iid,))
                conn.execute("INSERT INTO reading_fts (item_id, title, text) VALUES (?, ?, ?)",
                             (iid, it["title"], it["text"]))
                stats["duplicates" if dup else "items"] += 1
                if not dup:
                    new_ids.append(iid)
            conn.execute("INSERT OR REPLACE INTO reading_scans (message_id, items, shape, at) VALUES (?, ?, ?, ?)",
                         (m["id"], len(items), shape, int(time.time())))
        stats["emails"] += 1
    stats["embedded"] = embed_items(conn, embedder, new_ids)
    return stats


def item_text_for_embedding(row) -> str:
    lead = " ".join(json.loads(row["lead"] or "[]"))
    return f"{row['title']}\n{lead or row['text'][:600]}"


def embed_items(conn, embedder, ids: list[str] | None = None) -> int:
    if embedder is None:
        return 0
    sql = ("SELECT i.* FROM reading_items i LEFT JOIN reading_vectors v ON v.item_id = i.id "
           "WHERE v.item_id IS NULL AND i.dup_of IS NULL")
    rows = conn.execute(sql).fetchall() if ids is None else \
        [r for r in conn.execute(sql) if r["id"] in set(ids)]
    if not rows:
        return 0
    try:
        vecs = embedder.embed([item_text_for_embedding(r) for r in rows])
    except (EmbeddingUnavailable, Exception):  # noqa: BLE001 - embed later
        return 0
    model = getattr(embedder, "model", "unknown")
    with conn:
        conn.executemany("INSERT OR REPLACE INTO reading_vectors (item_id, model, vector) VALUES (?, ?, ?)",
                         [(r["id"], model, to_blob(np.asarray(v, dtype=np.float32))) for r, v in zip(rows, vecs)])
    return len(rows)


def rebuild(conn, gmail, embedder=None, days: int = 14, limit: int = 200, now: float | None = None) -> dict:
    """Re-read recent newsletter emails from Gmail to get their layout (mail
    synced before this feature has only flat text), then split them again."""
    from app.ingestion.parser import parse_message
    from app.ingestion.sync import _fetch_full as fetch_full
    from app.storage import repository as repo

    now = now or time.time()
    S.discover(conn, now)
    rows = conn.execute(
        "SELECT m.id FROM messages m JOIN reading_sources s ON s.sender_email = m.sender_email AND s.status != 'exclude' "
        "WHERE m.internal_ts >= ? ORDER BY m.internal_ts DESC LIMIT ?", (int(now - days * 86400), limit)).fetchall()
    refetched, failed = 0, 0
    for r in rows:
        try:
            parsed = parse_message(fetch_full(gmail, r["id"]))
        except Exception:  # noqa: BLE001 - keep the flat text for this one
            failed += 1
            continue
        with conn:
            repo.save_parsed(conn, parsed)
            ids = [x["id"] for x in conn.execute("SELECT id FROM reading_items WHERE message_id=?", (r["id"],))]
            for iid in ids:
                conn.execute("DELETE FROM reading_fts WHERE item_id=?", (iid,))
            conn.execute("DELETE FROM reading_items WHERE message_id=?", (r["id"],))
            conn.execute("DELETE FROM reading_scans WHERE message_id=?", (r["id"],))
        refetched += 1
    return {"refetched": refetched, "failed": failed, **process(conn, embedder, now)}
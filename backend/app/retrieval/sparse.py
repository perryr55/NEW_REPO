"""BM25 keyword search with SQLite FTS5.

User text is never passed to MATCH directly: FTS5 has its own query language
(AND, OR, NEAR, quotes, column filters), so a query like  C++ "intern" NEAR(
would be a syntax error or change meaning. Each word is quoted and the words are
OR-ed; BM25 then ranks documents that contain more and rarer query words higher.
Header matches (subject, sender) are weighted 2x body matches.
"""
import re
import sqlite3

STOPWORDS = {
    "a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "with", "is", "are", "was",
    "were", "be", "it", "this", "that", "my", "me", "i", "you", "your", "we", "our", "about",
    "from", "at", "by", "as", "any", "all", "what", "which", "who", "when", "where", "how",
    "did", "do", "does", "have", "has", "had", "there", "find", "show", "email", "emails",
    "mail", "mails", "message", "messages", "please", "can", "could", "tell",
    "subject", "date",   # labels of the contextual header in every chunk: they match everything
}
HEADER_WEIGHT, CONTENT_WEIGHT = 2.0, 1.0


def query_terms(query: str) -> list[str]:
    words = re.findall(r"\w+", query.lower())
    seen, out = set(), []
    for w in words:
        if (len(w) > 1 or w.isdigit()) and w not in STOPWORDS and w not in seen:
            seen.add(w)
            out.append(w)
    return out


def to_fts_query(terms: list[str]) -> str:
    return " OR ".join(f'"{t}"' for t in terms)


def bm25_search(conn: sqlite3.Connection, query: str, after_ts: int | None = None,
                before_ts: int | None = None, sender: str | None = None,
                limit: int = 50) -> list[tuple[str, float]]:
    terms = query_terms(query)
    if not terms:
        return []
    sql = (f"SELECT c.id, bm25(chunks_fts, {HEADER_WEIGHT}, {CONTENT_WEIGHT}) AS score "
           "FROM chunks_fts JOIN chunks c ON c.rowid = chunks_fts.rowid "
           "JOIN messages m ON m.id = c.message_id WHERE chunks_fts MATCH ?")
    params: list = [to_fts_query(terms)]
    if after_ts is not None:
        sql += " AND c.internal_ts >= ?"
        params.append(after_ts)
    if before_ts is not None:
        sql += " AND c.internal_ts <= ?"
        params.append(before_ts)
    if sender:
        sql += " AND lower(m.sender) LIKE ?"
        params.append(f"%{sender.lower()}%")
    sql += " ORDER BY score LIMIT ?"          # FTS5 bm25(): lower is better
    params.append(limit)
    return [(r[0], -float(r[1])) for r in conn.execute(sql, params).fetchall()]


def missing_terms(conn: sqlite3.Connection, query: str) -> list[str]:
    """Query words that appear nowhere in the index: a hint for rewriting."""
    return [t for t in query_terms(query)
            if conn.execute("SELECT 1 FROM chunks_fts WHERE chunks_fts MATCH ? LIMIT 1",
                            (f'"{t}"',)).fetchone() is None]
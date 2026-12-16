"""SQLite schema for the email index.

messages     one row per Gmail message (the parent)
chunks       the searchable pieces (the children). An email gives one chunk, or a
             few if it is long; attachments will add their own chunks in Step 5b.
chunks_fts   FTS5 keyword index (BM25) over chunks. Triggers keep it in step.
links        hyperlinks from each email, with anchor text, domain and a phishing flag.
attachments  attachment metadata, recorded now and downloaded later in Step 5b.

Deleting a message deletes its chunks, links and attachments (ON DELETE CASCADE).
"""
import sqlite3
from pathlib import Path

from app.core import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id           TEXT PRIMARY KEY,
    thread_id    TEXT NOT NULL,
    rfc822_id    TEXT,
    internal_ts  INTEGER NOT NULL,
    sender       TEXT,
    sender_email TEXT,
    recipients   TEXT,
    subject      TEXT,
    snippet      TEXT,
    body_raw     TEXT NOT NULL,
    body_clean   TEXT NOT NULL,
    labels       TEXT,
    is_sent      INTEGER NOT NULL DEFAULT 0,
    is_unread    INTEGER NOT NULL DEFAULT 0,
    risk_level   TEXT NOT NULL DEFAULT 'none',
    risk_detail  TEXT,
    synced_at    INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_thread ON messages(thread_id, internal_ts);
CREATE INDEX IF NOT EXISTS idx_messages_ts     ON messages(internal_ts);
CREATE INDEX IF NOT EXISTS idx_messages_sender ON messages(sender_email);

CREATE TABLE IF NOT EXISTS chunks (
    id          TEXT PRIMARY KEY,
    message_id  TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    thread_id   TEXT NOT NULL,
    internal_ts INTEGER NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('email', 'attachment')),
    source_name TEXT,
    position    INTEGER NOT NULL,
    header      TEXT NOT NULL,
    content     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chunks_message ON chunks(message_id);
CREATE INDEX IF NOT EXISTS idx_chunks_thread  ON chunks(thread_id);
CREATE INDEX IF NOT EXISTS idx_chunks_ts      ON chunks(internal_ts);

CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    header, content,
    content='chunks', content_rowid='rowid',
    tokenize='porter unicode61'
);
CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
    INSERT INTO chunks_fts(rowid, header, content) VALUES (new.rowid, new.header, new.content);
END;
CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, header, content)
    VALUES ('delete', old.rowid, old.header, old.content);
END;
CREATE TRIGGER IF NOT EXISTS chunks_au AFTER UPDATE ON chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, header, content)
    VALUES ('delete', old.rowid, old.header, old.content);
    INSERT INTO chunks_fts(rowid, header, content) VALUES (new.rowid, new.header, new.content);
END;

CREATE TABLE IF NOT EXISTS chunk_vectors (
    chunk_id TEXT PRIMARY KEY REFERENCES chunks(id) ON DELETE CASCADE,
    model    TEXT NOT NULL,
    dim      INTEGER NOT NULL,
    vector   BLOB NOT NULL
);

CREATE TABLE IF NOT EXISTS links (
    message_id TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    position   INTEGER NOT NULL,
    anchor     TEXT,
    url        TEXT NOT NULL,
    domain     TEXT,
    suspicious INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (message_id, position)
);

CREATE TABLE IF NOT EXISTS attachments (
    message_id    TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    attachment_id TEXT NOT NULL,
    filename      TEXT NOT NULL,
    mime_type     TEXT,
    size          INTEGER,
    status        TEXT NOT NULL DEFAULT 'pending',
    PRIMARY KEY (message_id, attachment_id)
);

CREATE TABLE IF NOT EXISTS drafts (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at          INTEGER NOT NULL,
    to_addrs            TEXT NOT NULL,
    cc_addrs            TEXT NOT NULL DEFAULT '',
    subject             TEXT NOT NULL,
    body                TEXT NOT NULL,
    reply_to_message_id TEXT,
    thread_id           TEXT,
    in_reply_to         TEXT,
    new_recipients      TEXT NOT NULL DEFAULT '',
    status              TEXT NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending', 'sent', 'rejected', 'failed')),
    decided_at          INTEGER,
    decided_via         TEXT,
    gmail_id            TEXT,
    error               TEXT
);
CREATE INDEX IF NOT EXISTS idx_drafts_status ON drafts(status, created_at);

CREATE TABLE IF NOT EXISTS sync_state (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = Path(path or config.DB_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")     # needed for ON DELETE CASCADE
    conn.execute("PRAGMA journal_mode=WAL")    # dashboard can read while sync writes
    conn.execute("PRAGMA busy_timeout=5000")
    conn.executescript(SCHEMA)
    return conn
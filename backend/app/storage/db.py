"""SQLite schema for the email index.

messages     one row per Gmail message (the parent)
chunks       the searchable pieces (the children). An email gives one chunk, or a
             few if it is long; attachments will add their own chunks in Step 5b.
chunks_fts   FTS5 keyword index (BM25) over chunks. Triggers keep it in step.
chunk_vectors  bge-m3 embedding of each chunk (float32, L2-normalised), added in Step 5.
links        hyperlinks from each email, with anchor text, domain and a phishing flag.
attachments  attachment metadata, recorded now and downloaded later in Step 5b.
email_insights  category of each email (priority inbox), with its confidence.
deadlines    dates found in emails; a later email in the thread can supersede one.
calendar_events  which deadline chains are on Google Calendar, so nothing is added twice.
opportunities    one row per distinct posting, merged across sources (entity resolution);
                 mentions are the emails that mention it, events its history.
drafts       emails the agent has written. Nothing leaves this table for Gmail
             until a person approves it (chat prompt or dashboard).

Deleting a message deletes its chunks, vectors, links and attachments (ON DELETE CASCADE).
Re-saving a message replaces its chunks, so their vectors are dropped and re-embedded.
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
    to_addrs     TEXT NOT NULL DEFAULT '',
    cc_addrs     TEXT NOT NULL DEFAULT '',
    is_bulk      INTEGER NOT NULL DEFAULT 0,
    list_unsubscribe TEXT,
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

CREATE TABLE IF NOT EXISTS email_insights (
    message_id  TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
    category    TEXT NOT NULL,
    confidence  REAL NOT NULL,
    margin      REAL NOT NULL,
    scores      TEXT NOT NULL,
    method      TEXT NOT NULL,
    model       TEXT,
    computed_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS deadlines (
    id            TEXT PRIMARY KEY,
    root_id       TEXT NOT NULL,
    message_id    TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    thread_id     TEXT NOT NULL,
    kind          TEXT NOT NULL CHECK (kind IN ('deadline', 'event')),
    due_ts        INTEGER NOT NULL,
    all_day       INTEGER NOT NULL,
    evidence      TEXT NOT NULL,
    date_text     TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'superseded')),
    superseded_by TEXT
);
CREATE INDEX IF NOT EXISTS idx_deadlines_due ON deadlines(status, due_ts);
CREATE INDEX IF NOT EXISTS idx_deadlines_thread ON deadlines(thread_id);

CREATE TABLE IF NOT EXISTS deadline_scans (
    message_id TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
    scanned_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS calendar_events (
    root_id      TEXT PRIMARY KEY,
    event_id     TEXT NOT NULL,
    html_link    TEXT,
    synced_due   INTEGER NOT NULL,
    updated_at   INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS opportunities (
    id                 TEXT PRIMARY KEY,
    title              TEXT,
    org                TEXT,
    location           TEXT,
    fields             TEXT NOT NULL DEFAULT '{}',
    job_keys           TEXT NOT NULL DEFAULT '[]',
    apply_url          TEXT,
    status             TEXT NOT NULL DEFAULT 'open',
    application_status TEXT NOT NULL DEFAULT 'none',
    first_seen         INTEGER NOT NULL,
    last_seen          INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS opportunity_mentions (
    id             TEXT PRIMARY KEY,
    opportunity_id TEXT REFERENCES opportunities(id) ON DELETE SET NULL,
    message_id     TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    source         TEXT NOT NULL,
    kind           TEXT NOT NULL,
    title          TEXT,
    org            TEXT,
    data           TEXT NOT NULL,
    effective_ts   INTEGER NOT NULL,
    match_info     TEXT
);
CREATE INDEX IF NOT EXISTS idx_mentions_opp ON opportunity_mentions(opportunity_id);

CREATE TABLE IF NOT EXISTS opportunity_events (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    opportunity_id TEXT NOT NULL REFERENCES opportunities(id) ON DELETE CASCADE,
    message_id     TEXT REFERENCES messages(id) ON DELETE CASCADE,
    event          TEXT NOT NULL,
    effective_ts   INTEGER NOT NULL,
    evidence       TEXT,
    UNIQUE (opportunity_id, message_id, event)
);

CREATE TABLE IF NOT EXISTS opportunity_review (
    a          TEXT NOT NULL,
    b          TEXT NOT NULL,
    probability REAL NOT NULL,
    explanation TEXT NOT NULL,
    decision   TEXT,
    PRIMARY KEY (a, b)
);

CREATE TABLE IF NOT EXISTS opportunity_scans (
    message_id TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
    scanned_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS cv_documents (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    sha256      TEXT NOT NULL UNIQUE,
    filename    TEXT,
    stored_path TEXT,
    text        TEXT NOT NULL,
    page_starts TEXT,
    loaded_at   INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS profile_facts (
    id          TEXT PRIMARY KEY,
    document_id INTEGER REFERENCES cv_documents(id),
    entity_type TEXT NOT NULL,
    entity_key  TEXT NOT NULL,
    field       TEXT NOT NULL,
    value       TEXT,
    evidence    TEXT,
    span_start  INTEGER,
    span_end    INTEGER,
    page        INTEGER,
    status      TEXT NOT NULL,
    reason      TEXT,
    method      TEXT,
    attribution TEXT,
    source      TEXT NOT NULL,
    active      INTEGER NOT NULL DEFAULT 1,
    created_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_facts_entity ON profile_facts(entity_type, entity_key, field);

CREATE TABLE IF NOT EXISTS skill_mentions (
    id          TEXT PRIMARY KEY,
    document_id INTEGER REFERENCES cv_documents(id),
    entity_type TEXT NOT NULL,
    entity_key  TEXT NOT NULL,
    raw         TEXT NOT NULL,
    context     TEXT,
    start       INTEGER,
    skill_id    TEXT,
    assertion   TEXT NOT NULL,
    decision    TEXT NOT NULL,
    method      TEXT NOT NULL,
    source      TEXT NOT NULL,
    active      INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS skill_embeddings (
    skill_id  TEXT NOT NULL,
    model     TEXT NOT NULL,
    text_hash TEXT NOT NULL,
    vector    BLOB NOT NULL,
    PRIMARY KEY (skill_id, model)
);

CREATE TABLE IF NOT EXISTS esco_concepts (
    id          TEXT PRIMARY KEY,
    uri         TEXT NOT NULL,
    kind        TEXT NOT NULL,          -- skill | knowledge | group | occupation
    label       TEXT NOT NULL,
    alt_labels  TEXT,
    description TEXT,
    reuse_level TEXT
);

CREATE TABLE IF NOT EXISTS esco_labels (
    norm      TEXT NOT NULL,
    id        TEXT NOT NULL,
    preferred INTEGER NOT NULL,
    words     INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_esco_labels ON esco_labels(norm);

CREATE TABLE IF NOT EXISTS esco_broader (
    child  TEXT NOT NULL,
    parent TEXT NOT NULL,
    PRIMARY KEY (child, parent)
);

CREATE TABLE IF NOT EXISTS esco_occupation_skills (
    occupation_id TEXT NOT NULL,
    skill_id      TEXT NOT NULL,
    relation      TEXT NOT NULL,        -- essential | optional
    PRIMARY KEY (occupation_id, skill_id)
);

CREATE TABLE IF NOT EXISTS esco_meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS github_evidence (
    url        TEXT PRIMARY KEY,
    project    TEXT NOT NULL,
    data       TEXT NOT NULL,
    fetched_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS match_cache (
    opportunity_id TEXT PRIMARY KEY,
    profile_hash   TEXT NOT NULL,
    opp_hash       TEXT NOT NULL,
    result         TEXT NOT NULL,
    computed_at    INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS match_feedback (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    opportunity_id TEXT NOT NULL,
    rating         INTEGER,
    label          TEXT,
    note           TEXT,
    fit            REAL,
    components     TEXT,
    at             INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS match_events (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    opportunity_id TEXT NOT NULL,
    event          TEXT NOT NULL,
    at             INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS letters (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    opportunity_id TEXT NOT NULL,
    version        INTEGER NOT NULL,
    source         TEXT NOT NULL,
    format         TEXT NOT NULL,
    text_tagged    TEXT NOT NULL,
    text_clean     TEXT NOT NULL,
    check_ok       INTEGER NOT NULL,
    report         TEXT,
    pack_hash      TEXT,
    created_at     INTEGER NOT NULL,
    UNIQUE (opportunity_id, version)
);

CREATE TABLE IF NOT EXISTS letter_edits (
    old      TEXT NOT NULL,
    new      TEXT NOT NULL,
    count    INTEGER NOT NULL,
    last_at  INTEGER NOT NULL,
    PRIMARY KEY (old, new)
);

CREATE TABLE IF NOT EXISTS message_blocks (
    message_id TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
    blocks     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reading_sources (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    sender_email TEXT NOT NULL UNIQUE,
    name         TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'candidate',   -- candidate | include | exclude
    weight       REAL NOT NULL DEFAULT 1.0,
    messages     INTEGER NOT NULL DEFAULT 0,
    first_seen   INTEGER NOT NULL,
    last_seen    INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS reading_scans (
    message_id TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
    items      INTEGER NOT NULL,
    shape      TEXT,
    at         INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS reading_items (
    id            TEXT PRIMARY KEY,
    message_id    TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    source_id     INTEGER NOT NULL,
    position      INTEGER NOT NULL,
    title         TEXT NOT NULL,
    url           TEXT,
    url_canonical TEXT,
    author        TEXT,
    read_minutes  INTEGER,
    text          TEXT NOT NULL,
    text_kind     TEXT NOT NULL,          -- full | teaser | fetched | partial
    lead          TEXT,                   -- JSON list of key sentences
    published_ts  INTEGER NOT NULL,
    dup_of        TEXT,
    risk          TEXT NOT NULL DEFAULT 'none',
    fetched_url   TEXT,
    fetched_at    INTEGER
);
CREATE INDEX IF NOT EXISTS idx_reading_items_ts ON reading_items(published_ts);

CREATE VIRTUAL TABLE IF NOT EXISTS reading_fts USING fts5(item_id UNINDEXED, title, text);

CREATE TABLE IF NOT EXISTS reading_vectors (
    item_id TEXT PRIMARY KEY REFERENCES reading_items(id) ON DELETE CASCADE,
    model   TEXT NOT NULL,
    vector  BLOB NOT NULL
);

CREATE TABLE IF NOT EXISTS reading_events (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id   TEXT,
    source_id INTEGER,
    event     TEXT NOT NULL,
    at        INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS reading_exports (
    item_id    TEXT PRIMARY KEY,
    notion_url TEXT NOT NULL,
    notes_hash TEXT,
    at         INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS reading_settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS briefing_runs (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    at        INTEGER NOT NULL,
    since_ts  INTEGER NOT NULL,
    sections  TEXT NOT NULL,
    delivered INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS social_posts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    platform     TEXT NOT NULL DEFAULT 'linkedin',
    text         TEXT NOT NULL,
    checks       TEXT NOT NULL DEFAULT '{}',
    status       TEXT NOT NULL DEFAULT 'draft'
                 CHECK (status IN ('draft', 'scheduled', 'published', 'rejected', 'failed', 'cancelled')),
    created_at   INTEGER NOT NULL,
    scheduled_at INTEGER,
    approved_at  INTEGER,
    approved_via TEXT,
    published_at INTEGER,
    remote_id    TEXT,
    error        TEXT
);
CREATE INDEX IF NOT EXISTS idx_social_posts_due ON social_posts(status, scheduled_at);

-- W1: opportunities found outside email (web pages, company job boards) and the
-- career pipeline around them. Every web-registered field keeps its quote.
CREATE TABLE IF NOT EXISTS opportunity_sources (
    id             TEXT PRIMARY KEY,
    opportunity_id TEXT NOT NULL REFERENCES opportunities(id) ON DELETE CASCADE,
    kind           TEXT NOT NULL CHECK (kind IN ('web', 'ats')),
    url            TEXT NOT NULL,
    fetched_at     INTEGER NOT NULL,
    text_hash      TEXT,
    quotes         TEXT NOT NULL DEFAULT '{}',
    data           TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_opp_sources_opp ON opportunity_sources(opportunity_id);

CREATE TABLE IF NOT EXISTS watchlist (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    name      TEXT NOT NULL,
    kind      TEXT NOT NULL DEFAULT 'company' CHECK (kind IN ('company', 'lab')),
    ats       TEXT CHECK (ats IN ('greenhouse', 'lever', 'ashby')),
    board     TEXT,
    url       TEXT,
    keywords  TEXT NOT NULL DEFAULT '[]',
    active    INTEGER NOT NULL DEFAULT 1,
    added_at  INTEGER NOT NULL,
    last_checked INTEGER,
    last_error   TEXT,
    UNIQUE (name)
);

CREATE TABLE IF NOT EXISTS ats_seen (
    watch_id       INTEGER NOT NULL REFERENCES watchlist(id) ON DELETE CASCADE,
    job_key        TEXT NOT NULL,
    first_seen     INTEGER NOT NULL,
    title          TEXT,
    kept           INTEGER NOT NULL DEFAULT 0,
    opportunity_id TEXT,
    PRIMARY KEY (watch_id, job_key)
);

CREATE TABLE IF NOT EXISTS discovery_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ts         INTEGER NOT NULL,
    query      TEXT NOT NULL,
    results    INTEGER NOT NULL DEFAULT 0,
    registered INTEGER NOT NULL DEFAULT 0,
    note       TEXT
);

CREATE TABLE IF NOT EXISTS scholars (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    institution TEXT,
    data        TEXT NOT NULL DEFAULT '{}',
    fetched_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS contacts (
    email      TEXT PRIMARY KEY,
    name       TEXT,
    org        TEXT,
    role       TEXT,
    source     TEXT NOT NULL CHECK (source IN ('csv', 'user')),
    note       TEXT,
    added_at   INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS outreach (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    kind           TEXT NOT NULL,
    to_email       TEXT NOT NULL,
    scholar_id     TEXT,
    opportunity_id TEXT,
    created_at     INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS obligation_overrides (
    id    TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    note  TEXT,
    at    INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS answer_bank (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    question   TEXT NOT NULL,
    answer     TEXT NOT NULL,
    tags       TEXT NOT NULL DEFAULT '[]',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    uses       INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS sync_state (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- ---------------- CV vault (multiple CVs: variants, versions) ----------------
-- A variant is one purpose (a "Finance CV", a "Research CV"); its versions are
-- revisions of that document. cv_documents rows are the versions (see MIGRATIONS).
CREATE TABLE IF NOT EXISTS cv_variants (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    name           TEXT NOT NULL UNIQUE,
    category       TEXT NOT NULL,            -- key from app.candidate.categories, or 'other'
    custom_label   TEXT,                     -- the user's own words when category = 'other'
    use_for        TEXT NOT NULL DEFAULT '["all"]',   -- task kinds this CV may be used for
    created_at     INTEGER NOT NULL,
    archived       INTEGER NOT NULL DEFAULT 0
);

-- Contextual chunks at four levels: document > section > entity > claim.
-- original_text is the CV's exact words (citable); context_text is a header
-- written by code from the structure (never cited as a quote).
CREATE TABLE IF NOT EXISTS cv_chunks (
    id             TEXT PRIMARY KEY,
    document_id    INTEGER NOT NULL REFERENCES cv_documents(id) ON DELETE CASCADE,
    level          TEXT NOT NULL,            -- document | section | entity | claim
    parent_id      TEXT,
    position       INTEGER NOT NULL,
    section_kind   TEXT,
    section_heading TEXT,
    entity_type    TEXT,
    entity_key     TEXT,                     -- name as written in this CV
    claim_kind     TEXT,                     -- outcome | method | responsibility | tool | credential | description | other
    original_text  TEXT NOT NULL,
    span_start     INTEGER,
    span_end       INTEGER,
    context_text   TEXT NOT NULL,
    numbers        TEXT NOT NULL DEFAULT '[]',
    norm_hash      TEXT NOT NULL             -- hash of the normalised original: equal across versions when unchanged
);
CREATE INDEX IF NOT EXISTS idx_cv_chunks_doc ON cv_chunks(document_id, level);
CREATE INDEX IF NOT EXISTS idx_cv_chunks_hash ON cv_chunks(norm_hash);
CREATE VIRTUAL TABLE IF NOT EXISTS cv_chunks_fts USING fts5(chunk_id UNINDEXED, context_text, original_text);

-- Embeddings: one cache row per distinct text (reused across versions), and
-- one row per view (claim, entity, document, domain, candidate).
CREATE TABLE IF NOT EXISTS cv_embed_cache (
    text_hash      TEXT PRIMARY KEY,
    model          TEXT NOT NULL,
    vec            BLOB NOT NULL,
    created_at     INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS cv_views (
    level          TEXT NOT NULL,            -- claim | entity | document | domain | candidate
    owner_id       TEXT NOT NULL,
    model          TEXT NOT NULL,
    vec            BLOB NOT NULL,
    meta           TEXT NOT NULL DEFAULT '{}',
    updated_at     INTEGER NOT NULL,
    PRIMARY KEY (level, owner_id)
);

-- Cross-CV entity resolution: one canonical entity per real project / role /
-- degree, however many CVs describe it and under whatever name.
CREATE TABLE IF NOT EXISTS cand_entities (
    id             TEXT PRIMARY KEY,
    etype          TEXT NOT NULL,
    name           TEXT NOT NULL,
    created_at     INTEGER NOT NULL,
    withdrawn      INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS cand_members (
    document_id    INTEGER NOT NULL REFERENCES cv_documents(id) ON DELETE CASCADE,
    entity_type    TEXT NOT NULL,
    entity_key     TEXT NOT NULL,
    entity_id      TEXT NOT NULL REFERENCES cand_entities(id),
    method         TEXT NOT NULL,            -- new | exact | resolved | user | lineage
    score          REAL,
    created_at     INTEGER NOT NULL,
    PRIMARY KEY (document_id, entity_type, entity_key)
);
CREATE TABLE IF NOT EXISTS cand_pairs (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id    INTEGER NOT NULL,
    entity_type    TEXT NOT NULL,
    entity_key     TEXT NOT NULL,
    entity_id      TEXT NOT NULL,
    score          REAL NOT NULL,
    features       TEXT NOT NULL,
    verdict        TEXT NOT NULL,            -- same | different | review
    decided_by     TEXT NOT NULL,            -- auto | user
    created_at     INTEGER NOT NULL,
    decided_at     INTEGER,
    UNIQUE (document_id, entity_type, entity_key, entity_id)
);

-- What changed between a version and the one before it, and what the user decided.
CREATE TABLE IF NOT EXISTS cv_changes (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id    INTEGER NOT NULL,
    parent_id      INTEGER NOT NULL,
    kind           TEXT NOT NULL,            -- added | modified | removed | unchanged
    section_kind   TEXT,
    entity_id      TEXT,
    old_chunk      TEXT,
    new_chunk      TEXT,
    detail         TEXT NOT NULL DEFAULT '{}',
    decision       TEXT NOT NULL DEFAULT 'n/a',   -- removed: pending | keep | withdraw
    created_at     INTEGER NOT NULL,
    decided_at     INTEGER
);
CREATE INDEX IF NOT EXISTS idx_cv_changes_doc ON cv_changes(document_id, kind);

CREATE TABLE IF NOT EXISTS cand_conflicts (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    kind           TEXT NOT NULL,            -- metric | proficiency
    entity_id      TEXT,
    a_chunk        TEXT NOT NULL,
    b_chunk        TEXT NOT NULL,
    detail         TEXT NOT NULL,
    decision       TEXT NOT NULL DEFAULT 'pending',  -- pending | correction | separate | dismissed
    created_at     INTEGER NOT NULL,
    decided_at     INTEGER,
    UNIQUE (kind, a_chunk, b_chunk)
);

-- Candidate knowledge graph. Nodes and typed edges with provenance and two
-- times: valid_* (when it was true in the world, if known) and recorded_at /
-- retracted_at (when Hermes learned it and when it stopped believing it).
CREATE TABLE IF NOT EXISTS kg_nodes (
    id             TEXT PRIMARY KEY,
    type           TEXT NOT NULL,
    label          TEXT NOT NULL,
    props          TEXT NOT NULL DEFAULT '{}',
    recorded_at    INTEGER NOT NULL,
    retracted_at   INTEGER
);
CREATE TABLE IF NOT EXISTS kg_edges (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    src            TEXT NOT NULL,
    type           TEXT NOT NULL,
    dst            TEXT NOT NULL,
    weight         REAL NOT NULL DEFAULT 1.0,
    derivation     TEXT NOT NULL,            -- stated | extracted | resolved | inferred | taxonomy | user
    evidence       TEXT NOT NULL DEFAULT '[]',
    valid_from     TEXT,
    valid_to       TEXT,
    recorded_at    INTEGER NOT NULL,
    retracted_at   INTEGER
);
CREATE INDEX IF NOT EXISTS idx_kg_src ON kg_edges(src, type) WHERE retracted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_kg_dst ON kg_edges(dst, type) WHERE retracted_at IS NULL;

-- Facts and skill mentions of archived versions are parked (made inactive) and
-- restored exactly when the version becomes active again.
CREATE TABLE IF NOT EXISTS cv_parked (
    kind           TEXT NOT NULL,            -- fact | mention
    item_id        TEXT NOT NULL,
    document_id    INTEGER NOT NULL,
    PRIMARY KEY (kind, item_id)
);

-- The exact CV version sent with each application.
CREATE TABLE IF NOT EXISTS application_snapshots (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    opportunity_id TEXT NOT NULL,
    document_id    INTEGER NOT NULL,
    sha256         TEXT NOT NULL,
    variant_name   TEXT,
    version_no     INTEGER,
    letter_id      INTEGER,
    recorded_at    INTEGER NOT NULL
);
"""


# Columns added after the first release. CREATE TABLE IF NOT EXISTS does not add
# columns to a table that already exists, so older databases get them here.
MIGRATIONS = {
    "messages": {
        "to_addrs": "TEXT NOT NULL DEFAULT ''",
        "cc_addrs": "TEXT NOT NULL DEFAULT ''",
        "is_bulk": "INTEGER NOT NULL DEFAULT 0",
        "list_unsubscribe": "TEXT",
    },
    "drafts": {
        "blockers": "TEXT NOT NULL DEFAULT '[]'",      # unresolved items from reply_readiness; sending asks again
    },
    "cv_documents": {
        "variant_id": "INTEGER",                # cv_variants.id; NULL until the user files it
        "version_no": "INTEGER",
        "parent_id": "INTEGER",                 # the version this one revises
        "state": "TEXT NOT NULL DEFAULT 'unfiled'",   # unfiled | active | archived
        "label": "TEXT",
        "filed_at": "INTEGER",
    },
    "deadlines": {
        "effective_ts": "INTEGER",              # when the sentence was written (original date if forwarded)
        "forwarded": "INTEGER NOT NULL DEFAULT 0",
        "cancelled": "INTEGER NOT NULL DEFAULT 0",
        "topic_key": "TEXT",                    # subject without Re:/Fwd:, links forwards to their thread
    },
}


def _migrate(conn: sqlite3.Connection) -> None:
    for table, columns in MIGRATIONS.items():
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        for name, decl in columns.items():
            if name not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = Path(path or config.DB_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")     # needed for ON DELETE CASCADE
    conn.execute("PRAGMA journal_mode=WAL")    # dashboard can read while sync writes
    conn.execute("PRAGMA busy_timeout=5000")
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn

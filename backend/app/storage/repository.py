"""All reads and writes of the email index go through these functions."""
import re
import sqlite3
import time
import json

MESSAGE_COLUMNS = ("id", "thread_id", "rfc822_id", "internal_ts", "sender", "sender_email",
                   "recipients", "to_addrs", "cc_addrs", "is_bulk", "list_unsubscribe",
                   "subject", "snippet", "body_raw", "body_clean", "labels",
                   "is_sent", "is_unread", "risk_level", "risk_detail")
CHUNK_COLUMNS = ("id", "message_id", "thread_id", "internal_ts", "kind",
                 "source_name", "position", "header", "content")


def save_parsed(conn: sqlite3.Connection, parsed: dict) -> bool:
    """Write one parsed message with its chunks, links and attachments.
    Old chunks are replaced, so re-saving never leaves stale text in the index.
    Returns True if the message was new."""
    msg = parsed["message"]
    existed = has_message(conn, msg["id"])
    cols = ", ".join(MESSAGE_COLUMNS) + ", synced_at"
    marks = ", ".join("?" for _ in MESSAGE_COLUMNS) + ", ?"
    updates = ", ".join(f"{c}=excluded.{c}" for c in MESSAGE_COLUMNS[1:]) + ", synced_at=excluded.synced_at"
    conn.execute(
        f"INSERT INTO messages ({cols}) VALUES ({marks}) ON CONFLICT(id) DO UPDATE SET {updates}",
        [msg[c] for c in MESSAGE_COLUMNS] + [int(time.time())],
    )

    conn.execute("DELETE FROM chunks WHERE message_id=? AND kind='email'", (msg["id"],))
    conn.executemany(
        f"INSERT INTO chunks ({', '.join(CHUNK_COLUMNS)}) VALUES ({', '.join('?' for _ in CHUNK_COLUMNS)})",
        [[c[k] for k in CHUNK_COLUMNS] for c in parsed["chunks"]],
    )
    conn.execute("DELETE FROM links WHERE message_id=?", (msg["id"],))
    conn.executemany(
        "INSERT INTO links (message_id, position, anchor, url, domain, suspicious) VALUES (?, ?, ?, ?, ?, ?)",
        [(msg["id"], i, link["anchor"], link["url"], link["domain"], link["suspicious"])
         for i, link in enumerate(parsed["links"])],
    )
    if parsed.get("blocks"):
        conn.execute("INSERT OR REPLACE INTO message_blocks (message_id, blocks) VALUES (?, ?)",
                     (msg["id"], json.dumps(parsed["blocks"])))
    conn.executemany(
        "INSERT OR IGNORE INTO attachments (message_id, attachment_id, filename, mime_type, size) "
        "VALUES (?, ?, ?, ?, ?)",
        [(msg["id"], a["attachment_id"], a["filename"], a["mime_type"], a["size"])
         for a in parsed["attachments"]],
    )
    return not existed


def update_labels(conn: sqlite3.Connection, msg_id: str, label_ids: list[str]) -> None:
    conn.execute(
        "UPDATE messages SET labels=?, is_sent=?, is_unread=? WHERE id=?",
        (",".join(label_ids), int("SENT" in label_ids), int("UNREAD" in label_ids), msg_id),
    )


def delete_message(conn: sqlite3.Connection, msg_id: str) -> bool:
    return conn.execute("DELETE FROM messages WHERE id=?", (msg_id,)).rowcount > 0


def has_message(conn: sqlite3.Connection, msg_id: str) -> bool:
    return conn.execute("SELECT 1 FROM messages WHERE id=?", (msg_id,)).fetchone() is not None


def counts(conn: sqlite3.Connection) -> dict:
    one = lambda sql: conn.execute(sql).fetchone()[0]  # noqa: E731
    return {
        "messages": one("SELECT COUNT(*) FROM messages"),
        "threads": one("SELECT COUNT(DISTINCT thread_id) FROM messages"),
        "chunks": one("SELECT COUNT(*) FROM chunks"),
        "attachments": one("SELECT COUNT(*) FROM attachments"),
        "links": one("SELECT COUNT(*) FROM links"),
        "risky_messages": one("SELECT COUNT(*) FROM messages WHERE risk_level IN ('medium', 'high')"),
    }


def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


def quote_in_original(conn: sqlite3.Connection, message_id: str, quote: str) -> bool:
    """Evidence check: does this exact wording (ignoring spacing and case) appear
    in the original email? Used to catch quotes the model has altered or invented."""
    row = conn.execute("SELECT body_raw, subject FROM messages WHERE id=?", (message_id,)).fetchone()
    if not row or not quote.strip():
        return False
    return _normalise(quote) in _normalise(f"{row['subject']}\n{row['body_raw']}")


def get_state(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM sync_state WHERE key=?", (key,)).fetchone()
    return row[0] if row else None


def set_state(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO sync_state(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )
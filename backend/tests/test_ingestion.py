"""Ingestion tests: parsing, chunking, the SQLite index, and full and incremental sync."""
from app.ingestion.chunking import chunk_text
from app.ingestion.parser import parse_message, strip_quoted
from app.ingestion.sync import sync_mailbox
from app.storage import repository as repo
from app.storage.db import connect
from tests.fake_gmail import FakeGmail, make_message


def _conn(tmp_path):
    return connect(tmp_path / "test.db")


def _fts(conn, query):
    rows = conn.execute(
        "SELECT c.message_id FROM chunks_fts f JOIN chunks c ON c.rowid = f.rowid "
        "WHERE chunks_fts MATCH ? ORDER BY bm25(chunks_fts)", (query,)).fetchall()
    return [r[0] for r in rows]


# ---------- chunking ----------

def test_short_text_is_one_chunk():
    assert chunk_text("Short email.") == ["Short email."]
    assert chunk_text("   ") == []


def test_long_text_splits_at_paragraphs_with_overlap():
    paras = [f"Paragraph {i}. " + "word " * 60 for i in range(10)]   # ~315 chars each
    chunks = chunk_text("\n\n".join(paras), max_chars=800, overlap=100)
    assert len(chunks) > 1
    assert all(len(c) <= 800 for c in chunks)
    assert all(f"Paragraph {i}." in "".join(chunks) for i in range(10))   # nothing lost
    assert chunks[1].startswith(chunks[0][-100:])                          # overlap carried over


def test_one_huge_paragraph_is_hard_split():
    chunks = chunk_text("x" * 5000, max_chars=1600, overlap=0)
    assert [len(c) for c in chunks] == [1600, 1600, 1600, 200]


# ---------- parser ----------

def test_parse_plain_text_headers_and_chunk():
    p = parse_message(make_message("m1", "t1", "Interview on Friday", "Please confirm by 5 pm."))
    m, chunks = p["message"], p["chunks"]
    assert m["sender_email"] == "asha@example.com" and m["subject"] == "Interview on Friday"
    assert m["body_clean"] == m["body_raw"] == "Please confirm by 5 pm."
    assert m["risk_level"] == "none"
    assert len(chunks) == 1 and chunks[0]["id"] == "m1:email:0"
    assert chunks[0]["header"].startswith("Subject: Interview on Friday\nFrom: Asha Rao <asha@example.com>\nDate: ")
    assert chunks[0]["thread_id"] == "t1" and chunks[0]["kind"] == "email"


def test_html_only_email_becomes_text_without_scripts():
    html = "<html><head><style>p{}</style></head><body><p>Deadline moved</p><script>x()</script><p>to Monday</p></body></html>"
    body = parse_message(make_message("m2", "t2", "Update", html, html=True))["message"]["body_clean"]
    assert "Deadline moved" in body and "to Monday" in body
    assert "x()" not in body and "p{}" not in body


def test_quoted_reply_is_removed():
    text = "Yes, works for me.\n\nOn Mon, 14 Dec 2026 at 10:00, Asha <asha@example.com> wrote:\n> Can we meet Tuesday?"
    assert strip_quoted(text).strip() == "Yes, works for me."


def test_attachment_metadata_recorded_not_downloaded():
    p = parse_message(make_message("m3", "t3", "CV", "Attached.", labels=("SENT",)))
    assert p["message"]["body_clean"] == "Attached." and p["message"]["is_sent"] == 1
    assert p["attachments"] == [{"attachment_id": "a1", "filename": "cv.pdf",
                                 "mime_type": "application/pdf", "size": 52000}]


def test_long_email_gives_several_chunks_with_same_header():
    body = "\n\n".join(f"Section {i}: " + "detail " * 80 for i in range(8))
    chunks = parse_message(make_message("m4", "t4", "Newsletter", body))["chunks"]
    assert len(chunks) > 1
    assert len({c["header"] for c in chunks}) == 1
    assert [c["position"] for c in chunks] == list(range(len(chunks)))


# ---------- storage ----------

def test_save_is_idempotent_and_fts_stays_in_step(tmp_path):
    conn = _conn(tmp_path)
    parsed = parse_message(make_message("m1", "t1", "Quant internship", "Apply by 20 December"))
    assert repo.save_parsed(conn, parsed) is True
    assert repo.save_parsed(conn, parsed) is False
    assert repo.counts(conn) == {"messages": 1, "threads": 1, "chunks": 1, "attachments": 1,
                                 "links": 0, "risky_messages": 0}
    assert _fts(conn, "internship") == ["m1"]      # matches the subject in the header

    parsed["chunks"][0]["content"] = "Deadline extended to 27 December"
    repo.save_parsed(conn, parsed)
    assert _fts(conn, "extended") == ["m1"]
    assert _fts(conn, "apply") == []               # old text left the index
    assert repo.counts(conn)["chunks"] == 1

    repo.delete_message(conn, "m1")                # cascades to chunks and attachments
    assert _fts(conn, "extended") == []
    assert repo.counts(conn) == {"messages": 0, "threads": 0, "chunks": 0, "attachments": 0,
                                 "links": 0, "risky_messages": 0}


def test_porter_stemming_matches_word_forms(tmp_path):
    conn = _conn(tmp_path)
    repo.save_parsed(conn, parse_message(make_message("m1", "t1", "Update", "We are reviewing applications")))
    assert _fts(conn, "application") == ["m1"]


# ---------- sync ----------

def test_full_sync_then_incremental(tmp_path):
    conn = _conn(tmp_path)
    gmail = FakeGmail([make_message(f"m{i}", f"t{i}", f"Subject {i}", f"Body {i}") for i in range(5)])

    first = sync_mailbox(gmail, conn, max_messages=100)
    assert first["mode"] == "full" and first["added"] == 5 and first["messages"] == 5
    assert repo.get_state(conn, "history_id") == "100"

    # A new email arrives, one is deleted, one is marked read.
    gmail.store["m9"] = make_message("m9", "t9", "New role", "Research internship opening")
    del gmail.store["m0"]
    gmail.store["m1"]["labelIds"] = ["INBOX"]
    gmail.records = [
        {"messagesAdded": [{"message": {"id": "m9"}}]},
        {"messagesDeleted": [{"message": {"id": "m0"}}]},
        {"labelsRemoved": [{"message": {"id": "m1"}}]},
    ]
    gmail.history_id = "200"
    gmail.get_calls = 0

    second = sync_mailbox(gmail, conn)
    assert (second["mode"], second["added"], second["updated"], second["deleted"]) == ("incremental", 1, 1, 1)
    assert second["messages"] == 5 and second["chunks"] == 5
    assert repo.get_state(conn, "history_id") == "200"
    assert gmail.get_calls == 2                  # only the changed messages were fetched
    assert _fts(conn, "internship") == ["m9"]


def test_full_sync_respects_max_and_resumes(tmp_path):
    conn = _conn(tmp_path)
    gmail = FakeGmail([make_message(f"m{i:02d}", "t", "S", "B") for i in range(30)])
    assert sync_mailbox(gmail, conn, max_messages=10)["added"] == 10
    conn.execute("DELETE FROM sync_state")       # force another full pass
    again = sync_mailbox(gmail, conn, max_messages=30)
    assert again["added"] == 20 and again["skipped"] == 10 and again["messages"] == 30


def test_expired_history_falls_back_to_full_sync(tmp_path):
    conn = _conn(tmp_path)
    gmail = FakeGmail([make_message("m1", "t1", "A", "B")])
    sync_mailbox(gmail, conn)
    gmail.history_expired = True
    gmail.store["m2"] = make_message("m2", "t2", "C", "D")
    result = sync_mailbox(gmail, conn)
    assert result["mode"] == "full" and result["added"] == 1 and result["messages"] == 2


def test_message_deleted_before_fetch_is_ignored(tmp_path):
    conn = _conn(tmp_path)
    gmail = FakeGmail([make_message("m1", "t1", "A", "B")])
    sync_mailbox(gmail, conn)
    gmail.records = [{"messagesAdded": [{"message": {"id": "gone"}}]}]
    assert sync_mailbox(gmail, conn)["added"] == 0
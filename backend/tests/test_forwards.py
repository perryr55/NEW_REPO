from datetime import datetime
from zoneinfo import ZoneInfo

from app.ingestion.forwards import split_forwarded

IST = ZoneInfo("Asia/Kolkata")
RECEIVED = int(datetime(2026, 12, 15, 9, 0, tzinfo=IST).timestamp())


def test_plain_email_is_one_segment():
    segs = split_forwarded("Hello there", RECEIVED)
    assert len(segs) == 1 and not segs[0].forwarded and segs[0].effective_ts == RECEIVED


def test_gmail_forward_gets_original_date_and_sender():
    text = ("FYI, see below.\n---------- Forwarded message ---------\nFrom: HR Team <hr@alphacap.example>\n"
            "Date: Mon, 7 Dec 2026 at 09:30\nSubject: Internship\nTo: <me@example.com>\n\nApply by 20 December.")
    note, fwd = split_forwarded(text, RECEIVED)
    assert note.text.strip() == "FYI, see below." and not note.forwarded
    assert fwd.forwarded and fwd.original_from == "hr@alphacap.example"
    assert datetime.fromtimestamp(fwd.effective_ts, IST).strftime("%Y-%m-%d %H:%M") == "2026-12-07 09:30"
    assert fwd.text.strip() == "Apply by 20 December."


def test_apple_mail_forward_and_missing_date_falls_back():
    text = "Begin forwarded message:\n\nFrom: Club <club@college.example>\nSubject: Talk\n\nTalk on Friday."
    (fwd,) = split_forwarded(text, RECEIVED)
    assert fwd.forwarded and fwd.effective_ts == RECEIVED and fwd.original_from == "club@college.example"
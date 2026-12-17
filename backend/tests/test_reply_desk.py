"""W2 Reply Desk: obligations in both directions with states, follow-up timing
from reply history, change detection, readiness with blockers, document versions."""
import json
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

import mcp_server
from app.core import config
from app.ingestion.parser import parse_message
from app.profile import store
from app.profile.cv_reader import redact
from app.reply import documents, followup, obligations, readiness, updates
from app.services.drafts import approval_text, get_draft
from app.storage import repository as repo
from app.storage.db import connect
from tests.fake_gmail import make_message
from tests.test_profile import CV, EXTRACTION

IST = ZoneInfo("Asia/Kolkata")
NOW = int(datetime(2026, 12, 17, 9, 0, tzinfo=IST).timestamp())
H = 3600
ME = "Asha <asha.verma@example.com>"


def msg(mid, thread, subject, body, ts, sent=False, sender="Kite Lab <admin@kite.example>", to="asha.verma@example.com"):
    return make_message(mid, thread, subject, body, sender=ME if sent else sender, to=sender if sent else to,
                        ts=ts, labels=("SENT",) if sent else ("INBOX",))


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_FILE", tmp_path / "r.db")
    monkeypatch.setattr(config, "AUDIT_LOG", tmp_path / "a.jsonl")
    c = connect()
    doc = store.add_document(c, {"text": redact(CV), "page_starts": [0]})
    store.submit_extraction(c, doc, EXTRACTION)
    mails = [
        msg("a1", "tw", "Workshop", "Hi Asha, could you send the revised presentation and confirm the workshop venue by Thursday?",
            NOW - 30 * H),
        msg("a2", "tw", "Re: Workshop", "I will share the presentation tomorrow. Daksh will confirm the venue.", NOW - 28 * H, sent=True),
        msg("b1", "tk", "Summer research", "Dear Asha, could you share your CV and let us know your availability for a short call? "
            "Have you worked with Python before?", NOW - 2 * H),
        # reply history with the professor: answers in about 3 hours
        msg("h1", "th1", "Q1", "Could you check my draft?", NOW - 20 * 24 * H, sent=True, sender="Prof <prof@iit.example>"),
        msg("h2", "th1", "Re: Q1", "Done, looks fine.", NOW - 20 * 24 * H + 3 * H, sender="Prof <prof@iit.example>"),
        msg("h3", "th2", "Q2", "Could you sign the form?", NOW - 10 * 24 * H, sent=True, sender="Prof <prof@iit.example>"),
        msg("h4", "th2", "Re: Q2", "Signed.", NOW - 10 * 24 * H + 2 * H, sender="Prof <prof@iit.example>"),
        msg("w1", "tq", "Question", "Could you tell me when the review is?", NOW - 4 * 24 * H, sent=True, sender="Prof <prof@iit.example>"),
        # a change
        msg("c1", "tm", "Meeting", "The project meeting is on Friday at 5 PM in room 101.", NOW - 3 * 24 * H, sender="Daksh <d@soc.example>"),
        msg("c2", "tm", "Re: Meeting", "The project meeting has been moved to 7 PM, same room.", NOW - 24 * H, sender="Daksh <d@soc.example>"),
    ]
    for m in mails:
        repo.save_parsed(c, parse_message(m))
    c.commit()
    yield c
    c.close()


def test_obligations_both_queues_and_states(conn):
    conn.execute("DELETE FROM attachments")                  # the test helper attaches cv.pdf to every message
    conn.commit()
    q = obligations.collect(conn, now=NOW)
    owe = {o["sentence"][:30]: o for o in q["i_owe"]}
    asked = next(o for o in q["i_owe"] if "revised presentation" in o["sentence"])
    assert asked["kind"] == "file" and asked["due_ts"] and asked["state"] == "open"
    assert asked["state_why"] == "You replied, but without an attachment"
    promise = next(o for o in q["i_owe"] if o["how"] == "you promised")
    assert "share the presentation tomorrow" in promise["sentence"] and promise["due"]
    daksh = next(o for o in q["owed_to_me"] if o["owner"] == "Daksh")
    assert daksh["how"] == "you said they would"
    asked_prof = next(o for o in q["owed_to_me"] if "review" in o["sentence"])
    assert asked_prof["state"] == "open" and asked_prof["how"] == "you asked"
    assert obligations.set_state(conn, promise["id"], "done", "sent it")["ok"]
    after = obligations.collect(conn, now=NOW)
    assert promise["id"] not in {o["id"] for o in after["i_owe"]}
    assert promise["id"] in {o["id"] for o in obligations.collect(conn, now=NOW, include_closed=True)["i_owe"]}
    assert not obligations.set_state(conn, "x", "finished")["ok"]
    assert owe


def test_due_parsing():
    assert obligations.due_from("I will send it tomorrow.", NOW) > NOW
    assert obligations.due_from("Please reply by 20 December.", NOW) - NOW < 4 * 24 * H
    assert obligations.due_from("Thanks a lot.", NOW) is None


def test_followups_use_reply_history(conn):
    f = followup.followups(conn, now=NOW)
    item = next(i for i in f["items"] if i["thread_id"] == "tq")
    assert f["people"]["prof@iit.example"]["replies"] == 2
    assert item["typical_hours"] < 24 and item["status"] == "due"            # usually answers within hours; 4 days now
    assert "earlier replies" in item["why"]


def test_changes_pair_with_earlier_sentence(conn):
    ch = updates.changes(conn, now=NOW)
    moved = next(c for c in ch if c["kind"] == "moved")
    assert "5 PM" in moved["earlier"] and "7 PM" in moved["now_says"]


def test_readiness_and_blockers_reach_the_approval(conn, monkeypatch):
    r = readiness.readiness(conn, "tk", calendar=None, now=NOW)
    kinds = {a["kind"]: a for a in r["asks"]}
    assert kinds["file"]["status"] == "needs_you" and "attachments" in kinds["file"]["why"]
    assert kinds["question"]["status"] == "ready" and "Python" in kinds["question"]["answer"]
    assert r["blockers"]

    class Cal:
        def events(self):
            return self

        def list(self, **kw):
            self.kw = kw
            return self

        def execute(self):
            return {"items": [{"start": {"dateTime": "2030-01-01T10:00:00+05:30"}, "end": {"dateTime": "2030-01-01T11:00:00+05:30"}}]}
    r2 = readiness.readiness(conn, "tk", calendar=Cal(), now=NOW)
    time_ask = next(a for a in r2["asks"] if a["kind"] == "time")
    assert time_ask["status"] == "ready" and time_ask["answer"].startswith("Free:")
    monkeypatch.setattr(mcp_server, "_embedder_or_none", lambda: None)
    d = mcp_server.draft_email(body="Thank you, I will reply with my CV from Gmail.", reply_to_message_id="b1",
                               blockers=r["blockers"])
    stored = get_draft(conn, d["draft_id"])
    assert json.loads(stored["blockers"]) == r["blockers"]
    assert "NOT RESOLVED" in approval_text(stored)


def test_documents_versions(conn):
    conn.execute("INSERT INTO attachments (message_id, attachment_id, filename, mime_type, size) VALUES "
                 "('a1','x1','Brochure_v2.pdf','application/pdf',10), ('b1','x2','brochure.pdf','application/pdf',9)")
    conn.commit()
    d = documents.find(conn, "brochure")
    assert d[0]["latest"] == "Brochure_v2.pdf" and d[0]["why_latest"] == "named as a later version"
    assert documents.stem("CV_final (1).pdf") == "cv"
    assert time.time() > 0


def test_not_every_please_is_a_request():
    m = {"id": "z", "thread_id": "t", "subject": "s", "internal_ts": NOW, "is_sent": 0, "sender": "HR <hr@x.example>", "to_addrs": "",
         "body_clean": "Please find your offer letter attached. We would also like to know whether you have used SQL."}
    obs = obligations.extract(m)
    assert [o["sentence"] for o in obs] == ["We would also like to know whether you have used SQL."]


def test_wrapped_mail_and_meeting_mentions():
    body = ("We need to finalise the merchandise vendor before 20 December 2026.\n\n"
            "Please coordinate with the logistics team to collect quotations from at\n"
            "least three vendors, confirm delivery timelines, obtain sample photographs\n"
            "and prepare a comparative pricing sheet.\n\n"
            "We will discuss the final vendor selection during our meeting on 19\n"
            "December at 8:30 PM.\n\nPlease share the consolidated sheet before the meeting.")
    m = {"body_clean": body, "is_sent": 0, "sender": "Logistics <l@soc.example>", "to_addrs": "me", "internal_ts": NOW, "id": "x", "thread_id": "tx", "subject": "Vendor"}
    asks = [o for o in obligations.extract(m) if o["how"] == "they asked"]
    assert any(o["sentence"].startswith("Please coordinate") and "least three vendors" in o["sentence"] for o in asks)
    kinds = {o["sentence"][:20]: o["kind"] for o in asks}
    assert "time" not in kinds.values()                     # a meeting is mentioned, no slot is asked for
    assert next(o for o in asks if "consolidated" in o["sentence"])["kind"] == "file"
    assert next(o for o in asks if o["sentence"].startswith("Please coordinate"))["kind"] == "action"


def test_calendar_errors_read_as_sentences():
    class Resp:
        status = 403

    class E(Exception):
        resp = Resp()
    assert readiness.calendar_problem(E("HttpError 403 https://www.googleapis.com/...")).startswith("Google has not given")
    assert "googleapis" not in readiness.calendar_problem(Exception("https://www.googleapis.com/x"))

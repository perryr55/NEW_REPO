"""Rescued from spam: headers only, flagged for checkable reasons, gone once rescued."""
import json

import pytest

from app.reply import spam_watch as SW
from app.storage.db import connect

NOW = 1_797_000_000


class FakeGmail:
    """Just enough of the Gmail client: Spam listing and metadata gets. Records what was asked."""

    def __init__(self, spam):
        self.spam = spam              # id -> headers dict
        self.calls = []

    def users(self):
        return self

    def messages(self):
        return self

    def list(self, **kw):
        self.calls.append(("list", kw))
        self._result = {"messages": [{"id": i} for i in self.spam]}
        return self

    def get(self, **kw):
        self.calls.append(("get", kw))
        h = self.spam[kw["id"]]
        self._result = {"id": kw["id"], "threadId": "t" + kw["id"], "internalDate": str(NOW * 1000),
                        "payload": {"headers": [{"name": k, "value": v} for k, v in h.items()]}}
        return self

    def execute(self):
        return self._result


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.db")
    c.execute("INSERT INTO messages (id, thread_id, internal_ts, sender, sender_email, subject, to_addrs, is_sent, "
              "body_raw, body_clean, synced_at) VALUES ('s1','th1',?, 'Me <me@x.com>', 'me@x.com', 'Hello', "
              "'Prof Rao <rao@iitkgp.ac.in>', 1, 'hi', 'hi', ?)", (NOW - 9000, NOW))
    c.execute("INSERT INTO watchlist (name, kind, added_at) VALUES ('Stripe', 'company', ?)", (NOW,))
    c.commit()
    yield c
    c.close()


SPAM = {
    "a": {"From": "Prof Rao <rao@iitkgp.ac.in>", "Subject": "Re: project", "Date": "Wed, 16 Dec 2026 10:00:00 +0530",
          "Authentication-Results": "mx.google.com; spf=pass; dkim=pass; dmarc=pass"},
    "b": {"From": "Recruiting <jobs@stripe.com>", "Subject": "Your application", "Date": "Wed, 16 Dec 2026 11:00:00 +0530"},
    "c": {"From": "Win <prize@lotto.example>", "Subject": "You won a prize", "Date": "Wed, 16 Dec 2026 12:00:00 +0530"},
    "d": {"From": "HR <hr@fake-corp.example>", "Subject": "Internship offer - click now", "Date": "Wed, 16 Dec 2026 12:30:00 +0530"},
    "e": {"From": "Prof Rao <rao@iitkgp.ac.in>", "Subject": "urgent", "Date": "Wed, 16 Dec 2026 13:00:00 +0530",
          "Authentication-Results": "mx.google.com; spf=fail; dmarc=fail"},
}


def test_headers_only_and_reasons(conn):
    g = FakeGmail(SPAM)
    out = SW.check(conn, g, now=NOW)
    assert out["ok"] and out["scanned"] == 5
    assert all(kw["format"] == "metadata" for name, kw in g.calls if name == "get")       # bodies never fetched
    assert next(kw for name, kw in g.calls if name == "list")["labelIds"] == ["SPAM"]
    by = {i["message_id"]: i for i in out["items"]}
    assert set(by) == {"a", "b", "d", "e"}                                                 # the lottery mail stays out
    assert by["a"]["strength"] == "known" and by["a"]["auth"] == "passed"
    assert by["b"]["strength"] == "watched"
    assert by["d"]["strength"] == "keyword"
    assert by["e"]["auth"] == "failed" and "faked" in by["e"]["reasons"][-1]
    assert [i["message_id"] for i in out["items"]][:2] == ["a", "e"]                       # known first, faked after
    assert by["a"]["gmail_url"].endswith("#spam/ta")


def test_rescued_mail_disappears_and_dismiss(conn):
    SW.check(conn, FakeGmail(SPAM), now=NOW)
    assert SW.dismiss(conn, "d")["ok"]
    assert "d" not in {i["message_id"] for i in SW.listing(conn)["items"]}
    left = {k: v for k, v in SPAM.items() if k != "a"}                                    # you pressed Not spam on a
    out = SW.check(conn, FakeGmail(left), now=NOW + 60)
    assert "a" not in {i["message_id"] for i in out["items"]}
    assert SW.listing(conn, now=NOW + 120)["stale"] is False
    assert SW.listing(conn, now=NOW + 13 * 3600)["stale"] is True


def test_whatsapp_summary_never_carries_subjects(conn):
    out = SW.check(conn, FakeGmail(SPAM), now=NOW)
    text = SW.summary(out)
    assert "rao@iitkgp.ac.in" in text and "jobs@stripe.com" in text
    assert "project" not in text and "application" not in text and "click" not in text
    assert SW.summary({"items": [i for i in out["items"] if i["strength"] == "keyword"]}) == ""


def test_offline_is_reported_plainly(conn):
    class Broken(FakeGmail):
        def list(self, **kw):
            raise OSError("no network")
    out = SW.check(conn, Broken({}), now=NOW)
    assert out == {"ok": False, "error": "Could not read your Spam folder just now."}
    assert json.loads(json.dumps(SW.listing(conn)))["last_error"] == "OSError"

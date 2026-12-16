"""A small stand-in for the Gmail API, so tests never touch a real account."""
import base64

import httplib2
from googleapiclient.errors import HttpError


def b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def make_message(mid, thread, subject, body, sender="Asha Rao <asha@example.com>",
                 ts=1765000000, labels=("INBOX",), html=False, to="me@example.com",
                 extra_headers=None):
    part = {"mimeType": "text/html" if html else "text/plain", "body": {"data": b64(body)}}
    return {
        "id": mid, "threadId": thread, "internalDate": str(ts * 1000),
        "labelIds": list(labels), "snippet": body[:50],
        "payload": {
            "mimeType": "multipart/alternative",
            "headers": [
                {"name": "From", "value": sender},
                {"name": "To", "value": to},
                {"name": "Subject", "value": subject},
            ] + [{"name": k, "value": v} for k, v in (extra_headers or {}).items()],
            "parts": [part, {"mimeType": "application/pdf", "filename": "cv.pdf",
                       "body": {"attachmentId": "a1", "size": 52000}}],
        },
    }


def http_error(status: int) -> HttpError:
    return HttpError(httplib2.Response({"status": status}), b"error")


class _Call:
    def __init__(self, fn):
        self.fn = fn

    def execute(self):
        return self.fn()


class FakeGmail:
    def __init__(self, messages, history_id="100"):
        self.store = {m["id"]: m for m in messages}
        self.history_id = history_id
        self.records = []          # history records returned to incremental sync
        self.history_expired = False
        self.get_calls = 0

    # gmail.users(), .messages() and .history() all return self
    def users(self):
        return self

    def messages(self):
        return self

    def history(self):
        return self

    def getProfile(self, userId):
        return _Call(lambda: {"historyId": self.history_id, "emailAddress": "me@example.com"})
    def list(self, userId, q=None, pageToken=None, maxResults=100, **kw):
        if "startHistoryId" in kw:
            return self._history_list()
        ids = sorted(self.store)
        start = int(pageToken or 0)
        page = ids[start:start + maxResults]
        nxt = start + maxResults
        resp = {"messages": [{"id": i} for i in page]}
        if nxt < len(ids):
            resp["nextPageToken"] = str(nxt)
        return _Call(lambda: resp)

    def get(self, userId, id, format="full"):
        def run():
            self.get_calls += 1
            if id not in self.store:
                raise http_error(404)
            m = self.store[id]
            return m if format == "full" else {"id": id, "labelIds": m["labelIds"]}
        return _Call(run)

    def _history_list(self):
        def run():
            if self.history_expired:
                raise http_error(404)
            return {"history": self.records, "historyId": self.history_id}
        return _Call(run)
"""Build and send one approved draft through the Gmail API.

Replies carry In-Reply-To / References headers and the Gmail threadId, so they
appear in the same conversation for both sides.
"""
import base64
from email.message import EmailMessage


def build_raw(draft: dict) -> dict:
    msg = EmailMessage()
    msg["To"] = draft["to_addrs"]
    if draft.get("cc_addrs"):
        msg["Cc"] = draft["cc_addrs"]
    msg["Subject"] = draft["subject"]
    if draft.get("in_reply_to"):
        msg["In-Reply-To"] = draft["in_reply_to"]
        msg["References"] = draft["in_reply_to"]
    msg.set_content(draft["body"])
    body = {"raw": base64.urlsafe_b64encode(msg.as_bytes()).decode()}
    if draft.get("thread_id"):
        body["threadId"] = draft["thread_id"]
    return body


def send(gmail, draft: dict) -> str:
    sent = gmail.users().messages().send(userId="me", body=build_raw(draft)).execute()
    return sent["id"]
"""Copy Gmail into the local index.

First run: a full sync of messages matching SYNC_QUERY, up to max_messages.
Later runs: an incremental sync using Gmail's history API, which lists only
what changed since the saved historyId. If that id is too old, Gmail answers
404 and we fall back to a full sync.

Run from backend/:  python -m app.ingestion.sync --max 500
"""
import argparse
import logging
import sys

from googleapiclient.errors import HttpError

from app.core import config
from app.ingestion.parser import parse_message
from app.storage import repository as repo
from app.storage.db import connect

log = logging.getLogger("sync")


def _fetch_full(gmail, msg_id: str) -> dict:
    return gmail.users().messages().get(userId="me", id=msg_id, format="full").execute()


def full_sync(gmail, conn, max_messages: int, query: str) -> dict:
    # Save the starting point first, so changes made during a long sync are
    # still picked up by the next incremental run.
    profile = gmail.users().getProfile(userId="me").execute()
    start_history = profile["historyId"]
    if profile.get("emailAddress"):
        repo.set_state(conn, "my_email", profile["emailAddress"].lower())
    added = skipped = 0
    page_token = None
    while added + skipped < max_messages:
        resp = gmail.users().messages().list(
            userId="me", q=query, pageToken=page_token,
            maxResults=min(100, max_messages - added - skipped),
        ).execute()
        for ref in resp.get("messages", []):
            if repo.has_message(conn, ref["id"]):
                skipped += 1
                continue
            repo.save_parsed(conn, parse_message(_fetch_full(gmail, ref["id"])))
            added += 1
            if added % 25 == 0:
                conn.commit()
                log.info("synced %d messages", added)
        page_token = resp.get("nextPageToken")
        if not page_token:
            break
    repo.set_state(conn, "history_id", str(start_history))
    conn.commit()
    return {"mode": "full", "added": added, "skipped": skipped, "updated": 0, "deleted": 0}


def incremental_sync(gmail, conn, history_id: str) -> dict:
    added_ids, relabel_ids, deleted_ids = set(), set(), set()
    latest = history_id
    page_token = None
    while True:
        resp = gmail.users().history().list(
            userId="me", startHistoryId=history_id, pageToken=page_token,
            historyTypes=["messageAdded", "messageDeleted", "labelAdded", "labelRemoved"],
        ).execute()
        latest = resp.get("historyId", latest)
        for h in resp.get("history", []):
            added_ids.update(m["message"]["id"] for m in h.get("messagesAdded", []))
            deleted_ids.update(m["message"]["id"] for m in h.get("messagesDeleted", []))
            for key in ("labelsAdded", "labelsRemoved"):
                relabel_ids.update(m["message"]["id"] for m in h.get(key, []))
        page_token = resp.get("nextPageToken")
        if not page_token:
            break

    added = updated = deleted = 0
    for msg_id in added_ids - deleted_ids:
        try:
            added += repo.save_parsed(conn, parse_message(_fetch_full(gmail, msg_id)))
        except HttpError as e:
            if e.resp.status != 404:  # 404: deleted before we fetched it
                raise
    for msg_id in relabel_ids - added_ids - deleted_ids:
        if repo.has_message(conn, msg_id):
            try:
                meta = gmail.users().messages().get(userId="me", id=msg_id, format="minimal").execute()
            except HttpError as e:
                if e.resp.status == 404:
                    continue
                raise
            repo.update_labels(conn, msg_id, meta.get("labelIds", []))
            updated += 1
    for msg_id in deleted_ids:
        deleted += repo.delete_message(conn, msg_id)

    repo.set_state(conn, "history_id", str(latest))
    conn.commit()
    return {"mode": "incremental", "added": added, "skipped": 0, "updated": updated, "deleted": deleted}

def sync_mailbox(gmail, conn, max_messages: int = 300, query: str | None = None) -> dict:
    if repo.get_state(conn, "my_email") is None:          # databases synced before this field existed
        address = gmail.users().getProfile(userId="me").execute().get("emailAddress")
        if address:
            repo.set_state(conn, "my_email", address.lower())
    history_id = repo.get_state(conn, "history_id")
    if history_id:
        try:
            result = incremental_sync(gmail, conn, history_id)
        except HttpError as e:
            if e.resp.status != 404:
                raise
            log.warning("history id expired; running a full sync")
            result = full_sync(gmail, conn, max_messages, query or config.SYNC_QUERY)
    else:
        result = full_sync(gmail, conn, max_messages, query or config.SYNC_QUERY)
    result.update(repo.counts(conn))
    return result


def main() -> None:
    from app.services.gmail_client import get_gmail

    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(message)s")
    ap = argparse.ArgumentParser(description="Sync Gmail into the local index")
    ap.add_argument("--max", type=int, default=500, help="most messages to fetch on a full sync")
    ap.add_argument("--query", default=None, help="Gmail search for the full sync")
    args = ap.parse_args()
    conn = connect()
    try:
        print(sync_mailbox(get_gmail(), conn, args.max, args.query))
    finally:
        conn.close()


if __name__ == "__main__":
    main()
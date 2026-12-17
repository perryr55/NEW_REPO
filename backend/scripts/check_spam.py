"""Hermes cron script (no LLM): look for real mail that Gmail filed as Spam.

Reads headers only (never bodies) and prints a short list when someone you
know, or a company you watch, landed in Spam. Prints nothing otherwise, which
is a silent tick (no WhatsApp message). Rescuing stays with you: open Gmail and
press "Not spam"; the next sync reads it like any other mail.

Copy to ~/.hermes/scripts/ and create the job:
    hermes cron create "0 */6 * * *" --no-agent --script check_spam.py \
      --interpreter /Users/swastika/Projects/hermes-personal-agent/backend/.venv/bin/python \
      --deliver whatsapp --name "Spam rescue"
"""
import os
import sys
from pathlib import Path

BACKEND = Path(os.getenv("HPA_BACKEND", "~/Projects/hermes-personal-agent/backend")).expanduser()
sys.path.insert(0, str(BACKEND))

from app.reply import spam_watch  # noqa: E402
from app.services import audit  # noqa: E402
from app.services.gmail_client import GmailNotConfigured, get_gmail  # noqa: E402
from app.storage.db import connect  # noqa: E402


def main() -> int:
    try:
        gmail = get_gmail()
    except GmailNotConfigured as e:
        print(f"Spam rescue could not run: {e}")
        return 1
    conn = connect()
    try:
        result = spam_watch.check(conn, gmail)
        audit.log("spam_check_script", scanned=result.get("scanned", 0), flagged=len(result.get("items", [])), ok=result["ok"])
        text = spam_watch.summary(result) if result["ok"] else ""
        if text:
            print(text)
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

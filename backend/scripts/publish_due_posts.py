"""Hermes cron script (no LLM): publish LinkedIn posts the user approved for now.

Copy to ~/.hermes/scripts/ and create the job (see the linkedin-posts skill):
    hermes cron create "every 15m" --no-agent --script publish_due_posts.py \
      --interpreter /Users/swastika/Projects/hermes-personal-agent/backend/.venv/bin/python \
      --deliver whatsapp --name "LinkedIn publisher"

Prints one line per post published, failed or missed. Otherwise it prints
nothing, which is a silent tick (no message). A post held by the daily limit
stays scheduled without a message.
"""
import os
import sys
from pathlib import Path

BACKEND = Path(os.getenv("HPA_BACKEND", "~/Projects/hermes-personal-agent/backend")).expanduser()
sys.path.insert(0, str(BACKEND))

from app.social import posts as P  # noqa: E402
from app.storage.db import connect  # noqa: E402


def main() -> int:
    conn = connect()
    try:
        for p in P.publish_due(conn):
            if p["status"] == "published":
                print(f"Posted on LinkedIn (#{p['id']}): {p['url']}")
            elif p["status"] == "failed":
                print(f"LinkedIn post #{p['id']} was not posted: {p['error']}")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
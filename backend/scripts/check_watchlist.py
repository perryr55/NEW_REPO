"""Hermes cron script (no LLM): check the watched companies' job boards
(Greenhouse, Lever, Ashby) and register new relevant openings.

Copy to ~/.hermes/scripts/ and create the job (see the opportunity-scout skill):
    hermes cron create "0 7 * * *" --no-agent --script check_watchlist.py \
      --interpreter /Users/swastika/Projects/hermes-personal-agent/backend/.venv/bin/python \
      --deliver whatsapp --name "Watchlist check"

Prints the new openings (and any board it could not reach). Prints nothing
when there is nothing new, which is a silent tick (no message).
"""
import os
import sys
from pathlib import Path

BACKEND = Path(os.getenv("HPA_BACKEND", "~/Projects/hermes-personal-agent/backend")).expanduser()
sys.path.insert(0, str(BACKEND))

from app.career import ats  # noqa: E402
from app.services import audit  # noqa: E402
from app.storage.db import connect  # noqa: E402


def main() -> int:
    conn = connect()
    try:
        result = ats.check(conn)
        audit.log("watchlist_check", checked=result["checked"], new=len(result["new"]), errors=len(result["errors"]))
        text = ats.summary(result)
        if text:
            print(text)
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

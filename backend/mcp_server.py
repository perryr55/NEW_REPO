"""MCP server that Hermes starts as a subprocess and talks to over stdin/stdout.

Never print() here: stdout carries the protocol. Log to stderr instead.
"""
import logging
import sys

from fastmcp import FastMCP

from app.services.status import system_status

logging.basicConfig(stream=sys.stderr, level=logging.INFO)

mcp = FastMCP("email_intelligence")


@mcp.tool
def email_system_status() -> dict:
    """Check the personal email system: Gmail sign-in and permissions,
    the local embedding model, and how many emails are indexed.
    Use this when asked whether email search is ready or working."""
    return system_status()


@mcp.tool
def sync_mailbox(max_messages: int = 100) -> dict:
    """Fetch new, changed and deleted Gmail messages into the local index.
    Call this before searching if the user mentions a recent email.
    After the first sync it only fetches changes, so it is quick.
    max_messages caps a first-time sync (1-300)."""
    from app.ingestion.sync import sync_mailbox as run_sync
    from app.services.gmail_client import GmailNotConfigured, get_gmail
    from app.storage.db import connect

    max_messages = max(1, min(max_messages, 300))
    try:
        gmail = get_gmail()
    except GmailNotConfigured as e:
        return {"ok": False, "error": str(e)}
    conn = connect()
    try:
        return {"ok": True, **run_sync(gmail, conn, max_messages=max_messages)}
    finally:
        conn.close()


if __name__ == "__main__":
    mcp.run(transport="stdio", show_banner=False)
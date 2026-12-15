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
    the local embedding model, and whether the email index exists.
    Use this when asked whether email search is ready or working."""
    return system_status()


if __name__ == "__main__":
    mcp.run(transport="stdio", show_banner=False)
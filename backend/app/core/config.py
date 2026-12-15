"""Paths and settings in one place.

Paths are worked out from this file's location, not from the shell, because
Hermes starts the MCP server with only a few safe environment variables.
"""
import os
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_DIR = BACKEND_DIR.parent

SECRETS_DIR = Path(os.getenv("SECRETS_DIR", REPO_DIR / "secrets"))
CLIENT_FILE = SECRETS_DIR / "client_secret.json"
TOKEN_FILE = Path(os.getenv("GOOGLE_TOKEN_FILE", SECRETS_DIR / "gmail_token.json"))

DATA_DIR = Path(os.getenv("DATA_DIR", BACKEND_DIR / "data"))
DB_FILE = DATA_DIR / "email_index.db"

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
EMBED_MODEL = os.getenv("EMBED_MODEL", "bge-m3")

GMAIL_READ = "https://www.googleapis.com/auth/gmail.readonly"
GMAIL_SEND = "https://www.googleapis.com/auth/gmail.send"
GMAIL_SCOPES = [GMAIL_READ, GMAIL_SEND]
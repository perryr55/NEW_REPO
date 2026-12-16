"""Gmail API client for background jobs. Never opens a browser: sign in once
with gmail_quickstart.py, and this reuses and refreshes the saved token."""
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from app.core import config


class GmailNotConfigured(RuntimeError):
    pass


def get_gmail():
    if not config.TOKEN_FILE.exists():
        raise GmailNotConfigured("No Gmail token. Run: python gmail_quickstart.py")
    creds = Credentials.from_authorized_user_file(str(config.TOKEN_FILE))
    if not creds.valid:
        if not (creds.expired and creds.refresh_token):
            raise GmailNotConfigured("Gmail token invalid. Delete it and rerun gmail_quickstart.py")
        creds.refresh(Request())
        config.TOKEN_FILE.write_text(creds.to_json())
    return build("gmail", "v1", credentials=creds, cache_discovery=False)
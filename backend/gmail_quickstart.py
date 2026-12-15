
"""Step 2 check: Sign in to Gmail with OAuth and retrieve five email subjects."""

import os
from pathlib import Path

from google.auth.transport.requests import Request
from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError


# Gmail permissions: read-only for initial testing
SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
]

# Locate credential files
SECRETS = Path(__file__).resolve().parent.parent / "secrets"
CLIENT_FILE = SECRETS / "client_secret.json"
TOKEN_FILE = SECRETS / "gmail_token.json"


def get_credentials() -> Credentials:
    """Load, refresh or obtain Gmail OAuth credentials."""

    creds = None

    # Ensure private file permissions for newly created files
    os.umask(0o077)

    # Check whether the OAuth client file exists
    if not CLIENT_FILE.is_file():
        raise FileNotFoundError(
            f"OAuth credentials not found at: {CLIENT_FILE}"
        )

    # Load previously saved credentials
    if TOKEN_FILE.exists():
        try:
            saved_creds = Credentials.from_authorized_user_file(
                str(TOKEN_FILE)
            )

            if set(saved_creds.scopes or []) == set(SCOPES):
                creds = saved_creds
            else:
                print("OAuth permissions changed. Sign-in required.")

        except (ValueError, OSError):
            print("Saved credentials could not be loaded.")

    # Reuse valid credentials
    if creds and creds.valid:
        TOKEN_FILE.chmod(0o600)
        print("Using existing Gmail credentials.")
        return creds

    # Refresh expired credentials
    if creds and creds.expired and creds.refresh_token:
        try:
            print("Refreshing Gmail access token...")
            creds.refresh(Request())

        except RefreshError:
            print("Refresh token expired or revoked.")
            print("Starting a new Google sign-in...")
            creds = None

    # Start browser-based OAuth if required
    if not creds or not creds.valid:
        print("Opening Google authentication in your browser...")

        flow = InstalledAppFlow.from_client_secrets_file(
            str(CLIENT_FILE),
            SCOPES,
        )

        creds = flow.run_local_server(
            host="localhost",
            port=0,
            access_type="offline",
            prompt="consent",
        )

    # Save credentials securely
    TOKEN_FILE.write_text(
        creds.to_json(),
        encoding="utf-8",
    )

    TOKEN_FILE.chmod(0o600)

    print("OAuth credentials saved securely.")

    return creds


def main() -> None:
    """Authenticate and retrieve email subjects."""

    try:
        print("=" * 50)
        print("HERMES PERSONAL AGENT - GMAIL TEST")
        print("=" * 50)

        # Establish authenticated Gmail connection
        gmail = build(
            "gmail",
            "v1",
            credentials=get_credentials(),
        )

        # Verify authenticated account
        me = gmail.users().getProfile(
            userId="me"
        ).execute()

        print("\nGmail authentication successful!")
        print("Signed in as:", me["emailAddress"])

        # Retrieve up to five messages
        msgs = gmail.users().messages().list(
            userId="me",
            maxResults=5,
        ).execute()

        messages = msgs.get("messages", [])

        # Handle an empty mailbox
        if not messages:
            print("\nNo emails found in the mailbox.")
            return

        print("\nRetrieved email subjects:")
        print("-" * 50)

        # Retrieve subject metadata for each email
        for index, message in enumerate(messages, start=1):

            full = gmail.users().messages().get(
                userId="me",
                id=message["id"],
                format="metadata",
                metadataHeaders=["Subject"],
            ).execute()

            headers = {
                h["name"].lower(): h["value"]
                for h in full.get("payload", {}).get("headers", [])
            }

            subject = headers.get("subject", "(No subject)")

            print(f"{index}. {subject}")

        print("-" * 50)
        print(f"Successfully retrieved {len(messages)} emails.")
        print("Gmail integration test passed.")

    except FileNotFoundError as error:
        print("\nMissing credentials:", error)

    except HttpError as error:
        print("\nGmail API error:", error.resp.status)
        print("Check Gmail API permissions and configuration.")

    except Exception as error:
        print("\nUnexpected error:", type(error).__name__)
        print("Check your credentials and network connection.")


if __name__ == "__main__":
    main()

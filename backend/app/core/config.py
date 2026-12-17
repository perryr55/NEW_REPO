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
CALENDAR_EVENTS = "https://www.googleapis.com/auth/calendar.events"
GMAIL_SCOPES = [GMAIL_READ, GMAIL_SEND]
GOOGLE_SCOPES = [GMAIL_READ, GMAIL_SEND, CALENDAR_EVENTS]

# Ingestion
SYNC_QUERY = os.getenv("SYNC_QUERY", "newer_than:365d")  # Gmail search syntax for the first sync
MAX_BODY_CHARS = 12000   # searchable text cap for very long newsletters; long emails become several chunks
RAW_BODY_CHARS = 100000  # original text kept for display and evidence checks

# Retrieval
DISPLAY_TZ = os.getenv("DISPLAY_TZ", "Asia/Kolkata")
EMBED_BATCH = 32
EMBED_TIMEOUT = 120      # seconds per batch; the first call also loads the model

# Sending (always behind human approval)
MAX_SENDS_PER_HOUR = 10
MAX_RECIPIENTS = 5
MAX_DRAFT_BODY_CHARS = 10000
AUDIT_LOG = DATA_DIR / "audit.jsonl"

# Priority inbox
CLASSIFIER_TEMPERATURE = 0.02   # softmax temperature over cosine similarities (calibrated in evaluation)

# Deadlines and calendar
CALENDAR_ID = "primary"
ICS_FILE = DATA_DIR / "deadlines.ics"

# Candidate profile (8d)
CV_ALLOWED_DIRS = [Path(p).expanduser() for p in os.getenv(
    "CV_ALLOWED_DIRS", f"~/Downloads:~/Documents:~/Desktop:{DATA_DIR / 'cv'}").split(":") if p]
CV_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}
MAX_CV_BYTES = 5 * 1024 * 1024
MAX_CV_CHARS = 30000
MAX_CV_PAGES = 10
CV_STORE = DATA_DIR / "cv"                         # private copies of the CVs the user chose
GITHUB_API = "https://api.github.com"
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "")      # optional: raises the limit from 60 to 5000 requests/hour

# Matching (8d-2). Starting weights, not learned: re-tune on your ratings in evaluation.
MATCH_WEIGHTS = {"skills": 0.45, "evidence": 0.25, "interest": 0.15, "preferences": 0.15}
MATCH_BANDS = [(70, "strong"), (50, "good"), (0, "stretch")]

# Cover letters (8d-3): saved files go here (inside data/, which git ignores, unless you set LETTERS_DIR).
LETTERS_DIR = Path(os.getenv("LETTERS_DIR", DATA_DIR / "letters")).expanduser()

# LinkedIn (posting on the user's behalf, always behind approval)
LINKEDIN_APP_FILE = SECRETS_DIR / "linkedin_app.json"      # {"client_id": ..., "client_secret": ...}
LINKEDIN_TOKEN_FILE = SECRETS_DIR / "linkedin_token.json"
LINKEDIN_REDIRECT = os.getenv("LINKEDIN_REDIRECT", "http://localhost:8765/linkedin/callback")
LINKEDIN_SCOPES = ["openid", "profile", "w_member_social"]
MAX_POST_CHARS = 3000
MAX_POSTS_PER_DAY = 3

# W1 career pipeline: web and job-board discovery, research lane, tracker
OPENALEX_FILE = SECRETS_DIR / "openalex.json"          # optional {"api_key": "...", "mailto": "you@..."}
OPENALEX_API = "https://api.openalex.org"
OPENALEX_YEARS = 3                                     # "recent work" window for professors
RESEARCH_ENQUIRIES_PER_WEEK = 3                        # cold research emails prepared per 7 days
WEB_FETCH_BYTES = 3 * 1024 * 1024
WEB_TEXT_CHARS = 20000                                 # posting text kept for extraction and quote checks
ATS_TITLE_WORDS = ["intern", "internship", "summer", "trainee", "graduate", "research", "student", "co-op"]
DISCOVERY_REPEAT_DAYS = 3                              # do not re-run the same web query within this window
FOLLOW_UP_DAYS = 10                                    # applied this long ago with no news: suggest a follow-up
SPAM_CHECK_HOURS = 12   # recheck Spam when the last check is older than this

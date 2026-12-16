"""Health checks for each part of the email system. Never returns secrets."""
import json
import urllib.request

from app.core import config


def gmail_status() -> dict:
    if not config.TOKEN_FILE.exists():
        return {"token": False, "can_read": False, "can_send": False, "can_calendar": False}
    try:
        scopes = set(json.loads(config.TOKEN_FILE.read_text()).get("scopes", []))
    except (OSError, ValueError):
        return {"token": True, "can_read": False, "can_send": False, "can_calendar": False,
                "error": "token file unreadable"}
    return {
        "token": True,
        "can_read": config.GMAIL_READ in scopes,
        "can_send": config.GMAIL_SEND in scopes,
        "can_calendar": config.CALENDAR_EVENTS in scopes,
    }

def ollama_status(timeout: float = 1.5) -> dict:
    try:
        with urllib.request.urlopen(f"{config.OLLAMA_URL}/api/tags", timeout=timeout) as r:
            names = [m.get("name", "") for m in json.load(r).get("models", [])]
    except Exception:
        return {"running": False, "embed_model": False}
    has_model = any(n.split(":")[0] == config.EMBED_MODEL for n in names)
    return {"running": True, "embed_model": has_model}


def index_status() -> dict:
    if not config.DB_FILE.exists():
        return {"exists": False, "synced": False}
    from app.storage import repository as repo
    from app.storage.db import connect

    conn = connect()
    try:
        return {
            "exists": True,
            "synced": repo.get_state(conn, "history_id") is not None,
            **repo.counts(conn),
        }
    finally:
        conn.close()


def system_status() -> dict:
    return {
        "system": "Personal Email Intelligence",
        "gmail": gmail_status(),
        "ollama": ollama_status(),
        "index": index_status(),
        "rag_implemented": False,
    }
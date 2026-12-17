"""Public-web HTTP for the career tools: http(s) to public addresses only
(redirects re-checked), certificates verified against the Mac's trust store,
size and time limits. Tests replace `OPENER` with a fake."""
import json
import re
import socket
import ssl
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from app.core import config
from app.reading.items import _CheckedRedirect, safe_url

UA = "Mozilla/5.0 (personal career assistant; Hermes Desk)"
OPENER = None          # tests: a callable(url, headers) -> (status, content_type, bytes, final_url)


class FetchError(Exception):
    pass


def _ssl_context() -> ssl.SSLContext:
    try:
        import truststore
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except ImportError:
        return ssl.create_default_context()


def _real_open(url: str, headers: dict) -> tuple[int, str, bytes, str]:
    host = urlsplit(url).hostname
    if urlsplit(url).scheme not in ("http", "https") or not host:
        raise FetchError("Only http(s) addresses can be fetched.")
    try:
        socket.getaddrinfo(host, None)
    except socket.gaierror as e:
        raise FetchError(f"Could not reach {host}: no internet connection or the name does not resolve.") from e
    if not safe_url(url):
        raise FetchError("Only public addresses can be fetched (local and private networks are refused).")
    opener = urllib.request.build_opener(_CheckedRedirect, urllib.request.HTTPSHandler(context=_ssl_context()))
    req = urllib.request.Request(url, headers={"User-Agent": UA, **headers})
    try:
        with opener.open(req, timeout=20) as resp:
            body = resp.read(config.WEB_FETCH_BYTES + 1)[:config.WEB_FETCH_BYTES]
            return resp.status, resp.headers.get("Content-Type", ""), body, resp.geturl()
    except urllib.error.HTTPError as e:
        raise FetchError(f"{url} answered {e.code}.") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise FetchError(f"Could not reach {url}: {getattr(e, 'reason', e)}") from e


def get(url: str, accept: str = "text/html,text/plain,application/json") -> tuple[str, str, str]:
    """(content_type, text, final_url)."""
    status, ctype, body, final = (OPENER or _real_open)(url, {"Accept": accept})
    if status >= 400:
        raise FetchError(f"{url} answered {status}.")
    m = re.search(r"charset=([\w-]+)", ctype or "")
    return ctype or "", body.decode(m.group(1) if m else "utf-8", "replace"), final


def get_json(url: str) -> dict | list:
    ctype, text, _ = get(url, "application/json")
    try:
        return json.loads(text)
    except ValueError as e:
        raise FetchError(f"{url} did not return JSON.") from e

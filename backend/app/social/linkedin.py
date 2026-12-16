"""LinkedIn through its official API: sign-in once, then posts on the user's behalf.

What the official API allows a personal app (self-serve products "Sign In with
LinkedIn using OpenID Connect" and "Share on LinkedIn"): read your own name and
member id, and create posts as you (scope w_member_social). It does not allow
reading your feed, messages, connections or job listings; that needs partner
access. Scraping those breaks LinkedIn's terms and risks the account, so this
module does only what the API allows.

Tokens last 60 days and self-serve apps get no refresh token: after that the
user signs in again (python -m app.social.linkedin_login). The token file is
created owner-only (0600) in secrets/, which git ignores.
"""
import json
import os
import ssl
import time
import urllib.error
import urllib.request
from datetime import datetime
from urllib.parse import urlencode

from app.core import config

AUTH_URL = "https://www.linkedin.com/oauth/v2/authorization"
TOKEN_URL = "https://www.linkedin.com/oauth/v2/accessToken"
USERINFO_URL = "https://api.linkedin.com/v2/userinfo"
POSTS_URL = "https://api.linkedin.com/rest/posts"
EXPIRY_WARN_DAYS = 7

_open = urllib.request.urlopen      # replaced in tests


class LinkedInError(RuntimeError):
    pass


class LinkedInNotConfigured(LinkedInError):
    pass


def api_version(now: float | None = None) -> str:
    """LinkedIn-Version header, YYYYMM. LinkedIn supports each monthly version
    for about a year, so two months back is always live and never too new.
    Set LINKEDIN_VERSION to pin one."""
    if os.getenv("LINKEDIN_VERSION"):
        return os.environ["LINKEDIN_VERSION"]
    d = datetime.fromtimestamp(now or time.time())
    y, m = d.year, d.month - 2
    if m <= 0:
        y, m = y - 1, m + 12
    return f"{y}{m:02d}"


def load_app() -> dict:
    try:
        app = json.loads(config.LINKEDIN_APP_FILE.read_text())
    except (OSError, ValueError):
        raise LinkedInNotConfigured(
            f"No LinkedIn app settings. Create {config.LINKEDIN_APP_FILE} with your app's "
            '{"client_id": "...", "client_secret": "..."} (Developer Portal -> your app -> Auth).')
    if not app.get("client_id") or not app.get("client_secret"):
        raise LinkedInNotConfigured(f"{config.LINKEDIN_APP_FILE} needs client_id and client_secret.")
    return app


def auth_url(state: str, redirect: str | None = None) -> str:
    return AUTH_URL + "?" + urlencode({
        "response_type": "code", "client_id": load_app()["client_id"],
        "redirect_uri": redirect or config.LINKEDIN_REDIRECT, "state": state,
        "scope": " ".join(config.LINKEDIN_SCOPES)})

def _ssl_context() -> ssl.SSLContext:
    """Verify LinkedIn's certificate against the certificates the Mac trusts
    (Keychain, via truststore), the same ones the browser uses. python.org's
    Python otherwise uses its own, often missing or outdated, list. Verification
    is never switched off."""
    try:
        import truststore
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except ImportError:
        return ssl.create_default_context()


def _request(req: urllib.request.Request) -> tuple[int, dict, dict]:
    try:
        with _open(req, timeout=20, context=_ssl_context()) as resp:
            body = resp.read().decode() or "{}"
            return resp.status, dict(resp.headers), json.loads(body)
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read().decode() or "{}")
        except ValueError:
            detail = {}
        raise LinkedInError(_explain(e.code, detail)) from None
    except urllib.error.URLError as e:
        raise LinkedInError(f"Could not reach LinkedIn: {e.reason}") from None


def _explain(code: int, detail: dict) -> str:
    msg = detail.get("message") or detail.get("error_description") or detail.get("error") or ""
    if code == 401:
        return "LinkedIn refused the sign-in (expired or revoked). Run: python -m app.social.linkedin_login"
    if code == 403:
        return ("LinkedIn says this app may not do that. Check that the app has the 'Share on LinkedIn' and "
                f"'Sign In with LinkedIn using OpenID Connect' products. ({msg})")
    if code == 426 or "VERSION" in str(msg).upper():
        return f"LinkedIn rejected API version {api_version()}; set LINKEDIN_VERSION to a current YYYYMM. ({msg})"
    if code == 429:
        return "LinkedIn rate limit reached; try again later."
    return f"LinkedIn error {code}: {msg or 'no detail'}"


def exchange(code: str, redirect: str | None = None) -> dict:
    app = load_app()
    data = urlencode({"grant_type": "authorization_code", "code": code, "client_id": app["client_id"],
                      "client_secret": app["client_secret"],
                      "redirect_uri": redirect or config.LINKEDIN_REDIRECT}).encode()
    _, _, tok = _request(urllib.request.Request(TOKEN_URL, data=data, method="POST", headers={
        "Content-Type": "application/x-www-form-urlencoded"}))
    if "access_token" not in tok:
        raise LinkedInError("LinkedIn returned no access token.")
    return tok


def userinfo(access_token: str) -> dict:
    _, _, info = _request(urllib.request.Request(USERINFO_URL, headers={
        "Authorization": f"Bearer {access_token}"}))
    if not info.get("sub"):
        raise LinkedInError("LinkedIn did not return your member id (is the OpenID Connect product added?).")
    return info


def save_token(tok: dict, info: dict, now: float | None = None) -> dict:
    now = now or time.time()
    record = {"access_token": tok["access_token"], "scope": tok.get("scope", ""),
              "expires_at": int(now + int(tok.get("expires_in", 0))), "person_urn": f"urn:li:person:{info['sub']}",
              "name": info.get("name", ""), "connected_at": int(now)}
    path = config.LINKEDIN_TOKEN_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(record, f)
    os.chmod(path, 0o600)
    return record


def load_token() -> dict | None:
    try:
        return json.loads(config.LINKEDIN_TOKEN_FILE.read_text())
    except (OSError, ValueError):
        return None


def status(now: float | None = None) -> dict:
    now = now or time.time()
    try:
        load_app()
        app_ok = True
    except LinkedInNotConfigured:
        app_ok = False
    tok = load_token()
    if not tok:
        return {"connected": False, "app_configured": app_ok,
                "next": "Run: python -m app.social.linkedin_login" if app_ok else
                f"Create {config.LINKEDIN_APP_FILE.name} in secrets/, then run python -m app.social.linkedin_login"}
    days = (tok["expires_at"] - now) / 86400
    out = {"connected": days > 0, "name": tok.get("name"), "days_left": max(0, int(days)),
           "can_post": days > 0 and "w_member_social" in tok.get("scope", ""), "api_version": api_version(now)}
    if days <= 0:
        out["next"] = "The LinkedIn sign-in expired. Run: python -m app.social.linkedin_login"
    elif days <= EXPIRY_WARN_DAYS:
        out["warning"] = f"LinkedIn sign-in expires in {int(days)} days; run python -m app.social.linkedin_login soon."
    return out


def create_post(commentary: str, now: float | None = None) -> str:
    """Publish a text post as the signed-in member. `commentary` must already be
    in little text format. Returns the post's URN."""
    tok = load_token()
    if not tok or tok["expires_at"] <= (now or time.time()):
        raise LinkedInError("Not signed in to LinkedIn (or the sign-in expired). Run: python -m app.social.linkedin_login")
    body = {"author": tok["person_urn"], "commentary": commentary, "visibility": "PUBLIC",
            "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [],
                             "thirdPartyDistributionChannels": []},
            "lifecycleState": "PUBLISHED", "isReshareDisabledByAuthor": False}
    _, headers, _ = _request(urllib.request.Request(POSTS_URL, data=json.dumps(body).encode(), method="POST", headers={
        "Authorization": f"Bearer {tok['access_token']}", "Content-Type": "application/json",
        "LinkedIn-Version": api_version(now), "X-Restli-Protocol-Version": "2.0.0"}))
    urn = next((v for k, v in headers.items() if k.lower() == "x-restli-id"), "")
    if not urn:
        raise LinkedInError("LinkedIn accepted the request but returned no post id; check your profile before retrying.")
    return urn


def post_url(urn: str) -> str:
    return f"https://www.linkedin.com/feed/update/{urn}/"
"""Sign in to LinkedIn once (run from backend/, in a terminal):

    python -m app.social.linkedin_login            # local callback on localhost:8765
    python -m app.social.linkedin_login --paste    # if your app's redirect URL is not localhost

Opens LinkedIn's consent page in your browser. After you allow it, LinkedIn
sends the browser back to the redirect URL with a one-time code, which is
exchanged for a 60-day token saved to secrets/linkedin_token.json (owner-only).
The `state` value is checked so a code from someone else's sign-in is refused.
"""
import argparse
import http.server
import secrets
import sys
import threading
import webbrowser
from urllib.parse import parse_qs, urlsplit

from app.core import config
from app.social import linkedin as LI


def _parse(url: str, state: str) -> str:
    q = parse_qs(urlsplit(url.strip()).query)
    if q.get("error"):
        raise LI.LinkedInError(f"LinkedIn: {q.get('error_description', q['error'])[0]}")
    if q.get("state", [""])[0] != state:
        raise LI.LinkedInError("The state value does not match this sign-in; start again.")
    if not q.get("code"):
        raise LI.LinkedInError("No code in that URL.")
    return q["code"][0]


def _wait_for_callback(redirect: str, state: str, timeout: int = 300) -> str:
    parts = urlsplit(redirect)
    if parts.hostname not in ("localhost", "127.0.0.1"):
        raise LI.LinkedInError("The redirect URL is not on localhost; use --paste.")
    result: dict = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if urlsplit(self.path).path != parts.path:
                self.send_response(404)
                self.end_headers()
                return
            try:
                result["code"] = _parse(self.path, state)
                msg = "Code received. You can close this tab; the terminal finishes the sign-in."
            except LI.LinkedInError as e:
                result["error"] = str(e)
                msg = f"Sign-in failed: {e}"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(msg.encode())

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer((parts.hostname, parts.port or 80), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        for _ in range(timeout * 10):
            if result:
                break
            threading.Event().wait(0.1)
    finally:
        server.shutdown()
    if "error" in result:
        raise LI.LinkedInError(result["error"])
    if "code" not in result:
        raise LI.LinkedInError("No answer from LinkedIn within 5 minutes.")
    return result["code"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Connect your LinkedIn account.")
    ap.add_argument("--paste", action="store_true", help="paste the redirected URL instead of a local callback")
    ap.add_argument("--redirect", default=config.LINKEDIN_REDIRECT, help="the redirect URL registered on your app")
    args = ap.parse_args(argv)
    state = secrets.token_urlsafe(24)
    try:
        url = LI.auth_url(state, args.redirect)
        print("Opening LinkedIn in your browser. If it does not open, visit:\n" + url + "\n")
        webbrowser.open(url)
        if args.paste:
            code = _parse(input("After allowing access, paste the full URL from the address bar:\n> "), state)
        else:
            code = _wait_for_callback(args.redirect, state)
        tok = LI.exchange(code, args.redirect)
        rec = LI.save_token(tok, LI.userinfo(tok["access_token"]))
    except LI.LinkedInError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    s = LI.status()
    print(f"Connected as {rec['name']}. Can post: {s['can_post']}. Sign-in valid for {s['days_left']} days.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
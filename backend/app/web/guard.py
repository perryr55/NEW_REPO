"""Who may call the dashboard API.

The API runs on 127.0.0.1 and can send email after approval, so other web
pages open in the same browser must not be able to call it:
- Host must be localhost or 127.0.0.1 (stops DNS-rebinding pages).
- Every /api call must carry the header X-Desk: 1. A page on another origin
  cannot add a custom header without a CORS preflight, and this server never
  answers preflights, so the browser blocks it.
- If an Origin header is present, it must be the dashboard's own.
Nothing here is a login: anyone who can run programs on your Mac can already
read the database file.
"""
from app.services import audit
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

ALLOWED_HOSTS = {"localhost", "127.0.0.1"}
ALLOWED_ORIGINS = {"http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:8787", "http://127.0.0.1:8787"}


class LocalOnly(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        host = (request.headers.get("host") or "").split(":")[0]
        if host not in ALLOWED_HOSTS:
            return JSONResponse({"error": "This server only answers on localhost."}, status_code=403)
        if request.url.path.startswith("/api/"):
            if request.method == "OPTIONS":
                return JSONResponse({"error": "Cross-origin requests are not allowed."}, status_code=403)
            if request.headers.get("x-desk") != "1":
                return JSONResponse({"error": "Missing X-Desk header."}, status_code=403)
            origin = request.headers.get("origin")
            if origin and origin not in ALLOWED_ORIGINS:
                return JSONResponse({"error": "Origin not allowed."}, status_code=403)
        token = audit.VIA.set("dashboard")
        try:
            return await call_next(request)
        finally:
            audit.VIA.reset(token)

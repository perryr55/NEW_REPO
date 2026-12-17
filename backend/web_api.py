"""The Hermes Desk dashboard: a small local web server for the frontend.

    python web_api.py            # http://127.0.0.1:8787  (serves frontend/dist if built)

During frontend development run `npm run dev` in frontend/ instead; Vite
forwards /api to this server. It listens on 127.0.0.1 only. See
app/web/guard.py for how other web pages are kept out.
"""
import sys
from pathlib import Path

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.web.guard import LocalOnly  # noqa: E402
from app.web.routes import ROUTES  # noqa: E402

DIST = Path(__file__).resolve().parents[1] / "frontend" / "dist"
PORT = 8787


def spa(request):
    index = DIST / "index.html"
    if index.exists():
        return FileResponse(index)
    return JSONResponse({"error": "Frontend not built. Run: cd frontend && npm install && npm run build"}, status_code=404)


def create_app() -> Starlette:
    routes = list(ROUTES)
    if (DIST / "assets").exists():
        routes.append(Mount("/assets", app=StaticFiles(directory=DIST / "assets"), name="assets"))
    routes.append(Route("/{path:path}", spa))
    return Starlette(routes=routes, middleware=[Middleware(LocalOnly)])


app = create_app()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="info")

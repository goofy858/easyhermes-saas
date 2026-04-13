from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import get_settings
from app.db import init_db
from app.routers.billing import router as billing_router
from app.routers.onboarding import router as onboarding_router
from app.routers.profiles import router as profiles_router
from app.routers.users import router as users_router

settings = get_settings()

app = FastAPI(
    title="EasyHermes API",
    version="0.1.0",
    description="SaaS control plane for Hermes Profiles + Modal + Stripe",
)


@app.on_event("startup")
def on_startup() -> None:
    init_db()


@app.get("/health")
def health() -> dict:
    return {"ok": True, "service": settings.app_name, "env": settings.app_env}


# Keep compatibility with the original dashboard template.
TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
if TEMPLATES_DIR.exists():
    app.mount("/templates", StaticFiles(directory=str(TEMPLATES_DIR)), name="templates")


@app.get("/")
def dashboard_home(request: Request):
    index_file = TEMPLATES_DIR / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file))
    return JSONResponse({"ok": True, "message": "EasyHermes API is running"})


@app.get("/frontend/index.html")
def frontend_page():
    page = Path(__file__).resolve().parent.parent / "frontend" / "index.html"
    if page.exists():
        return FileResponse(str(page))
    return JSONResponse({"ok": False, "error": "frontend/index.html not found"}, status_code=404)


app.include_router(users_router)
app.include_router(profiles_router)
app.include_router(billing_router)
app.include_router(onboarding_router)

"""Main FastAPI application for AI Investigation Chat & CoWork System.

Binds strictly to 127.0.0.1 (Section 16 Security), serves the compiled React
desktop UI from frontend/dist when built, and never logs case data to external
log files.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

import requests
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.config import BASE_DIR, DEFAULT_MODEL_NAME, OLLAMA_BASE_URL
from backend.db import init_db
from backend.routers import admin, auth, cases, chat, documents, investigate

# Silence verbose request/access payload logs so no case data leaks to logs outside DB (Section 16)
logging.getLogger("uvicorn.access").setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="AI Investigation Chat & CoWork System (Offline Local)",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url=None,
)

# Restrict CORS strictly to localhost origins only (Section 16 Security)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:8765",
        "http://localhost:8765",
        "http://127.0.0.1:5173",
        "http://localhost:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(cases.router)
app.include_router(chat.router)
app.include_router(documents.router)
app.include_router(admin.router)
app.include_router(investigate.router)


@app.get("/api/health")
def health():
    ollama_ok = False
    model_ready = False
    try:
        r = requests.get(f"{OLLAMA_BASE_URL.rstrip('/')}/api/tags", timeout=2)
        if r.status_code == 200:
            ollama_ok = True
            names = [m.get("name", "") for m in r.json().get("models", [])]
            model_ready = any(DEFAULT_MODEL_NAME in n for n in names)
    except Exception:
        pass
    return {
        "status": "ok",
        "offline_local_only": True,
        "ollama_running": ollama_ok,
        "default_model": DEFAULT_MODEL_NAME,
        "model_ready": model_ready,
    }


# Serve compiled React frontend if present
FRONTEND_DIST = BASE_DIR / "frontend" / "dist"
if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        candidate = FRONTEND_DIST / full_path
        if full_path and candidate.exists() and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(FRONTEND_DIST / "index.html"))

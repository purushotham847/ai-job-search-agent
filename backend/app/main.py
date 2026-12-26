from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import settings
from app.db import init_db
from app.routers import applications, jobs, profile, system


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="AI Job Application Agent (Local-First)",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def optional_bearer_auth(request: Request, call_next):
    # Protect API automatically when API_AUTH_TOKEN is set (e.g. Cloudflare Tunnel / Vercel).
    token = settings.api_auth_token.strip()
    if token and request.url.path.startswith("/api/") and request.method != "OPTIONS":
        if request.url.path != "/api/health":
            auth = request.headers.get("Authorization", "")
            if auth != f"Bearer {token}":
                return JSONResponse(status_code=401, content={"detail": "Unauthorized"})
    return await call_next(request)


app.include_router(system.router)
app.include_router(profile.router)
app.include_router(jobs.router)
app.include_router(applications.router)


@app.get("/")
def root():
    return {
        "service": "ai-job-agent-backend",
        "docs": "/docs",
        "health": "/api/health",
    }

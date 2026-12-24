from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.database import init_db
from app.routers import digests, health, subscriptions
from app.services.scheduler import WeeklySchedulerManager

settings = get_settings()

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

scheduler_manager = WeeklySchedulerManager(settings=settings)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    scheduler_manager.start()
    try:
        yield
    finally:
        scheduler_manager.stop()


app = FastAPI(
    # Interactive docs off by default in production; the API is public behind Apache.
    docs_url="/api/docs" if settings.enable_api_docs else None,
    redoc_url=None,
    openapi_url="/api/openapi.json" if settings.enable_api_docs else None,
    title="SciDigest API",
    description="Grounded weekly scientific curation with OpenAlex, PubMed, arXiv, Crossref and the Gemini API.",
    version="1.0.0",
    lifespan=lifespan,
)

_parsed_base = urlsplit(settings.app_base_url)
_base_origin = f"{_parsed_base.scheme}://{_parsed_base.netloc}" if _parsed_base.scheme and _parsed_base.netloc else settings.app_base_url
_cors_origins = [_base_origin]
if _parsed_base.hostname in ("localhost", "127.0.0.1"):
    # Local development only: production should not trust arbitrary local dev servers.
    _cors_origins += ["http://localhost:8530", "http://127.0.0.1:8530", "http://localhost:3000"]

# The browser normally calls the API same-origin (Apache / Next.js proxy); CORS is only a fallback.
# No cookies or auth headers are used (tokens travel in the URL path), so credentials are disabled.
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(dict.fromkeys(_cors_origins)),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type"],
)

app.include_router(health.router)
app.include_router(subscriptions.router)
app.include_router(digests.router)

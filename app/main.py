import os
from contextlib import asynccontextmanager, nullcontext

from fastapi import FastAPI
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.core.config import get_settings
from app.core.production import RequestLimits, limit_request, single_worker
from app.core.yes24_budget import upstream_budget

from app.core.database import close_db
from app.core.exceptions import (
    register_exception_handlers,
)
from app.routers import (
    auth,
    health,
    users,
    books,
    library,
    reading_sessions,
    reading_notes,
    tags,
    reading_statistics,
    reading_goals,
    recommendations,
)


production = os.environ.get("APP_ENV") == "production"


@asynccontextmanager
async def lifespan(app: FastAPI):
    lock = single_worker(get_settings().LIMITER_LOCK_PATH) if production else nullcontext()
    with lock:
        if production:
            upstream_budget.start_worker()
        app.state.request_limits = RequestLimits()
        try:
            yield
        finally:
            await close_db()


app = FastAPI(
    title="ReadPalette API",
    description="독서 취향 분석 및 맞춤 도서 추천 서비스",
    version="0.1.0",
    lifespan=lifespan,
    **({"docs_url": None, "redoc_url": None, "openapi_url": None} if production else {}),
)


register_exception_handlers(app)
if production:
    app.middleware("http")(limit_request)
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=[get_settings().PRODUCTION_ALLOWED_HOST, "api", "localhost", "127.0.0.1"],
        www_redirect=False,
    )

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(users.router)
app.include_router(books.router)
app.include_router(library.router)
app.include_router(reading_sessions.router)
app.include_router(reading_notes.router)
app.include_router(tags.router)
app.include_router(reading_statistics.router)
app.include_router(reading_goals.router)
app.include_router(recommendations.router)


@app.get("/", tags=["Health"])
async def root():
    return {
        "message": "Welcome to ReadPalette API",
        "version": "0.1.0",
    }

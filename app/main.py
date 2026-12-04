from contextlib import asynccontextmanager

from fastapi import FastAPI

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


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        yield
    finally:
        await close_db()


app = FastAPI(
    title="ReadPalette API",
    description="독서 취향 분석 및 맞춤 도서 추천 서비스",
    version="0.1.0",
    lifespan=lifespan,
)


register_exception_handlers(app)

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
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core.database import close_db
from app.routers import health


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    await close_db()


app = FastAPI(
    title="ReadPalette API",
    description="독서 취향 분석 및 맞춤 도서 추천 서비스",
    version="0.1.0",
    lifespan=lifespan,
)


app.include_router(health.router)


@app.get("/", tags=["Health"])
async def root():
    return {
        "message": "Welcome to ReadPalette API",
        "version": "0.1.0",
    }
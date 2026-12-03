from fastapi import FastAPI


app = FastAPI(
    title="ReadPalette API",
    description="독서 취향 분석 및 맞춤 도서 추천 서비스",
    version="0.1.0",
)


@app.get("/", tags=["Health"])
async def root():
    return {
        "message": "Welcome to ReadPalette API",
        "version": "0.1.0"
    }


@app.get("/health", tags=["Health"])
async def health_check():
    return {
        "status": "ok"
    }
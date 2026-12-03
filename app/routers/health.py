import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db


logger = logging.getLogger(__name__)

router = APIRouter(tags=["Health"])


@router.get("/health")
async def health_check():
    return {
        "status": "ok"
    }


@router.get("/health/db")
async def database_health_check(
    db: AsyncSession = Depends(get_db),
):
    try:
        result = await db.execute(text("SELECT 1"))
        result.scalar_one()

        return {
            "status": "ok",
            "database": "connected",
        }

    except SQLAlchemyError as exc:
        logger.error(
            "Database health check failed: %s",
            type(exc).__name__,
        )

        raise HTTPException(
            status_code=503,
            detail="Database connection failed",
        ) from exc
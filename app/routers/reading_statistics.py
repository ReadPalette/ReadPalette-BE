from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.yes24 import Yes24Client, get_yes24_client
from app.core.database import get_db
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.schemas.reading_preferences import Preferences
from app.schemas.reading_statistics import MonthlyStats, ReadingActivity, ReadingSummary, YearlyStats
from app.services import reading_preferences as preference_service
from app.services import reading_statistics as service

router = APIRouter(prefix="/api/v1/statistics", tags=["Statistics"])


@router.get("/monthly", response_model=MonthlyStats, summary="월별 완독 통계")
async def monthly(year: int | None = Query(None, ge=1900, le=9998),
                  month: int | None = Query(None, ge=1, le=12),
                  current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await service.monthly(db=db, user_id=current_user.id, year=year, month=month)


@router.get("/yearly", response_model=YearlyStats, summary="연간 완독 통계")
async def yearly(year: int | None = Query(None, ge=1900, le=9998),
                 current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await service.yearly(db=db, user_id=current_user.id, year=year)


@router.get("/summary", response_model=ReadingSummary, summary="서재 독서 요약")
async def summary(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await service.summary(db=db, user_id=current_user.id)


@router.get("/activity", response_model=ReadingActivity, summary="독서 활동 통계")
async def activity(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.activity(db=db, user_id=current_user.id)


@router.get("/preferences", response_model=Preferences, summary="독서 취향 분석")
async def preferences(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    client: Yes24Client = Depends(get_yes24_client),
):
    return await preference_service.preferences(db=db, user_id=current_user.id, client=client)

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.schemas.reading_goal import ReadingGoalUpdate, YearlyReadingGoal
from app.services import reading_goal as service

router = APIRouter(prefix="/api/v1/goals", tags=["Goals"])


@router.get("/yearly", response_model=YearlyReadingGoal, summary="연간 독서 목표 조회")
async def yearly(
    year: int | None = Query(None, ge=1900, le=9998),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.get_yearly(db=db, user_id=current_user.id, year=year)


@router.put("/yearly/{year}", response_model=YearlyReadingGoal, summary="연간 독서 목표 저장")
async def update_yearly(
    body: ReadingGoalUpdate,
    year: int = Path(ge=1900, le=9998),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.put_yearly(
        db=db, user_id=current_user.id, year=year, target_count=body.target_count,
    )

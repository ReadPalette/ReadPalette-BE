from fastapi import APIRouter, Depends, Path, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.yes24 import Yes24Client, get_yes24_client
from app.core.database import get_db
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.schemas.reading_session import (
    ReadingSessionCreate,
    ReadingSessionResponse,
)
from app.services.reading_session import create_reading_session


router = APIRouter(prefix="/api/v1/library", tags=["Library"])


@router.post(
    "/{id}/sessions",
    response_model=ReadingSessionResponse,
    status_code=201,
    responses={200: {"model": ReadingSessionResponse, "description": "동일 요청 재시도"}},
    summary="오늘 읽은 페이지 기록",
)
async def create_session(
    request: ReadingSessionCreate,
    response: Response,
    id: int = Path(..., gt=0, le=2**53 - 1, description="내 서재 기록 ID"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    client: Yes24Client = Depends(get_yes24_client),
):
    result, created = await create_reading_session(
        db=db,
        client=client,
        user_id=current_user.id,
        item_id=id,
        request=request,
    )
    if not created:
        response.status_code = 200
    return result

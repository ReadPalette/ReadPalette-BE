from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.yes24 import Yes24Client, get_yes24_client
from app.core.database import get_db
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.schemas.recommendation import Recommendations
from app.services.recommendation import recommend

router = APIRouter(prefix="/api/v1/recommendations", tags=["Recommendations"])


@router.get("", response_model=Recommendations, summary="개인 맞춤 도서 추천")
async def recommendations(
    limit: int = Query(10, ge=1, le=20),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    client: Yes24Client = Depends(get_yes24_client),
):
    return await recommend(db=db, user_id=current_user.id, client=client, limit=limit)

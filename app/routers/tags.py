from fastapi import APIRouter, Depends, Path, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.schemas.library import TagSummary
from app.schemas.tag import TagCreate, TagListResponse
from app.services import tag as service

router = APIRouter(prefix="/api/v1/tags", tags=["Tags"])


@router.get("", response_model=TagListResponse, summary="사용자 태그 목록")
async def list_tags(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await service.get_tags(db=db, user_id=current_user.id)


@router.post("", response_model=TagSummary, status_code=201, summary="태그 생성")
async def create_tag(request: TagCreate, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await service.create_tag(db=db, user_id=current_user.id, request=request)


@router.delete("/{id}", status_code=204, response_class=Response, summary="태그 삭제")
async def delete_tag(
    id: int = Path(..., gt=0, le=2**53 - 1),
    current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db),
):
    await service.delete_tag(db=db, user_id=current_user.id, tag_id=id)
    return Response(status_code=204)

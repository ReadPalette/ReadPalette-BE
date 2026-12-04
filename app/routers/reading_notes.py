from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.yes24 import Yes24Client, get_yes24_client
from app.core.database import get_db
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.schemas.reading_note import (
    ReadingNoteCreate,
    ReadingNoteListResponse,
    ReadingNoteResponse,
    ReadingNoteUpdate,
)
from app.services import reading_note as service


router = APIRouter(prefix="/api/v1/library", tags=["Library"])
ResourceId = Annotated[int, Path(gt=0, le=2**53 - 1)]


@router.get("/{id}/notes", response_model=ReadingNoteListResponse, summary="독서 메모 목록")
async def list_notes(
    id: ResourceId,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=50),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await service.list_notes(db, current_user.id, id, page, page_size)


@router.post("/{id}/notes", response_model=ReadingNoteResponse, status_code=201, summary="독서 메모 등록")
async def create_note(
    id: ResourceId,
    request: ReadingNoteCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    client: Yes24Client = Depends(get_yes24_client),
):
    return await service.create_note(db, client, current_user.id, id, request)


@router.patch("/{id}/notes/{note_id}", response_model=ReadingNoteResponse, summary="독서 메모 수정")
async def update_note(
    id: ResourceId,
    note_id: ResourceId,
    request: ReadingNoteUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    client: Yes24Client = Depends(get_yes24_client),
):
    return await service.update_note(db, client, current_user.id, id, note_id, request)


@router.delete("/{id}/notes/{note_id}", status_code=204, summary="독서 메모 삭제")
async def delete_note(
    id: ResourceId,
    note_id: ResourceId,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await service.delete_note(db, current_user.id, id, note_id)
    return Response(status_code=204)

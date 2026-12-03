from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.tag import LibraryItemTag, Tag


async def list_tags(db: AsyncSession, user_id: int) -> list[Tag]:
    result = await db.scalars(
        select(Tag).where(Tag.user_id == user_id).order_by(Tag.name, Tag.id)
    )
    return list(result.all())


async def get_owned_tag(db: AsyncSession, user_id: int, tag_id: int) -> Tag | None:
    return await db.scalar(select(Tag).where(Tag.id == tag_id, Tag.user_id == user_id))


async def create_tag(db: AsyncSession, user_id: int, name: str) -> Tag:
    tag = Tag(user_id=user_id, name=name)
    db.add(tag)
    await db.flush()
    return tag


async def delete_tag(db: AsyncSession, user_id: int, tag_id: int) -> bool:
    result = await db.execute(delete(Tag).where(Tag.id == tag_id, Tag.user_id == user_id))
    return result.rowcount == 1


async def lock_owned_tags(db: AsyncSession, user_id: int, tag_ids: list[int]) -> list[Tag]:
    if not tag_ids:
        return []
    result = await db.scalars(
        select(Tag).where(Tag.user_id == user_id, Tag.id.in_(tag_ids))
        .order_by(Tag.name, Tag.id).with_for_update().execution_options(populate_existing=True)
    )
    return list(result.all())


async def replace_item_tags(db: AsyncSession, user_id: int, item_id: int, tag_ids: list[int]) -> None:
    # Caller locks the owned library item and every requested tag before this DML.
    await db.execute(delete(LibraryItemTag).where(
        LibraryItemTag.library_item_id == item_id, LibraryItemTag.user_id == user_id,
    ))
    db.add_all([LibraryItemTag(library_item_id=item_id, tag_id=t, user_id=user_id) for t in tag_ids])
    await db.flush()

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User


async def get_user_by_id(
    db: AsyncSession,
    user_id: int,
) -> User | None:
    return await db.get(User, user_id)


async def get_user_by_email(
    db: AsyncSession,
    email: str,
) -> User | None:
    statement = select(User).where(
        User.email == email
    )

    result = await db.execute(statement)

    return result.scalar_one_or_none()


async def create_user(
    db: AsyncSession,
    email: str,
    password_hash: str,
    nickname: str,
) -> User:
    user = User(
        email=email,
        password_hash=password_hash,
        nickname=nickname,
    )

    db.add(user)

    await db.flush()

    return user
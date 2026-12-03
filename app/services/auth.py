from fastapi.concurrency import run_in_threadpool
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppException
from app.core.security import hash_password
from app.cruds.user import (
    create_user,
    get_user_by_email,
)
from app.models.user import User
from app.schemas.user import UserRegister


async def register_user(
    db: AsyncSession,
    request: UserRegister,
) -> User:

    existing_user = await get_user_by_email(
        db,
        request.email,
    )

    if existing_user:
        raise AppException(
            status_code=409,
            code="EMAIL_ALREADY_EXISTS",
            message="이미 가입된 이메일입니다.",
        )

    hashed_password = await run_in_threadpool(
        hash_password,
        request.password.get_secret_value(),
    )

    try:
        user = await create_user(
            db=db,
            email=request.email,
            password_hash=hashed_password,
            nickname=request.nickname,
        )

        await db.commit()

    except IntegrityError as exc:
        await db.rollback()

        error_args = getattr(
            exc.orig,
            "args",
            (),
        )

        if error_args and error_args[0] == 1062:
            raise AppException(
                status_code=409,
                code="EMAIL_ALREADY_EXISTS",
                message="이미 가입된 이메일입니다.",
            ) from exc

        raise

    return user
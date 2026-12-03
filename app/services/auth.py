from fastapi.concurrency import run_in_threadpool
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import AppException
from app.core.security import (
    DUMMY_PASSWORD_HASH,
    create_access_token,
    hash_password,
    verify_password,
)
from app.cruds.user import (
    create_user,
    get_user_by_email,
)
from app.models.user import User
from app.schemas.auth import (
    UserLogin,
    TokenResponse,
)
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


async def login_user(
    db: AsyncSession,
    request: UserLogin,
) -> TokenResponse:
    user = await get_user_by_email(
        db,
        request.email,
    )

    stored_hash = (
        user.password_hash
        if user is not None
        else DUMMY_PASSWORD_HASH
    )

    is_valid = await run_in_threadpool(
        verify_password,
        request.password.get_secret_value(),
        stored_hash,
    )

    if user is None or not is_valid:
        raise AppException(
            status_code=401,
            code="INVALID_CREDENTIALS",
            message="이메일 또는 비밀번호가 올바르지 않습니다.",
        )

    access_token = create_access_token(
        user.id
    )

    expires_in = (
        get_settings().JWT_ACCESS_TOKEN_EXPIRE_MINUTES
        * 60
    )

    return TokenResponse(
        access_token=access_token,
        expires_in=expires_in,
    )
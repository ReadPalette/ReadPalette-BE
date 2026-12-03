from fastapi import Depends
from fastapi.security import (
    HTTPAuthorizationCredentials,
    HTTPBearer,
)
from jwt.exceptions import InvalidTokenError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.exceptions import AppException
from app.core.security import decode_access_token
from app.cruds.user import get_user_by_id
from app.models.user import User


bearer_scheme = HTTPBearer(
    auto_error=False,
    scheme_name="BearerAuth",
)


def unauthorized() -> AppException:
    return AppException(
        status_code=401,
        code="UNAUTHORIZED",
        message="유효한 인증 정보가 필요합니다.",
    )


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(
        bearer_scheme
    ),
    db: AsyncSession = Depends(get_db),
) -> User:
    if credentials is None:
        raise unauthorized()

    if credentials.scheme.lower() != "bearer":
        raise unauthorized()

    try:
        user_id = decode_access_token(
            credentials.credentials
        )

    except InvalidTokenError as exc:
        raise unauthorized() from exc

    user = await get_user_by_id(
        db,
        user_id,
    )

    if user is None:
        raise unauthorized()

    return user
from fastapi import (
    APIRouter,
    Depends,
    status,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.schemas.auth import (
    UserLogin,
    TokenResponse,
)
from app.schemas.user import (
    UserRegister,
    UserResponse,
)
from app.services.auth import (
    register_user,
    login_user,
)


router = APIRouter(
    prefix="/api/v1/auth",
    tags=["Auth"],
)


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="회원가입",
)
async def register(
    request: UserRegister,
    db: AsyncSession = Depends(get_db),
):
    return await register_user(
        db,
        request,
    )


@router.post(
    "/login",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    summary="로그인",
)
async def login(
    request: UserLogin,
    db: AsyncSession = Depends(get_db),
):
    return await login_user(
        db,
        request,
    )
import os
from contextlib import nullcontext
from typing import Any, AsyncGenerator

import httpx

from app.core.config import get_settings
from app.core.exceptions import AppException
from app.core.yes24_budget import upstream_budget


class Yes24Client:
    def __init__(self, client: httpx.AsyncClient):
        self.client = client

    async def get(
        self,
        path: str,
        params: dict | None = None,
        not_found_codes: tuple[str, ...] = (),
    ) -> dict[str, Any] | None:

        if not self.client.headers.get(
            "X-Api-Key", ""
        ).strip():
            raise AppException(
                status_code=503,
                code="UPSTREAM_UNAVAILABLE",
                message="도서 조회 서비스를 이용할 수 없습니다.",
            )

        settings = get_settings() if os.environ.get("APP_ENV") == "production" else None
        guard = upstream_budget.reserve(settings) if settings is not None else nullcontext()
        try:
            with guard:
                response = await self.client.get(path, params=params)
                if response.status_code == 429 and settings is not None:
                    try:
                        error = response.json()
                    except (ValueError, RecursionError):
                        error = None
                    daily = isinstance(error, dict) and error.get("errorCode") == "RATE_002"
                    wait = upstream_budget.pause_after_429(response.headers.get("Retry-After"), daily=daily)
                    raise AppException(
                        status_code=503,
                        code="UPSTREAM_UNAVAILABLE",
                        message="YES24 서비스를 잠시 후 이용해 주세요.",
                        headers={"Retry-After": str(wait)},
                    )

        except httpx.RequestError as exc:
            raise AppException(
                status_code=503,
                code="UPSTREAM_UNAVAILABLE",
                message="YES24 서비스에 연결할 수 없습니다.",
            ) from exc

        if response.status_code in (429, 503):
            retry_after = response.headers.get(
                "Retry-After"
            )

            headers = None

            if (
                retry_after
                and retry_after.isascii()
                and retry_after.isdecimal()
                and len(retry_after) <= 10
            ):
                headers = {
                    "Retry-After": retry_after
                }

            raise AppException(
                status_code=503,
                code="UPSTREAM_UNAVAILABLE",
                message="YES24 서비스를 잠시 후 이용해 주세요.",
                headers=headers,
            )

        try:
            payload = response.json()

        except ValueError as exc:
            raise AppException(
                status_code=502,
                code="UPSTREAM_ERROR",
                message="YES24 응답 형식이 올바르지 않습니다.",
            ) from exc

        if not isinstance(payload, dict):
            raise AppException(
                status_code=502,
                code="UPSTREAM_ERROR",
                message="YES24 응답 형식이 올바르지 않습니다.",
            )

        error_code = payload.get("errorCode")

        if (
            payload.get("success") is False
            and error_code in not_found_codes
            and (
                response.status_code == 404
                or response.is_success
            )
        ):
            return None

        if (
            not response.is_success
            or payload.get("success") is not True
        ):
            raise AppException(
                status_code=502,
                code="UPSTREAM_ERROR",
                message="YES24 API 요청에 실패했습니다.",
            )

        data = payload.get("data")

        if not isinstance(data, dict):
            raise AppException(
                status_code=502,
                code="UPSTREAM_ERROR",
                message="YES24 데이터 형식이 올바르지 않습니다.",
            )

        return data


async def get_yes24_client() -> AsyncGenerator[
    Yes24Client, None
]:
    settings = get_settings()

    api_key = (
        settings.YES24_API_KEY
        .get_secret_value()
        .strip()
    )

    async with httpx.AsyncClient(
        base_url=(
            settings.YES24_BASE_URL.rstrip("/") + "/"
        ),
        headers={
            "X-Api-Key": api_key,
            "Accept": "application/json",
        },
        timeout=httpx.Timeout(
            15.0,
            connect=5.0,
        ),
        follow_redirects=False,
    ) as client:
        yield Yes24Client(client)

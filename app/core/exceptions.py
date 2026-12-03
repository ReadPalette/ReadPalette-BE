import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException


logger = logging.getLogger(__name__)


class AppException(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        headers: dict | None = None,
        details: list | None = None,
    ):
        super().__init__(message)

        self.status_code = status_code
        self.code = code
        self.message = message
        self.headers = headers
        self.details = details


def error_response(
    status_code: int,
    code: str,
    message: str,
    details: list | None = None,
    headers: dict | None = None,
) -> JSONResponse:
    response_headers = dict(headers or {})

    if status_code == 401:
        response_headers.setdefault(
            "WWW-Authenticate",
            "Bearer",
        )

    return JSONResponse(
        status_code=status_code,
        headers=response_headers,
        content={
            "error": {
                "code": code,
                "message": message,
                "details": details or [],
            }
        },
    )


async def app_exception_handler(
    request: Request,
    exc: AppException,
):
    return error_response(
        status_code=exc.status_code,
        code=exc.code,
        message=exc.message,
        headers=exc.headers,
        details=exc.details,
    )


async def validation_exception_handler(
    request: Request,
    exc: RequestValidationError,
):
    details = []

    for error in exc.errors():
        location = error.get("loc", ())

        field = ".".join(
            str(part)
            for part in location
            if part not in ("body", "query", "path")
        )

        details.append({
            "field": field,
            "message": "입력 형식 또는 범위를 확인해 주세요.",
        })

    return error_response(
        status_code=422,
        code="VALIDATION_ERROR",
        message="입력값을 확인해 주세요.",
        details=details,
    )


async def http_exception_handler(
    request: Request,
    exc: HTTPException,
):
    error_codes = {
        400: "BAD_REQUEST",
        401: "UNAUTHORIZED",
        403: "FORBIDDEN",
        404: "NOT_FOUND",
        409: "CONFLICT",
        422: "VALIDATION_ERROR",
        429: "RATE_LIMITED",
        502: "UPSTREAM_ERROR",
        503: "SERVICE_UNAVAILABLE",
    }

    return error_response(
        status_code=exc.status_code,
        code=error_codes.get(
            exc.status_code,
            "HTTP_ERROR",
        ),
        message=str(exc.detail),
        headers=exc.headers,
    )


async def internal_exception_handler(
    request: Request,
    exc: Exception,
):
    logger.error(
        "Unhandled exception: %s",
        type(exc).__name__,
    )

    return error_response(
        status_code=500,
        code="INTERNAL_ERROR",
        message="서버 내부 오류가 발생했습니다.",
    )


def register_exception_handlers(app: FastAPI):
    app.add_exception_handler(
        AppException,
        app_exception_handler,
    )

    app.add_exception_handler(
        RequestValidationError,
        validation_exception_handler,
    )

    app.add_exception_handler(
        HTTPException,
        http_exception_handler,
    )

    app.add_exception_handler(
        Exception,
        internal_exception_handler,
    )
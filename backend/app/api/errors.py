"""Authentication errors shared by the token endpoint and protected routes."""

from enum import Enum
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


class Error(Enum):
    """Public codes and messages for authentication failures."""

    AUTH_REQUIRED = HTTPStatus.UNAUTHORIZED, "Bearer 토큰이 필요합니다."
    ACCOUNT_REQUIRED = HTTPStatus.FORBIDDEN, "계정 로그인이 필요합니다."
    INVALID_API_KEY = HTTPStatus.UNAUTHORIZED, "고정 키가 올바르지 않습니다."
    INVALID_CREDENTIALS = HTTPStatus.UNAUTHORIZED, "이메일 또는 비밀번호가 올바르지 않습니다."
    EMAIL_ALREADY_REGISTERED = HTTPStatus.CONFLICT, "이미 가입된 이메일입니다."
    SERVICE_UNAVAILABLE = HTTPStatus.SERVICE_UNAVAILABLE, "서비스를 사용할 수 없습니다."
    INVALID_TOKEN = HTTPStatus.UNAUTHORIZED, "유효하지 않은 토큰입니다."
    TOKEN_EXPIRED = HTTPStatus.UNAUTHORIZED, "토큰이 만료되었습니다."
    VALIDATION_ERROR = HTTPStatus.UNPROCESSABLE_ENTITY, "요청 형식 또는 값이 올바르지 않습니다."
    AUTH_NOT_CONFIGURED = HTTPStatus.SERVICE_UNAVAILABLE, "인증 설정을 확인해 주세요."

    @property
    def status(self) -> int:
        """Return the HTTP status code."""
        return self.value[0]

    @property
    def message(self) -> str:
        """Return the public message."""
        return self.value[1]


class ErrorBody(BaseModel):
    """Authentication error body."""

    code: str
    message: str


class ApiError(HTTPException):
    """An authentication error with an optional Bearer challenge."""

    def __init__(self, error: Error) -> None:
        """Build an error without including credentials."""
        challenge = error in {Error.AUTH_REQUIRED, Error.INVALID_TOKEN, Error.TOKEN_EXPIRED}
        super().__init__(
            status_code=error.status,
            detail=error.message,
            headers={"WWW-Authenticate": "Bearer"} if challenge else None,
        )
        self.error = error


def error_responses(*errors: Error) -> dict[int | str, dict[str, Any]]:
    """Describe authentication error bodies and examples in OpenAPI."""
    responses: dict[int | str, dict[str, Any]] = {}
    for error in errors:
        response = responses.setdefault(
            error.status,
            {
                "model": ErrorBody,
                "description": HTTPStatus(error.status).phrase,
                "content": {"application/json": {"examples": {}}},
            },
        )
        response["content"]["application/json"]["examples"][error.name] = {
            "value": {"code": error.name, "message": error.message},
        }
    return responses


def _error_response(error: Error, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse(
        status_code=error.status,
        content=ErrorBody(code=error.name, message=error.message).model_dump(),
        headers=headers,
    )


def register_error_handlers(app: FastAPI) -> None:
    """Serialize authentication errors and redact invalid token request bodies."""

    @app.exception_handler(ApiError)
    async def handle_api_error(_request: Request, exc: ApiError) -> JSONResponse:
        return _error_response(exc.error, exc.headers)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        route = request.scope.get("route")
        if route is not None and route.name in {"issue_token", "register", "login"}:
            return _error_response(Error.VALIDATION_ERROR)
        return await request_validation_exception_handler(request, exc)

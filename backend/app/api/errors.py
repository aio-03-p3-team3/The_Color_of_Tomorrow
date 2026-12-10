"""JSON error responses shared by the API and its OpenAPI contract."""

from enum import Enum
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from starlette.exceptions import HTTPException
from starlette.responses import Response


class Error(Enum):
    """Stable API error codes, status codes, and default messages."""

    AUTH_REQUIRED = 401, "Bearer 토큰이 필요합니다."
    INVALID_API_KEY = 401, "고정 키가 올바르지 않습니다."
    INVALID_TOKEN = 401, "유효하지 않은 토큰입니다."
    TOKEN_EXPIRED = 401, "토큰이 만료되었습니다."
    CHOICE_NOT_ALLOWED = 403, "이 약속 제안에는 응답할 수 없습니다."
    NOT_FOUND = 404, "요청한 경로를 찾을 수 없습니다."
    SESSION_NOT_FOUND = 404, "게임 세션을 찾을 수 없습니다."
    CONVERSATION_NOT_FOUND = 404, "대화방을 찾을 수 없습니다."
    MESSAGE_NOT_FOUND = 404, "대화방에서 해당 메시지를 찾을 수 없습니다."
    PROPOSAL_NOT_FOUND = 404, "약속 제안을 찾을 수 없습니다."
    CANDIDATE_NOT_FOUND = 404, "데이트 후보를 찾을 수 없습니다."
    CHARACTER_NOT_FOUND = 404, "선택할 수 있는 캐릭터를 찾을 수 없습니다."
    NOTIFICATION_NOT_FOUND = 404, "알림을 찾을 수 없습니다."
    EVENT_NOT_FOUND = 404, "사건을 찾을 수 없습니다."
    ENDING_NOT_FOUND = 404, "최종 에피소드가 아직 열리지 않았습니다."
    METHOD_NOT_ALLOWED = 405, "이 경로에서 지원하지 않는 HTTP 메서드입니다."
    REQUEST_ID_REUSED = 409, "요청 ID가 다른 내용에 이미 사용되었습니다."
    SESSION_NOT_PLAYABLE = 409, "현재 세션 상태에서는 이 행동을 할 수 없습니다."
    CHAT_WINDOW_CLOSED = 409, "현재는 대화 가능 시간이 아닙니다."
    PENDING_PROPOSAL = 409, "이 대화방에 응답을 기다리는 약속 제안이 있습니다."
    SCHEDULE_CONFLICT = 409, "해당 시간에 약속을 잡을 수 없습니다."
    PROPOSAL_RESOLVED = 409, "이미 처리된 약속 제안입니다."
    PROPOSAL_IN_PAST = 409, "이미 지난 시각에는 약속을 제안할 수 없습니다."
    CANDIDATE_EXPIRED = 409, "데이트 후보가 만료되었습니다. 후보를 다시 요청해 주세요."
    DAY_MISMATCH = 409, "요청한 날짜가 현재 진행 중인 날짜와 다릅니다."
    DAY_NOT_READY = 409, "해당 날짜의 플레이를 시작할 수 있는 상태가 아닙니다."
    EVENT_NOT_ACTIVE = 409, "현재 선택할 수 있는 사건이 아닙니다."
    EVENT_RESULT_NOT_READY = 409, "사건 결과를 확인한 뒤 계속할 수 있습니다."
    CHOICE_ALREADY_SUBMITTED = 409, "이미 다른 선택이 확정되었습니다."
    ENDING_NOT_READY = 409, "현재 최종 에피소드에서는 이 행동을 할 수 없습니다."
    VALIDATION_ERROR = 422, "요청 형식 또는 값이 올바르지 않습니다."
    INVALID_CHOICE = 422, "현재 장면에서 제공하는 선택지를 선택해 주세요."
    INVALID_CURSOR = 422, "이 목록에서 사용할 수 있는 페이지 커서가 아닙니다."
    INTERNAL_ERROR = 500, "서버 오류가 발생했습니다."
    FEATURE_NOT_IMPLEMENTED = 501, "API 계약이 정의되어 있으며 게임 로직은 구현 예정입니다."
    AUTH_NOT_CONFIGURED = 503, "인증 설정을 확인해 주세요."
    SERVICE_UNAVAILABLE = 503, "기능을 일시적으로 사용할 수 없습니다. 다시 시도해 주세요."

    @property
    def status(self) -> int:
        """Return the HTTP status associated with this error."""
        return self.value[0]

    @property
    def message(self) -> str:
        """Return the text displayed with this error."""
        return self.value[1]


class ErrorBody(BaseModel):
    """Error response body. Clients can handle errors using the code field."""

    model_config = ConfigDict(extra="forbid")

    code: str
    message: str


class ApiError(HTTPException):
    """An HTTP error with a stable, documented API code."""

    def __init__(self, error: Error) -> None:
        """Create an error and attach the Bearer challenge when applicable."""
        headers = (
            {"WWW-Authenticate": "Bearer"}
            if error in {Error.AUTH_REQUIRED, Error.INVALID_TOKEN, Error.TOKEN_EXPIRED}
            else None
        )
        super().__init__(error.status, error.message, headers)
        self.error = error


def error_responses(*errors: Error) -> dict[int | str, dict[str, Any]]:
    """Group the error examples for an operation by status code."""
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
            "summary": error.message,
            "value": {"code": error.name, "message": error.message},
        }
    return responses


def error_response(error: Error, headers: dict[str, str] | None = None) -> JSONResponse:
    """Serialize an error without FastAPI's default detail wrapper."""
    return JSONResponse(
        status_code=error.status,
        content=ErrorBody(code=error.name, message=error.message).model_dump(),
        headers=headers,
    )


def register_error_handlers(app: FastAPI) -> None:
    """Apply the public error format to application and framework errors."""

    @app.exception_handler(HTTPException)
    async def handle_http_error(_request: Request, exc: HTTPException) -> Response:
        if isinstance(exc, ApiError):
            return error_response(exc.error, exc.headers)
        if exc.status_code == HTTPStatus.NOT_FOUND:
            return error_response(Error.NOT_FOUND, exc.headers)
        if exc.status_code == HTTPStatus.METHOD_NOT_ALLOWED:
            return error_response(Error.METHOD_NOT_ALLOWED, exc.headers)
        if exc.status_code >= HTTPStatus.INTERNAL_SERVER_ERROR:
            return error_response(Error.INTERNAL_ERROR)
        return JSONResponse(
            status_code=exc.status_code,
            content=ErrorBody(code="HTTP_ERROR", message="요청을 처리할 수 없습니다.").model_dump(),
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, _exc: RequestValidationError) -> Response:
        return error_response(Error.VALIDATION_ERROR)

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, _exc: Exception) -> Response:
        return error_response(Error.INTERNAL_ERROR)

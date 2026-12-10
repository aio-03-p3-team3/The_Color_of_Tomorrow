"""Shared types and router setup for the game API contract."""

from typing import Annotated, Any, Never
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, NaiveDatetime

from app.api.auth import require_token
from app.api.errors import ApiError, Error, error_responses

GameDateTime = Annotated[
    NaiveDatetime,
    Field(description="게임 속 날짜와 시각. ISO 8601 형식이며 시간대 오프셋을 사용하지 않습니다."),
]
ServerDateTime = Annotated[
    AwareDatetime,
    Field(description="현실 기준 시각. UTC ISO 8601 형식이며 시간대 오프셋을 포함합니다."),
]
Cursor = Annotated[str | None, Query(min_length=1, description="이전 페이지에서 받은 next_cursor.")]
PageSize = Annotated[int, Query(ge=1, le=100, description="한 페이지의 최대 항목 수.")]


class RequestBody(BaseModel):
    """A request body with explicitly defined fields."""

    model_config = ConfigDict(extra="forbid")


class Command(RequestBody):
    """A request that can be safely submitted again using the same ID."""

    client_request_id: UUID = Field(
        description="재시도할 때 같은 ID를 재사용합니다. 같은 요청은 중복 처리하지 않습니다.",
    )


class CharacterView(BaseModel):
    """Character information visible to the player."""

    id: UUID
    name: str
    avatar_url: str | None = None


class ChoiceView(BaseModel):
    """A choice that can be submitted for the current scene."""

    id: UUID
    label: str


class ChoiceRequest(RequestBody):
    """The player's choice from the current scene."""

    choice_id: UUID


class DialogueLine(BaseModel):
    """A visible line of dialogue."""

    speaker_name: str
    text: str


class SceneView(BaseModel):
    """Public narration and dialogue shown in an event or ending."""

    title: str
    narration: str
    dialogue: list[DialogueLine]


def game_router(prefix: str, tag: str) -> APIRouter:
    """Create a feature router protected by Bearer authentication."""
    return APIRouter(
        prefix=prefix,
        tags=[tag],
        dependencies=[Depends(require_token)],
    )


def game_error_responses(*errors: Error) -> dict[int | str, dict[str, Any]]:
    """Combine an operation's errors with the shared protected-route errors."""
    return error_responses(
        Error.AUTH_REQUIRED,
        Error.INVALID_TOKEN,
        Error.TOKEN_EXPIRED,
        Error.VALIDATION_ERROR,
        Error.INTERNAL_ERROR,
        Error.FEATURE_NOT_IMPLEMENTED,
        Error.AUTH_NOT_CONFIGURED,
        *errors,
    )


def feature_pending() -> Never:
    """Return the documented response for a route whose game logic is pending."""
    raise ApiError(Error.FEATURE_NOT_IMPLEMENTED)

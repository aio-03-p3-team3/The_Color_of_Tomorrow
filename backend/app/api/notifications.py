"""Contracts for lock-screen notifications and their read state."""

# ruff: noqa: ARG001
# Route parameters define the contract until the game service is connected.

from typing import Annotated, Literal
from uuid import UUID

from fastapi import status
from pydantic import BaseModel, Field

from app.api.contracts import (
    Cursor,
    GameDateTime,
    PageSize,
    feature_pending,
    game_error_responses,
    game_router,
)
from app.api.errors import Error

router = game_router("/game/sessions/{session_id}/notifications", "잠금 화면·알림")


class ConversationTarget(BaseModel):
    """A link to the conversation behind a notification."""

    kind: Literal["conversation"]
    conversation_id: UUID


class EventTarget(BaseModel):
    """A link to an event, optionally played in a conversation."""

    kind: Literal["event"]
    event_id: UUID
    conversation_id: UUID | None = None


class NotificationView(BaseModel):
    """A notification with only the information shown on the phone."""

    id: UUID
    occurred_at: GameDateTime
    summary: str
    is_read: bool
    target: Annotated[ConversationTarget | EventTarget, Field(discriminator="kind")]


class NotificationList(BaseModel):
    """One page of recent notifications."""

    items: list[NotificationView]
    next_cursor: str | None = None


@router.get(
    "",
    summary="잠금 화면 알림 조회",
    responses=game_error_responses(Error.SESSION_NOT_FOUND, Error.INVALID_CURSOR),
)
async def list_notifications(
    session_id: UUID, cursor: Cursor = None, limit: PageSize = 30
) -> NotificationList:
    """
    새 메시지와 주요 사건의 알림을 최신순으로 조회합니다.

    목록 조회는 알림이나 메시지의 읽음 상태 또는 사건의 참여 상태에 영향을 주지 않습니다.
    """
    return feature_pending()


@router.put(
    "/{notification_id}/read",
    summary="알림 읽음 처리",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=game_error_responses(Error.SESSION_NOT_FOUND, Error.NOTIFICATION_NOT_FOUND),
)
async def mark_notification_read(session_id: UUID, notification_id: UUID) -> None:
    """같은 알림을 반복 확인해도 읽음 상태를 유지합니다."""
    feature_pending()

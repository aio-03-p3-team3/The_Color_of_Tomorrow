"""Contracts for viewing and progressing interactive story events."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.api.contracts import (
    ChoiceRequest,
    ChoiceView,
    GameDateTime,
    SceneView,
    game_error_responses,
    game_router,
)
from app.api.errors import ApiError, Error
from app.api.game import SessionView
from app.db.connection import GameDB
from app.domain import gameplay, scenes

router = game_router("/game/sessions/{session_id}/events", "사건 참여")


class EventView(BaseModel):
    """The visible state, scene, choices, and result of an event."""

    id: UUID
    title: str
    occurs_at: GameDateTime
    place: str | None = None
    status: Literal["scheduled", "awaiting_choice", "resolved", "completed"]
    presentation: Literal["messenger", "scene"]
    conversation_id: UUID | None = None
    scene: SceneView | None = None
    choices: list[ChoiceView]
    result: SceneView | None = None


@router.get(
    "/{event_id}",
    summary="사건 상태와 장면 조회",
    responses=game_error_responses(Error.SESSION_NOT_FOUND, Error.EVENT_NOT_FOUND),
)
async def get_event(session_id: UUID, event_id: UUID, db: GameDB) -> EventView:
    """선택할 수 있는 경우 선택지를, 이미 처리된 사건은 저장된 결과를 반환합니다."""
    await db.game(session_id)
    event = await scenes.event_row(db, session_id, event_id)
    if event["kind"] == "ending":
        raise ApiError(Error.EVENT_NOT_FOUND)
    return EventView.model_validate(await scenes.event_view(db, event))


@router.post(
    "/{event_id}/choice",
    summary="사건 선택 제출",
    responses=game_error_responses(
        Error.SESSION_NOT_FOUND,
        Error.EVENT_NOT_FOUND,
        Error.EVENT_NOT_ACTIVE,
        Error.CHOICE_ALREADY_SUBMITTED,
        Error.INVALID_CHOICE,
        Error.SERVICE_UNAVAILABLE,
    ),
)
async def choose_event(
    session_id: UUID, event_id: UUID, request: ChoiceRequest, db: GameDB
) -> EventView:
    """
    현재 사건의 선택을 확정하고 후속 장면 또는 사건 결과를 반환합니다.

    같은 선택을 재전송하면 이미 확정한 선택을 중복 처리하지 않습니다.
    """
    game = await db.game(session_id, lock=True)
    event = await scenes.event_row(db, session_id, event_id)
    if event["kind"] == "ending":
        raise ApiError(Error.EVENT_NOT_FOUND)
    return EventView.model_validate(await scenes.choose(db, game, event, request.choice_id))


@router.post(
    "/{event_id}/continue",
    summary="사건 결과 확인 후 게임 진행",
    responses=game_error_responses(
        Error.SESSION_NOT_FOUND,
        Error.EVENT_NOT_FOUND,
        Error.EVENT_RESULT_NOT_READY,
    ),
)
async def continue_after_event(session_id: UUID, event_id: UUID, db: GameDB) -> SessionView:
    """
    결과를 확인한 사건을 완료 처리하고 중단했던 게임 또는 하루 종료 처리를 재개합니다.

    같은 사건에 재요청하면 추가로 진행시키지 않고 현재 세션 상태를 반환합니다.
    """
    return SessionView.model_validate(await gameplay.continue_event(db, session_id, event_id))

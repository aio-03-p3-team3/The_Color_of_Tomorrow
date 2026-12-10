"""Contracts for the final episode, decisions, and session completion."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.api.contracts import (
    ChoiceRequest,
    ChoiceView,
    SceneView,
    game_error_responses,
    game_router,
)
from app.api.errors import Error
from app.api.game import SessionView
from app.db.connection import GameDB
from app.domain import gameplay, scenes

router = game_router("/game/sessions/{session_id}/ending", "최종 에피소드·엔딩")


class EndingView(BaseModel):
    """The visible state of the last episode and its recorded ending."""

    status: Literal["awaiting_choice", "resolved", "completed"]
    scene: SceneView
    choices: list[ChoiceView]
    result: SceneView | None = None


@router.get(
    "",
    summary="최종 에피소드 또는 엔딩 조회",
    responses=game_error_responses(Error.SESSION_NOT_FOUND, Error.ENDING_NOT_FOUND),
)
async def get_ending(session_id: UUID, db: GameDB) -> EndingView:
    """12월 25일을 마친 뒤 최종 장면이나 저장된 결과를 조회합니다."""
    await db.game(session_id)
    event = await gameplay.ending_row(db, session_id)
    return EndingView.model_validate(await scenes.event_view(db, event))


@router.post(
    "/choice",
    summary="최종 선택 제출",
    responses=game_error_responses(
        Error.SESSION_NOT_FOUND,
        Error.ENDING_NOT_FOUND,
        Error.ENDING_NOT_READY,
        Error.CHOICE_ALREADY_SUBMITTED,
        Error.INVALID_CHOICE,
        Error.SERVICE_UNAVAILABLE,
    ),
)
async def choose_ending(session_id: UUID, request: ChoiceRequest, db: GameDB) -> EndingView:
    """
    현재 장면의 선택을 확정하고 장면 진행 상태 또는 결말을 반환합니다.

    같은 선택을 재전송해도 중복 처리하지 않습니다.
    """
    game = await db.game(session_id, lock=True)
    event = await gameplay.ending_row(db, session_id)
    return EndingView.model_validate(await scenes.choose(db, game, event, request.choice_id))


@router.post(
    "/complete",
    summary="이야기 마치기",
    responses=game_error_responses(
        Error.SESSION_NOT_FOUND,
        Error.ENDING_NOT_FOUND,
        Error.ENDING_NOT_READY,
    ),
)
async def complete_ending(session_id: UUID, db: GameDB) -> SessionView:
    """결말 확인을 기록하고 finished 세션을 반환합니다. 재요청 결과도 같습니다."""
    await db.game(session_id, lock=True)
    event = await gameplay.ending_row(db, session_id)
    return SessionView.model_validate(
        await gameplay.continue_event(db, session_id, event["id"], ending=True)
    )

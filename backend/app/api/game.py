"""Contracts for game sessions, home state, and day transitions."""

from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import status
from pydantic import BaseModel, Field

from app.api.contracts import (
    Command,
    GameDateTime,
    ServerDateTime,
    game_error_responses,
    game_router,
)
from app.api.errors import Error
from app.db.connection import GameDB
from app.domain import gameplay

router = game_router("/game/sessions", "게임 세션·홈")
day_router = game_router("/game/sessions/{session_id}/days", "취침·날짜 진행")


class ChatWindowView(BaseModel):
    """Game-time window and the real deadline recorded when it opens."""

    status: Literal["scheduled", "open", "closed"]
    game_starts_at: GameDateTime
    game_ends_at: GameDateTime
    closes_at: ServerDateTime | None = None


class SessionView(BaseModel):
    """Authoritative state for the home screen and resuming a session."""

    id: UUID
    phase: Literal["preparing", "playing", "event", "ending_day", "day_ready", "ending", "finished"]
    game_date: date = Field(
        description="현재 플레이 날짜. 23시 대화가 자정에 끝나도 취침 전에는 유지됩니다."
    )
    game_time: GameDateTime
    server_now: ServerDateTime = Field(description="남은 대화 시간을 계산할 서버 응답 시각.")
    chat_window: ChatWindowView | None = None
    unread_notification_count: int
    active_event_id: UUID | None = None


class DayEndView(BaseModel):
    """Progress of closing a particular game day."""

    game_date: date
    status: Literal["processing", "waiting_for_event", "next_day_ready", "ending_ready"]
    event_id: UUID | None = None
    next_date: date | None = None


@router.post(
    "",
    summary="새 게임 시작",
    status_code=status.HTTP_201_CREATED,
    responses=game_error_responses(Error.REQUEST_ID_REUSED, Error.SERVICE_UNAVAILABLE),
)
async def create_session(request: Command, db: GameDB) -> SessionView:
    """
    게임 세션을 생성하고 첫날을 준비합니다. 준비 중에는 phase가 preparing입니다.

    같은 client_request_id로 재요청해도 세션을 한 건만 생성합니다.
    """
    return SessionView.model_validate(await gameplay.create_game(db, request.client_request_id))


@router.get(
    "/{session_id}",
    summary="홈 상태 조회 및 이어하기",
    responses=game_error_responses(Error.SESSION_NOT_FOUND),
)
async def get_session(session_id: UUID, db: GameDB) -> SessionView:
    """
    현재 플레이 날짜와 가상 시각, 서버 응답 시각을 반환합니다.

    대화 구간, 미확인 알림 수와 게임 진행 상태도 함께 조회합니다.
    대화 구간이 시작된 뒤에는 새로고침하거나 재접속해도 같은 현실 마감 시각을 사용합니다.
    """
    return SessionView.model_validate(await gameplay.home(db, session_id))


@day_router.post(
    "/{game_date}/end",
    summary="하루 종료 요청",
    status_code=status.HTTP_202_ACCEPTED,
    responses=game_error_responses(
        Error.SESSION_NOT_FOUND,
        Error.DAY_MISMATCH,
        Error.SESSION_NOT_PLAYABLE,
        Error.SERVICE_UNAVAILABLE,
    ),
)
async def end_day(session_id: UUID, game_date: date, db: GameDB) -> DayEndView:
    """
    하루를 종료하고 다음 날짜 또는 최종 에피소드를 준비합니다.

    참여해야 할 사건을 만나면 waiting_for_event와 사건 ID를 반환합니다.
    날짜별로 종료 처리는 한 번만 시작하고, 재요청하면 해당 처리 상태를 반환합니다.
    """
    return DayEndView.model_validate(await gameplay.end_day(db, session_id, game_date))


@day_router.get(
    "/{game_date}/end",
    summary="하루 종료 처리 상태 조회",
    responses=game_error_responses(Error.SESSION_NOT_FOUND, Error.DAY_MISMATCH),
)
async def get_day_end(session_id: UUID, game_date: date, db: GameDB) -> DayEndView:
    """
    이미 요청한 날짜의 종료 상태를 조회합니다.

    next_day_ready에서는 다음 날짜를, ending_ready에서는 최종 에피소드를 열 수 있습니다.
    """
    await db.game(session_id)
    return DayEndView.model_validate(await gameplay.day_view(db, session_id, game_date))


@day_router.post(
    "/{game_date}/start",
    summary="준비된 다음 날 시작",
    responses=game_error_responses(Error.SESSION_NOT_FOUND, Error.DAY_NOT_READY),
)
async def start_day(session_id: UUID, game_date: date, db: GameDB) -> SessionView:
    """
    준비된 날짜를 시작하고 최신 세션 상태를 반환합니다.

    같은 날짜의 시작 요청이 반복되면 현재 상태를 반환합니다.
    """
    return SessionView.model_validate(await gameplay.start_day(db, session_id, game_date))

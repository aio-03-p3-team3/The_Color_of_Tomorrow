"""Contract for the player's read-only calendar."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Query

from app.api.appointments import AppointmentSlot
from app.api.contracts import CharacterView, game_error_responses, game_router
from app.api.errors import Error
from app.db.connection import GameDB
from app.domain import appointments

router = game_router("/game/sessions/{session_id}/calendar", "캘린더")


class CalendarEntry(AppointmentSlot):
    """A previously confirmed appointment visible on the player's calendar."""

    id: UUID
    character: CharacterView
    status: Literal["confirmed", "in_progress", "completed"]
    event_id: UUID | None = None


@router.get(
    "/appointments",
    summary="날짜별 확정 약속 조회",
    responses=game_error_responses(Error.SESSION_NOT_FOUND),
)
async def list_appointments(
    session_id: UUID, date: Annotated[date, Query(description="조회할 게임 날짜.")], db: GameDB
) -> list[CalendarEntry]:
    """
    해당 게임 날짜에 확정된 플레이어 약속을 시작 시각순으로 조회합니다.

    과거에 확정되어 완료된 약속도 표시합니다. 확정 약속이 없으면 빈 배열을 반환합니다.
    """
    return [
        CalendarEntry.model_validate(row)
        for row in await appointments.calendar(db, session_id, date)
    ]

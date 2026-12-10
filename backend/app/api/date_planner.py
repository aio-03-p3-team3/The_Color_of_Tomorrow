"""Contract for requesting appointment candidates."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints, TypeAdapter

from app.api.appointments import AppointmentSlot
from app.api.contracts import RequestBody, game_error_responses, game_router
from app.api.errors import Error
from app.db.connection import GameDB
from app.domain import appointments

router = game_router("/game/sessions/{session_id}/date-planner", "데이트 도우미")


class CandidateRequest(RequestBody):
    """The selected character and the player's preferred plans."""

    character_id: UUID
    preferences: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
    ]


class CandidateView(AppointmentSlot):
    """A candidate that can be sent to its conversation as a proposal."""

    id: UUID
    conversation_id: UUID


class CandidatesFound(BaseModel):
    """Options that match the player's preferences."""

    status: Literal["candidates"]
    candidates: list[CandidateView]


class ClarificationRequired(BaseModel):
    """A question about information the planner needs."""

    status: Literal["needs_clarification"]
    question: str


class NoCandidates(BaseModel):
    """No feasible appointment was found for the criteria."""

    status: Literal["no_candidates"]
    message: str


PlannerResult = Annotated[
    CandidatesFound | ClarificationRequired | NoCandidates, Field(discriminator="status")
]


@router.post(
    "/candidates",
    summary="데이트 후보 요청",
    responses=game_error_responses(
        Error.SESSION_NOT_FOUND,
        Error.CHARACTER_NOT_FOUND,
        Error.SESSION_NOT_PLAYABLE,
        Error.SERVICE_UNAVAILABLE,
    ),
)
async def request_candidates(
    session_id: UUID, request: CandidateRequest, db: GameDB
) -> PlannerResult:
    """
    대화 구간 밖에서도 후보를 요청할 수 있으며 상대의 비공개 일정은 표시하지 않습니다.

    조건이 더 필요하면 추가 질문을 반환합니다. 답을 받은 클라이언트는 기존 조건과 답을
    합쳐 다시 요청합니다. 가능한 후보가 없어도 정상 응답을 반환합니다.
    """
    result = await appointments.candidates(
        db, session_id, request.character_id, request.preferences
    )
    return TypeAdapter(PlannerResult).validate_python(result)

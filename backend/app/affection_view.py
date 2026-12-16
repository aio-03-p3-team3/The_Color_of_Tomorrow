"""Hidden affection for the operations screen: never shown on the game screen itself."""

from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.engine import Connection

from app.affection import STARTING_AFFECTION, qualifies_for_couple
from app.schema import character_states, game_events

HEROINES = {"heroine_a": "한서윤", "heroine_b": "석도희", "heroine_c": "나달리"}
# How far back to look for the latest changes.
SCANNED_EVENTS = 400
SHOWN_CHANGES = 10
STAGES = ((0, "서먹함"), (3, "아는 사이"), (6, "호감"))


class HeroineScore(BaseModel):
    """One heroine's current score on the -2..10 scale (couple at 8)."""

    character_id: str
    name: str
    affection: float
    stage: str
    couple: bool


class AffectionChange(BaseModel):
    """One scored step: what the player did and why the scores moved."""

    sequence: int
    source: str
    label: str
    deltas: dict[str, int]
    reason: str | None = None


class AffectionView(BaseModel):
    """The latest session's scores and recent changes."""

    session_id: UUID
    heroines: list[HeroineScore]
    changes: list[AffectionChange]


def stage(affection: float) -> str:
    """Name the relationship stage."""
    if qualifies_for_couple(affection):
        return "커플 가능"
    for bound, name in STAGES:
        if affection < bound:
            return name
    return "설렘"


def _change(row: object) -> AffectionChange | None:
    payload = row.payload or {}
    if row.type == "choice_analysis":
        proposal = payload.get("proposal") or {}
        deltas = proposal.get("affection_delta_proposal") or {}
        return AffectionChange(
            sequence=row.sequence,
            source="분석 에이전트"
            if payload.get("status") == "accepted"
            else "분석 실패(기본 처리)",
            label=payload.get("label", ""),
            deltas={name: delta for name, delta in deltas.items() if delta},
            reason=proposal.get("reason"),
        )
    deltas = payload.get("affection_delta")
    if not deltas:
        return None
    return AffectionChange(
        sequence=row.sequence,
        source="고정 선택" if row.type == "choice_confirmed" else "고정 사건",
        label=payload.get("choice_name") or payload.get("name") or row.type,
        deltas=deltas,
    )


def affection_view(connection: Connection, session_id: UUID) -> AffectionView:
    """Read the session's heroine scores and the latest steps that moved them."""
    scores = {
        row.name: float(
            row.hidden_affection if row.hidden_affection is not None else STARTING_AFFECTION
        )
        for row in connection.execute(
            select(character_states.c.name, character_states.c.hidden_affection).where(
                character_states.c.session_id == session_id
            )
        )
    }
    rows = connection.execute(
        select(game_events.c.sequence, game_events.c.type, game_events.c.payload)
        .where(game_events.c.session_id == session_id)
        .order_by(game_events.c.sequence.desc())
        .limit(SCANNED_EVENTS)
    ).all()
    changes = [change for row in rows if (change := _change(row)) is not None]
    return AffectionView(
        session_id=session_id,
        heroines=[
            HeroineScore(
                character_id=character_id,
                name=name,
                affection=(value := scores.get(character_id, STARTING_AFFECTION)),
                stage=stage(value),
                couple=qualifies_for_couple(value),
            )
            for character_id, name in HEROINES.items()
        ],
        changes=changes[:SHOWN_CHANGES],
    )

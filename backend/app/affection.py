"""Server rules for the game's private relationship score."""

from typing import Annotated

from pydantic import Field

MIN_AFFECTION = -100
MAX_AFFECTION = 100
STARTING_AFFECTION = 0
COUPLE_THRESHOLD = 50
SMALL_CHANGE = 10
STANDARD_CHANGE = 20
MAJOR_CHANGE = 30

AffectionDelta = Annotated[int, Field(strict=True, ge=-MAJOR_CHANGE, le=MAJOR_CHANGE)]


def apply_affection(current: float, delta: int) -> float:
    """Apply an approved change while keeping the cumulative score in range."""
    return max(MIN_AFFECTION, min(MAX_AFFECTION, current + delta))


def generated_relationship(_character_id: str, current: float, delta: int) -> float | None:
    """Accept ordinary model proposals and reserve major changes for authored events."""
    return apply_affection(current, delta) if abs(delta) <= STANDARD_CHANGE else None


def qualifies_for_couple(current: float) -> bool:
    """Compare the score before the confession with the inclusive ending threshold."""
    return current >= COUPLE_THRESHOLD

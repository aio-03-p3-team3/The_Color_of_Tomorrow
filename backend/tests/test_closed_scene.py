"""A heroine who ends the meeting skips the scene's remaining generated beats."""

# ruff: noqa: S101

from datetime import date
from uuid import uuid4

from app.scenario_content import EventContent
from app.scenario_runtime import Cursor, ScenarioEvent, Timeline


def test_a_closed_meeting_skips_the_remaining_beats() -> None:
    """Skip later generated beats, but stop before a beat a later scene depends on."""
    marker = {"type": "generate_dialogue", "objective": "대화"}
    content = EventContent(
        title="lesson",
        character_ids=["player"],
        steps=[marker, marker, {"type": "narration", "text": "끝"}],
    )
    lesson = ScenarioEvent(uuid4(), "lesson", date(2026, 12, 3), None, content)
    timeline = Timeline((lesson,))
    skipped = timeline.skip_closed(Cursor(event_id=lesson.id, step_index=0))
    assert skipped.step_index == 1
    closing = len(content.steps) - 1
    assert timeline.move(skipped, None).cursor.step_index == closing

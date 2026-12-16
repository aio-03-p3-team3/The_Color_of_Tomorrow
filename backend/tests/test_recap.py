"""The Director and block planner read the latest lines of play from the game record."""

# ruff: noqa: S101, PLR2004

from datetime import date
from types import SimpleNamespace
from uuid import uuid4

from app.generation import _recap, _record_report


def test_recap_keeps_each_line_once_oldest_first() -> None:
    """Merge observer rows of the same event and list lines in play order."""
    first, choice, second = uuid4(), uuid4(), uuid4()
    rows = [  # newest first, one row per observer
        SimpleNamespace(id=second, payload={"speaker_id": "heroine_c", "text": "그럼 걷죠."}),
        SimpleNamespace(id=second, payload={"speaker_id": "heroine_c", "text": "그럼 걷죠."}),
        SimpleNamespace(
            id=choice, payload={"choice_name": "ask_tip", "label": "뛰는 법을 묻는다."}
        ),
        SimpleNamespace(id=first, payload={"speaker_id": "player", "text": "네 바퀴째인데."}),
    ]
    assert _recap(rows) == [
        "player: 네 바퀴째인데.",
        "율의 선택: 뛰는 법을 묻는다.",
        "heroine_c: 그럼 걷죠.",
    ]


def test_record_report_gives_the_director_stage_meetings_memories_and_reasons() -> None:
    """Build the Director's record report from the game record without a model call."""
    run_a, run_b = uuid4(), uuid4()
    observations = [
        SimpleNamespace(
            id=uuid4(), name="heroine_c", payload={}, scene_run_id=run_b, known_fact="율은 초보자다"
        ),
        SimpleNamespace(
            id=uuid4(), name="heroine_c", payload={}, scene_run_id=run_a, known_fact=None
        ),
    ]
    analyses = [
        SimpleNamespace(
            payload={
                "proposal": {"affection_delta_proposal": {"heroine_c": 1}, "reason": "솔직했다"}
            }
        )
    ]
    states = {"heroine_c": SimpleNamespace(hidden_affection=6)}
    report = _record_report(
        SimpleNamespace(scores={}, deltas={}),
        SimpleNamespace(date=date(2026, 12, 2)),
        states,
        observations,
        analyses,
    )
    dalli = next(item for item in report.heroines if item.character_id == "heroine_c")
    assert dalli.meetings == 2
    assert dalli.memories == ["율은 초보자다"]
    assert dalli.recent_reasons == ["솔직했다"]
    assert dalli.stage.startswith("설렘")
    assert report.days_until_christmas == 23
    seoyun = next(item for item in report.heroines if item.character_id == "heroine_a")
    assert (seoyun.meetings, seoyun.stage) == (0, "아는 사이")

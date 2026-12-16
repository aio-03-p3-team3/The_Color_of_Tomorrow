"""The Director and block planner read the latest lines of play from the game record."""

# ruff: noqa: S101, PLR2004

from datetime import date
from types import SimpleNamespace
from uuid import uuid4

from app.generation import _named, _recap, _record_report, _with_preceding
from app.scenario_content import GenerateDialogue
from app.scenarios import prologue_v24


def test_recap_lists_narration_lines_and_choices_oldest_first() -> None:
    """Read narration too, so no agent tells again what the narration already showed."""
    rows = [  # newest first, one row per game event
        SimpleNamespace(type="dialogue", payload={"speaker_id": "heroine_c", "text": "그럼 걷죠."}),
        SimpleNamespace(
            type="choice_confirmed",
            payload={"choice_name": "ask_tip", "label": "뛰는 법을 묻는다."},
        ),
        SimpleNamespace(type="choice_confirmed", payload={"choice_name": "fixed"}),
        SimpleNamespace(type="narration", payload={"text": "옆 레인의 여자가 율을 앞지른다."}),
    ]
    assert _recap(rows) == [
        "내레이션: 옆 레인의 여자가 율을 앞지른다.",
        "율의 선택: 뛰는 법을 묻는다.",
        "heroine_c: 그럼 걷죠.",
    ]


def test_recap_adds_the_authored_lines_in_front_of_a_beat_written_ahead() -> None:
    """A scene written ahead still knows the fixed narration right before it."""
    event = next(event for event in prologue_v24().events if event.name == "track_first_meeting")
    marker = next(
        index
        for index, step in enumerate(event.content.steps)
        if isinstance(step, GenerateDialogue)
    )
    recap = _with_preceding(["player: 안녕하세요."], event, marker)
    assert recap[0] == "player: 안녕하세요."
    assert recap[-1].startswith("내레이션: 학원 수업이 끝난 저녁")
    assert len(recap) == 1 + marker
    # Already in the record: not added twice.
    assert _with_preceding(recap, event, marker) == recap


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


def test_agents_keep_the_app_name_placeholder_and_learn_the_name() -> None:
    """The objective keeps {앱이름}; the player's name travels beside it, unchanged."""
    scene = SimpleNamespace(
        authored=SimpleNamespace(
            objective="율이 지은 앱 이름은 '{앱이름}'이다.",
            model_copy=lambda update: SimpleNamespace(
                objective="율이 지은 앱 이름은 '{앱이름}'이다.", **update
            ),
        ),
        model_copy=lambda update: SimpleNamespace(**update),
    )
    named = _named(scene, {"app_name": "오빠달려"})
    assert named.authored.objective == "율이 지은 앱 이름은 '{앱이름}'이다."
    assert named.authored.given_names == {"{앱이름}": "오빠달려"}

"""The Christmas finale selects its portraits for each confession outcome."""

# ruff: noqa: S101

from pathlib import Path

from app.scenario_content import Dialogue, Expression
from app.scenarios import prologue_v22, prologue_v23, validate_draft

CHRISTMAS_VERSION = 23


def test_christmas_portraits_are_registered_and_used_by_all_three_routes() -> None:
    """Every route should show the confession and its two possible answers."""
    draft = prologue_v23()
    validate_draft(draft)
    assert draft.version == CHRISTMAS_VERSION
    events = {event.name: event for event in draft.events}
    for letter in "abc":
        heroine = f"heroine_{letter}"
        confession = events[f"confession_{letter}"].content.steps
        assert confession[:2] == [
            Expression(type="expression", character_id="player", expression="confession"),
            Expression(type="expression", character_id=heroine, expression="confession"),
        ]
        couple = events[f"ending_couple_{letter}"].content.steps
        assert any(
            isinstance(step, Dialogue)
            and step.speaker_id == heroine
            and step.expression == "accepted"
            for step in couple
        )
        assert Expression(type="expression", character_id="player", expression="accepted") in couple
        for name in (f"ending_open_{letter}", f"ending_solo_{letter}"):
            steps = events[name].content.steps
            heroine_answer = next(
                index
                for index, step in enumerate(steps)
                if isinstance(step, Dialogue) and step.speaker_id == heroine
            )
            assert steps[heroine_answer].expression == "rejected"
            assert steps[heroine_answer + 1] == Expression(
                type="expression", character_id="player", expression="rejected"
            )


def test_every_christmas_expression_has_a_sprite() -> None:
    """The catalog's special expressions must have image files on disk."""
    root = Path(__file__).resolve().parents[2] / "frontend/public/assets/characters"
    for character in ("prince", "heroine_a", "heroine_b", "heroine_c"):
        for expression in ("neutral", "smile", "confession", "accepted", "rejected"):
            assert (root / character / "christmas" / f"{expression}.webp").is_file()


def test_new_expressions_do_not_change_the_previous_scenario_version() -> None:
    """Publishing version 23 must not mutate the shared lines used by version 22."""
    prologue_v23()
    previous = prologue_v22()
    validate_draft(previous)
    assert previous.version != CHRISTMAS_VERSION

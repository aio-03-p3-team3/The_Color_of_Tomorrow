"""Register and validate scenarios before publishing them."""

import argparse
from collections.abc import Iterable
from datetime import date
from importlib.resources import files
from pathlib import Path
from uuid import UUID, uuid4

from pydantic import TypeAdapter
from sqlalchemy import Connection, insert, update

from app.affection import MAJOR_CHANGE, STANDARD_CHANGE
from app.database import database_url, game_engine, upgrade_sqlite
from app.scenario_content import (
    ORDINARY_CHOICE_COUNT,
    AssetCatalog,
    ChoiceRequest,
    Condition,
    Dialogue,
    DraftEvent,
    EndingStep,
    Expression,
    GenerateDialogue,
    Observation,
    ScenarioDraft,
    StoryEvent,
)
from app.schema import scenario_asset_catalogs, scenario_events, scenario_metadata
from app.settings import get_settings

DEFAULT_SCENARIO = "winter_confession"


class InvalidScenarioError(ValueError):
    """Raised when a draft cannot be safely published."""


def _unique(values: Iterable[str], message: str) -> set[str]:
    names: set[str] = set()
    for value in values:
        if value in names:
            raise InvalidScenarioError(message)
        names.add(value)
    return names


def _choice_names(event: DraftEvent) -> set[str]:
    requests = [
        step.decision if isinstance(step, GenerateDialogue) else step
        for step in event.content.steps
        if isinstance(step, ChoiceRequest) or (isinstance(step, GenerateDialogue) and step.decision)
    ]
    _unique((step.name for step in requests), f"{event.name}: duplicate choice request")
    return _unique(
        (choice.name for step in requests for choice in step.choices),
        f"{event.name}: duplicate choice name",
    )


def _check_reference(
    current: DraftEvent, condition: Condition, events: dict[str, DraftEvent]
) -> None:
    prerequisite = events.get(condition.event_name)
    if (
        prerequisite is None
        or prerequisite.slot >= current.slot
        or condition.choice_name not in _choice_names(prerequisite)
    ):
        message = f"{current.name}: condition must reference a known choice in an earlier scene"
        raise InvalidScenarioError(message)


def _check_jump(
    current: DraftEvent, destination: str, events: dict[str, DraftEvent], choice: str | None = None
) -> None:
    target = events.get(destination)
    if target is None or target.slot <= current.slot:
        message = f"{current.name}: {destination} must be a later scene in this version"
        raise InvalidScenarioError(message)
    selection = Condition(event_name=current.name, choice_name=choice) if choice else None
    if target.required is not None and target.required not in (selection, current.required):
        message = f"{current.name}: {destination} requires an incompatible choice"
        raise InvalidScenarioError(message)


def _check_assets(event: DraftEvent, catalog: AssetCatalog) -> None:
    content = event.content
    cast = set(content.character_ids)
    if (
        not cast <= catalog.characters.keys()
        or (content.background_id is not None and content.background_id not in catalog.backgrounds)
        or (content.bgm_id is not None and content.bgm_id not in catalog.music)
    ):
        message = f"{event.name}: unknown background, music, or character"
        raise InvalidScenarioError(message)
    for step in content.steps:
        if isinstance(step, Expression):
            character, expression = step.character_id, step.expression
        elif isinstance(step, Dialogue):
            character, expression = step.speaker_id, step.expression
            if character == "player" and expression is None:
                continue
        else:
            continue
        if character not in cast or (
            expression is not None and expression not in catalog.characters[character]
        ):
            message = f"{event.name}: unknown asset for {character}"
            raise InvalidScenarioError(message)


def _check_ending(event: DraftEvent, step: EndingStep, events: dict[str, DraftEvent]) -> None:
    if step is not event.content.steps[-1] or event.content.jump_to is not None:
        message = f"{event.name}: an ending must be the final step of a terminal scene"
        raise InvalidScenarioError(message)
    if (step.when is not None or step.affection_target is not None) != (step.matched is not None):
        message = f"{event.name}: conditional endings require both a condition and result"
        raise InvalidScenarioError(message)
    if step.affection_target is not None:
        _check_affection_ending(event, step)
    if step.when is not None:
        _check_reference(event, step.when, events)
    if any(
        result.result.target_id is not None
        and result.result.target_id not in event.content.character_ids
        for result in (step.default, step.matched)
        if result is not None
    ):
        message = f"{event.name}: ending target is outside the scene cast"
        raise InvalidScenarioError(message)


def _check_affection_ending(event: DraftEvent, step: EndingStep) -> None:
    target = step.affection_target
    if (
        step.when is not None
        or target not in event.content.character_ids
        or step.default.result.outcome != "rejected"
        or step.default.result.target_id != target
        or step.matched.result.outcome != "couple"
        or step.matched.result.target_id != target
    ):
        message = f"{event.name}: score-based endings require both outcomes for the same target"
        raise InvalidScenarioError(message)


def _check_observations(event: DraftEvent, step: StoryEvent) -> None:
    if not step.affection_delta.keys() <= {item.character_id for item in step.observations}:
        message = f"{event.name}: fact affection changes must target its observers"
        raise InvalidScenarioError(message)
    for item in step.observations:
        if item.character_id not in event.content.character_ids:
            message = f"{event.name}: observer is outside the scene cast"
            raise InvalidScenarioError(message)
        if (item.observation_type == "told") != (step.reported_event is not None):
            message = f"{event.name}: observations of a report require its source"
            raise InvalidScenarioError(message)
        if (item.emotion is None) != (item.intensity is None) or (
            item.emotion is not None and (item.emotion == "neutral") != (item.intensity == 0)
        ):
            message = f"{event.name}: invalid observer emotion"
            raise InvalidScenarioError(message)


def _check_story_events(draft: ScenarioDraft) -> None:
    facts: dict[str, DraftEvent] = {}
    for event in sorted(draft.events, key=lambda entry: entry.slot):
        authored_facts = (
            fact
            for step in event.content.steps
            for fact in (step.required_facts if isinstance(step, GenerateDialogue) else [step])
            if isinstance(fact, StoryEvent)
        )
        for step in authored_facts:
            if step.name in facts or len({item.character_id for item in step.observations}) != len(
                step.observations
            ):
                message = f"{event.name}: duplicate fact name or observer"
                raise InvalidScenarioError(message)
            if step.reported_event is not None:
                source = facts.get(step.reported_event)
                if source is None or (
                    source.required is not None and source.required != event.required
                ):
                    message = f"{event.name}: a report must reference an earlier fact on its route"
                    raise InvalidScenarioError(message)
            _check_observations(event, step)
            facts[step.name] = event


def _check_generation(event: DraftEvent) -> None:
    content = event.content
    has_generated_dialogue = any(isinstance(step, GenerateDialogue) for step in content.steps)
    if (content.mode == "generated") != has_generated_dialogue:
        message = f"{event.name}: generated mode requires a generate_dialogue step and vice versa"
        raise InvalidScenarioError(message)
    if has_generated_dialogue:
        if not content.character_ids:
            message = f"{event.name}: generated dialogue requires a scene cast"
            raise InvalidScenarioError(message)
        _unique(content.character_ids, f"{event.name}: duplicate character in generated scene cast")
    for step in content.steps:
        if not isinstance(step, GenerateDialogue):
            continue
        if not step.personas.keys() <= set(content.character_ids):
            message = f"{event.name}: generation personas must reference the scene cast"
            raise InvalidScenarioError(message)
        earlier = set()
        for fact in step.required_facts:
            if fact.reported_event is not None and fact.reported_event not in earlier:
                message = f"{event.name}: a generated report requires an earlier fact in its block"
                raise InvalidScenarioError(message)
            earlier.add(fact.name)
        if step.decision is not None:
            _check_generated_decision(event, step.decision)


def _check_generated_decision(event: DraftEvent, decision: ChoiceRequest) -> None:
    if len(decision.choices) != ORDINARY_CHOICE_COUNT or any(
        choice.jump_to for choice in decision.choices
    ):
        message = f"{event.name}: a generated decision requires three options without jumps"
        raise InvalidScenarioError(message)
    _check_choice_affection(event, decision)


def _check_step_references(event: DraftEvent, events: dict[str, DraftEvent]) -> None:
    for step in event.content.steps:
        if isinstance(step, EndingStep):
            _check_ending(event, step, events)
        if isinstance(step, ChoiceRequest):
            _check_choice_affection(event, step)
            for choice in step.choices:
                if choice.jump_to is not None:
                    _check_jump(event, choice.jump_to, events, choice.name)


def _check_choice_affection(event: DraftEvent, step: ChoiceRequest) -> None:
    cast = set(event.content.character_ids)
    if any(
        choice.affection_delta and not choice.affection_delta.keys() <= cast
        for choice in step.choices
    ):
        message = f"{event.name}: choice affection changes must target the scene cast"
        raise InvalidScenarioError(message)


def validate_draft(draft: ScenarioDraft) -> None:
    """Validate chronology, scene references, cast, media and all step names."""
    _unique((event.name for event in draft.events), "Scene names must be unique")
    events = {event.name: event for event in draft.events}
    slots = {event.slot for event in draft.events}
    if len(slots) != len(events):
        message = "Scenes must have distinct dates and orders"
        raise InvalidScenarioError(message)
    for event in draft.events:
        if not draft.start_date <= event.game_date <= draft.end_date:
            message = f"{event.name}: date is outside the version"
            raise InvalidScenarioError(message)
        _check_assets(event, draft.catalog)
        _check_generation(event)
        _choice_names(event)
        if event.required is not None:
            _check_reference(event, event.required, events)
        if event.content.jump_to is not None:
            _check_jump(event, event.content.jump_to, events)
        _check_step_references(event, events)
    _check_story_events(draft)
    first = min(draft.events, key=lambda event: event.slot)
    if first.required is not None:
        message = "The first scene must be available without a prior choice"
        raise InvalidScenarioError(message)


def register_and_publish(connection: Connection, draft: ScenarioDraft) -> UUID:
    """Insert and publish a new version in the caller's transaction."""
    validate_draft(draft)
    scenario_id = uuid4()
    connection.execute(
        insert(scenario_metadata).values(
            id=scenario_id, **draft.model_dump(exclude={"events", "catalog"})
        )
    )
    if any(event.content.mode == "generated" for event in draft.events):
        connection.execute(
            insert(scenario_asset_catalogs).values(
                scenario_id=scenario_id, catalog=draft.catalog.model_dump(mode="json")
            )
        )
    event_ids = {event.name: uuid4() for event in draft.events}
    for event in sorted(draft.events, key=lambda entry: entry.slot):
        condition = event.required
        connection.execute(
            insert(scenario_events).values(
                id=event_ids[event.name],
                scenario_id=scenario_id,
                name=event.name,
                game_date=event.game_date,
                event_order=event.event_order,
                required_event_id=event_ids[condition.event_name] if condition else None,
                required_choice_name=condition.choice_name if condition else None,
                content=event.content.model_dump(
                    mode="json", exclude_none=True, exclude_defaults=True
                ),
            )
        )
    connection.execute(
        update(scenario_metadata)
        .where(scenario_metadata.c.id == scenario_id)
        .values(status="published")
    )
    return scenario_id


def prologue_v1() -> ScenarioDraft:
    """Load the version-one manuscript bundled in the backend package."""
    manuscript = files("app").joinpath("content", "prologue_v1.json")
    return ScenarioDraft.model_validate_json(manuscript.read_bytes())


def prologue_v2() -> ScenarioDraft:
    """Apply the authored relationship balance while keeping version-one saves playable."""
    draft = prologue_v1()
    draft.version = 2
    events = {event.name: event for event in draft.events}
    invitation = next(
        step for step in events["cafe_invitation"].content.steps if isinstance(step, ChoiceRequest)
    )
    options = {option.name: option for option in invitation.choices}
    for letter in "abc":
        heroine = f"heroine_{letter}"
        options[f"invite_{heroine}"].affection_delta = {heroine: STANDARD_CHANGE}
        date = events[f"date_{letter}"]
        fulfilled = StoryEvent(
            type="story_event",
            name=f"kept_promise_{letter}",
            affection_delta={heroine: MAJOR_CHANGE},
            observations=[
                Observation(
                    character_id=heroine,
                    observation_type="experienced",
                    known_fact="황태자가 약속한 만남에 왔다.",
                )
            ],
        )
        date.content.steps.insert(2, fulfilled)
        ending = events[f"christmas_ending_{letter}"].content.steps[-1]
        ending.when = None
        ending.affection_target = heroine
    return draft


def prologue_v3() -> ScenarioDraft:
    """Open with the 12/1 palace briefing and classroom scene before the existing story."""
    draft = prologue_v2()
    draft.version = 3
    draft.start_date = date(2026, 12, 1)
    manuscript = files("app").joinpath("content", "prologue_v3_opening.json")
    opening = TypeAdapter(list[DraftEvent]).validate_json(manuscript.read_bytes())
    draft.events = [*opening, *draft.events]
    draft.catalog.backgrounds |= {"palace_office_morning", "classroom_day"}
    draft.catalog.characters["minjae"] = set()
    return draft


def prologue_v4() -> ScenarioDraft:
    """Let the Director write the 12/2 and 12/3 first meetings as generated scenes."""
    draft = prologue_v3()
    draft.version = 4
    manuscript = files("app").joinpath("content", "prologue_v4_first_meetings.json")
    meetings = TypeAdapter(list[DraftEvent]).validate_json(manuscript.read_bytes())
    draft.events = [*draft.events[:2], *meetings, *draft.events[2:]]
    draft.catalog.backgrounds |= {"gym_track_evening", "study_room_evening"}
    return draft


def prologue_v5() -> ScenarioDraft:
    """Drop the old 12/10 cafe manuscript; the 설정집 story stops after 12/3 for now."""
    draft = prologue_v4()
    draft.version = 5
    kept = {
        "palace_briefing",
        "classroom_first_signup",
        "track_first_meeting",
        "study_first_lesson",
    }
    draft.events = [event for event in draft.events if event.name in kept]
    draft.events.append(
        DraftEvent.model_validate(
            {
                "name": "to_be_continued",
                "game_date": "2026-12-03",
                "event_order": 90,
                "content": {
                    "title": "다음 장면 준비 중",
                    "steps": [
                        {
                            "type": "narration",
                            "text": "다음 장면 준비 중입니다. 여기까지 플레이해 주셔서 고마워요.",
                        }
                    ],
                },
            }
        )
    )
    draft.end_date = date(2026, 12, 3)
    return draft


PLAYER_PERSONA = (
    "이율(율). 1월 1일 즉위를 앞둔 황태자로, 가명으로 학원·과외·운동을 다니며 정체를 숨긴다. "
    "기품 있고 여유로우며 조금 거만하게 말하지만, 진심일 때 여유가 흔들린다. "
    "반말과 존댓말은 상대에 맞춘다. 황태자라는 사실과 궁과의 관계를 "
    "스스로 밝히지 않는다. 대사는 한두 문장으로 짧게."
)
HEROINE_B_PERSONA = (
    "석도희. 현업 개발자이자 율의 개인 과외 선생님. 도도하고 냉철하며 정확한 말을 원한다. 비유로 "
    "설명하는 데 능하고, 호감이 생기면 시선을 피하거나 말끝을 흐린다. 존댓말. 율을 부를 때는 "
    "반드시 '{가명} 씨'라고 쓴다."
)
HEROINE_C_PERSONA = (
    "나달리. 한결생활체육관에서 운동하는 밝고 활발한 사람. 처음 보는 사람에게도 먼저 말을 걸고 "
    "내기를 좋아한다. 말투는 짧고 장난스럽다. 율을 초보자로 본다. 이름을 알게 되면 '{가명} 씨'라고 "
    "부른다."
)


def prologue_v6() -> ScenarioDraft:
    """Play 12/2 and 12/3 as beat loops: progression beats, then a player turn, repeated."""
    draft = prologue_v5()
    draft.version = 6
    manuscript = (
        files("app")
        .joinpath("content", "prologue_v6_beat_loop.json")
        .read_text(encoding="utf-8")
        .replace("PLAYER_PERSONA", PLAYER_PERSONA)
        .replace("HEROINE_B_PERSONA", HEROINE_B_PERSONA)
        .replace("HEROINE_C_PERSONA", HEROINE_C_PERSONA)
    )
    meetings = {
        event.name: event for event in TypeAdapter(list[DraftEvent]).validate_json(manuscript)
    }
    draft.events = [meetings.get(event.name, event) for event in draft.events]
    draft.catalog.characters["player"] = {"smile", "sad", "surprised", "angry"}
    return draft


def prologue_v7() -> ScenarioDraft:
    """Shorter first meetings: two player turns each, no place change without a new background."""
    draft = prologue_v6()
    draft.version = 7
    manuscript = (
        files("app")
        .joinpath("content", "prologue_v7_short_scenes.json")
        .read_text(encoding="utf-8")
        .replace("PLAYER_PERSONA", PLAYER_PERSONA)
        .replace("HEROINE_B_PERSONA", HEROINE_B_PERSONA)
        .replace("HEROINE_C_PERSONA", HEROINE_C_PERSONA)
    )
    meetings = {
        event.name: event for event in TypeAdapter(list[DraftEvent]).validate_json(manuscript)
    }
    draft.events = [meetings.get(event.name, event) for event in draft.events]
    return draft


TRACK_SECOND_OBJECTIVE = (
    "율의 손목시계에 궁 일정 알림이 울리고, 율이 자꾸 시계를 본다. 달리가 그걸 눈치채고 "
    '급한 일이 있냐고 묻는다. 율의 대답에 달리는 "그럼 걷죠. 걷지 말란 소리는 안 했잖아요."라며 '
    "트랙 바깥쪽에서 걸음을 맞추고, 걷기 모임 전단을 건넨다. 율의 정체는 드러나지 않는다. "
    "달리는 율을 초보자로 기억한다."
)


def prologue_v8() -> ScenarioDraft:
    """Keep the track scene to its cast: the palace reminder is a watch alarm, not a guard."""
    draft = prologue_v7()
    draft.version = 8
    for event in draft.events:
        if event.name != "track_first_meeting":
            continue
        markers = [step for step in event.content.steps if isinstance(step, GenerateDialogue)]
        second = markers[1]
        second.objective = TRACK_SECOND_OBJECTIVE
        second.fallback_narration = "율의 손목시계가 짧게 진동한다."
    return draft


def main() -> None:
    """Publish a new version from an authoring file."""
    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument(
        "file", type=Path, help="Scenario draft JSON, including the version catalog"
    )
    draft = ScenarioDraft.model_validate_json(parser.parse_args().file.read_bytes())
    engine = game_engine(database_url(get_settings()))
    try:
        if engine.dialect.name == "sqlite":
            engine = engine.execution_options(schema_translate_map={"game": None})
            upgrade_sqlite(engine)
        with engine.begin() as connection:
            scenario_id = register_and_publish(connection, draft)
        print(scenario_id)  # noqa: T201 - command output.
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()

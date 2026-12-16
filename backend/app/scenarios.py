"""Register and validate scenarios before publishing them."""

import argparse
import re
from collections.abc import Iterable
from datetime import date
from importlib.resources import files
from pathlib import Path
from uuid import UUID, uuid4

from pydantic import TypeAdapter
from sqlalchemy import Connection, insert, update

from app.affection import MAJOR_CHANGE, SMALL_CHANGE, STANDARD_CHANGE
from app.database import database_url, game_engine, upgrade_sqlite
from app.scenario_content import (
    ORDINARY_CHOICE_COUNT,
    AssetCatalog,
    ChoiceRequest,
    Condition,
    ContentStep,
    Dialogue,
    DraftEvent,
    EndingStep,
    EndingText,
    EventContent,
    Expression,
    GenerateDialogue,
    Narration,
    Observation,
    ScenarioDraft,
    StoryEvent,
)
from app.scenario_runtime import ACCEPTED, DECLINED
from app.schema import scenario_asset_catalogs, scenario_events, scenario_metadata
from app.settings import get_settings
from app.story import Ending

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
    names = _unique(
        (choice.name for step in requests for choice in step.choices),
        f"{event.name}: duplicate choice name",
    )
    # A confession option also records the heroine's answer (Option.verdict).
    if any(choice.verdict for step in requests for choice in step.choices):
        names |= {ACCEPTED, DECLINED}
    return names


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
    draft.catalog.characters["minjae"] = {"reporting", "working"}  # Published ID; displays 진영.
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


CHOICE_LINES = {
    "laps_bet": "그럼 내기할래요? 누가 더 오래 뛰나.",
    "ask_tip": "그럼 어떻게 뛰어야 하는데요?",
    "keep_cool": "걱정 마요. 아직 여유 있으니까.",
    "admit_mistake": "확인은… 안 했습니다. 그냥 다시 눌렀어요.",
    "ask_question": "실패했는지는 어떻게 확인하는 겁니까?",
    "deflect": "보통은 누가 알려 줘서요.",
    "summary_check": "응답이 없으면 먼저 실패했는지부터 확인한다.",
    "summary_joke": "진동벨은 제가 들고 기다리죠.",
    "summary_ask": "확인하는 방법, 한 번만 더 알려 주세요.",
}


def prologue_v9() -> ScenarioDraft:
    """Give each authored option the line 율 actually says when it is picked."""
    draft = prologue_v8()
    draft.version = 9
    for event in draft.events:
        for step in event.content.steps:
            decision = step.decision if isinstance(step, GenerateDialogue) else step
            if not isinstance(decision, ChoiceRequest):
                continue
            for option in decision.choices:
                option.line = CHOICE_LINES.get(option.name, option.line)
    return draft


HEROINE_A_PERSONA = (
    "한서윤. SK엔코아 동기이자 2인 프로젝트 짝, 화면 설계 담당. 주말엔 가족 빵집 일을 돕는다. "
    "누구에게나 다정하고 작은 변화를 잘 알아챈다. 조심스러운 해요체로 시작해 동갑인 걸 안 뒤로는 "
    "반말을 쓴다. 정말 속상하면 다시 존댓말을 쓴다. 율을 부를 때는 '{가명}'이라고 쓴다."
)

# 12/1~12/3 다듬기: 첫 만남마다 누가 누구인지, 왜 거기 있는지부터 분명하게.
OPENING_LINES = [
    {"type": "narration", "text": "35분 뒤, 궁의 차는 신대방동 골목 하나 전에서 멈췄다."},
]
CLASSROOM_TAIL = [
    {
        "type": "dialogue",
        "speaker_id": "heroine_a",
        "text": "저는 한서윤이에요. 2인 실습은 옆자리끼리 짝이래요.",
    },
    {"type": "dialogue", "speaker_id": "player", "text": "{가명}입니다. 잘 부탁합니다."},
    {
        "type": "narration",
        "text": "궁에서는 아무도 내 옆자리를 묻지 않는다. 여기서는 그게 첫 규칙이었다.",
    },
]
FIRST_MEETING_SETUP = {
    "track_first_meeting": (
        "율은 궁 일정 틈에 체력 관리를 하러 동네 체육관에 처음 왔다. 달리와는 처음 보는 사이다. "
    ),
    "study_first_lesson": (
        "율이 따로 구한 개인 과외 첫 시간이다. 도희가 자기를 현업 개발자 석도희라고 짧게 소개한다. "
    ),
}
MEETING_INTROS = {
    "track_first_meeting": "학원 수업이 끝난 저녁, 궁에 돌아가기 전 한 시간이 비었다.",
    "study_first_lesson": "학원에서 못 따라간 부분을 메우려고, 따로 과외를 구했다.",
}


def prologue_v10() -> ScenarioDraft:
    """설정집 연표대로 12/4~12/25까지 잇고, 12/1~12/3 첫 만남을 매끄럽게 다듬는다."""
    draft = prologue_v9()
    draft.version = 10
    draft.events = [event for event in draft.events if event.name != "to_be_continued"]
    for event in draft.events:
        steps = event.content.steps
        if event.name == "classroom_first_signup":
            event.content.steps = [
                *[Narration.model_validate(step) for step in OPENING_LINES],
                *steps,
                *TypeAdapter(list[ContentStep]).validate_python(CLASSROOM_TAIL),
            ]
        if event.name in FIRST_MEETING_SETUP:
            first = next(step for step in steps if isinstance(step, GenerateDialogue))
            first.objective = FIRST_MEETING_SETUP[event.name] + first.objective
            steps.insert(1, Narration(type="narration", text=MEETING_INTROS[event.name]))
    manuscript = (
        files("app")
        .joinpath("content", "december_v10.json")
        .read_text(encoding="utf-8")
        .replace("PLAYER_PERSONA", PLAYER_PERSONA)
        .replace("HEROINE_A_PERSONA", HEROINE_A_PERSONA)
        .replace("HEROINE_B_PERSONA", HEROINE_B_PERSONA)
        .replace("HEROINE_C_PERSONA", HEROINE_C_PERSONA)
    )
    december = TypeAdapter(list[DraftEvent]).validate_json(manuscript)
    draft.events = [*draft.events, *december]
    draft.catalog.backgrounds |= {
        event.content.background_id for event in december if event.content.background_id
    }
    draft.end_date = date(2026, 12, 25)
    return draft


HANJARI_ASK = (
    "서윤이 2인 프로젝트 주제가 막막하다고 말한다. 율이 어제 체육관 러닝 모임 신청이 종이 "
    "명단이라 매번 꼬인다는 얘기를 꺼내고, 서윤이 '모임 신청 앱'을 떠올린다. 서윤이 이름은 "
    "율이 지어 달라며 노트를 내미는 데서 멈춘다. 앱 이름을 먼저 제안하지 않는다."
)
HANJARI_NAMED = (
    "율이 지은 앱 이름은 '{앱이름}'이다. 서윤이 그 이름을 한 번 소리 내어 불러 보고 마음에 들어 "
    "한다. 서윤은 신청 화면을, 율은 신청 처리를 맡는다. 서윤이 첫 시험 사용자로 러닝 모임 운영진을 "
    "찾자고 하고, 율은 트랙의 그 사람(달리)을 떠올린다. 학원·과외·운동이 한 프로젝트로 이어진다."
)


def prologue_v11() -> ScenarioDraft:
    """앱 이름처럼 무언가에 이름을 짓는 순간은 플레이어가 직접 입력한다."""
    draft = prologue_v10()
    draft.version = 11
    renamed = (
        TypeAdapter(list[DraftEvent]).dump_json(draft.events).decode().replace("한자리", "{앱이름}")
    )
    draft.events = TypeAdapter(list[DraftEvent]).validate_json(renamed)
    pitch = next(event for event in draft.events if event.name == "hanjari_pitch")
    pitch.content.title = "앱 이름 짓기"
    opening, start, named = pitch.content.steps
    start.objective = HANJARI_ASK
    start.player_input = None
    start.reaction_turns = None
    start.turn_limit = 2
    start.fallback_narration = "서윤이 노트 여백에 네모 칸 하나를 그리고 펜을 내민다."
    named.objective = HANJARI_NAMED
    named.fallback_narration = "서윤이 화면 맨 위에 앱 이름을 크게 적는다."
    pitch.content.steps = [
        opening,
        start,
        Narration(type="narration", text="앱 이름을 입력하세요.", input="app_name"),
        Narration(type="narration", text="노트 여백의 네모 칸에 이름을 적었다. ‘{앱이름}’."),  # noqa: RUF001
        named,
    ]
    return draft


PLAYER_PERSONA_V12 = (
    "이율(율). 1월 1일 즉위를 앞둔 황태자로, 가명으로 학원·과외·운동을 다니며 정체를 숨긴다. "
    "기품 있고 여유로우며 조금 거만하게 말하지만, 진심일 때 여유가 흔들린다. "
    "처음 만난 사람, 학원 동기, 과외 선생님에게는 존댓말(해요체)을 쓰고, 반말하기로 한 뒤에만 "
    "반말한다. 진영에게만 처음부터 반말. 황태자라는 사실과 궁과의 관계를 "
    "스스로 밝히지 않는다. 대사는 한두 문장으로 짧게."
)
# 12/1: 율이 누구이고 왜 가명으로 학원에 가는지 먼저 알려 준다.
BRIEFING_SETUP = [
    {"type": "narration", "text": "이율. 새해 첫날 즉위를 앞둔 황태자다."},
    {
        "type": "dialogue",
        "speaker_id": "minjae",
        "text": "오늘부터 한 달, 신대방동 SK엔코아 단기 과정입니다. 직접 요청하신 일정이죠.",
    },
    {
        "type": "dialogue",
        "speaker_id": "player",
        "text": "신년 협력 자리에서 아는 척만 할 순 없잖아.",
    },
    {
        "type": "dialogue",
        "speaker_id": "minjae",
        "text": "성인이 되신 뒤 얼굴은 공개된 적이 없습니다. 그곳에선 아무도 전하를 모릅니다.",
    },
    {
        "type": "dialogue",
        "speaker_id": "player",
        "text": "그러니까 가는 거야. 황태자 말고, 그냥 수강생으로.",
    },
    {
        "type": "dialogue",
        "speaker_id": "minjae",
        "text": "그럼 수강생 표시명은 직접 정하셔야 합니다.",
    },
]
THIRD_PERSON = {
    "태어나서 처음으로, 내 이름을 정하는 데 내 의견이 들어갔다.": (
        "태어나서 처음으로, 율의 이름을 정하는 데 율의 의견이 들어갔다."
    ),
    "궁에 한 명. 여기 두 명. 9시 58분인데 벌써 내가 셋이다.": (
        "궁에 한 명, 명단에 두 명. 9시 58분인데 벌써 율이 셋이다."
    ),
    "궁에서는 아무도 내 옆자리를 묻지 않는다. 여기서는 그게 첫 규칙이었다.": (
        "궁에서는 아무도 율의 옆자리를 묻지 않았다. 여기서는 그게 첫 규칙이었다."
    ),
    "사흘 뒤면 공식 초상이 공개된다. 그 전에, 내 입으로 먼저 말하기로 했다.": (
        "사흘 뒤면 공식 초상이 공개된다. 그 전에 율은 자기 입으로 먼저 말하기로 했다."
    ),
    "달리와는 처음 보는 사이다. ": "달리와는 처음 보는 사이라 서로 존댓말을 쓴다. ",
    "12월 2일 19:20, 한결생활체육관 트랙. 같은 사람에게 두 번째로 따라잡혔다.": (
        "12월 2일 19:20, 한결생활체육관 트랙."
    ),
    "학원 수업이 끝난 저녁, 궁에 돌아가기 전 한 시간이 비었다.": (
        "학원 수업이 끝난 저녁, 궁에 돌아가기 전 한 시간이 비었다. 율은 처음 온 체육관 트랙을 "
        "뛰고 있다. 옆 레인의 여자가 벌써 두 번째로 율을 앞지른다."
    ),
}
TRACK_SECOND_V12 = (
    "율의 손목시계에 궁 일정 알림이 울리고, 율이 자꾸 시계를 본다. 달리가 그걸 눈치채고 급한 일이 "
    "있냐고 묻는다. 율의 대답에 달리는 '그럼 걷죠. 걷지 말란 소리는 안 했잖아요.'라며 트랙 "
    "바깥쪽에서 걸음을 맞춘다. 달리는 자기가 운영진인 동네 러닝 모임 '한 바퀴'의 걷기 초보반 "
    "전단을 건네며, 신청은 체육관 앞 종이 명단에 이름을 적는 방식이라 매번 꼬인다고 투덜댄다. "
    "두 사람은 처음 보는 사이라 서로 존댓말을 쓴다. 율의 정체는 드러나지 않는다."
)
STUDY_CLOSE_FROM = "도희는 율을 질문이 많은 수강생으로 기억한다."
STUDY_CLOSE_TO = (
    "율이 성실하게 설명하면 도희는 율을 질문이 많은 수강생으로 기억한다. 율의 말이 무례하면 "
    "도희는 선을 긋고 수업을 짧게 끝낸다."
)
HANJARI_ASK_V12 = (
    "서윤이 2인 프로젝트 주제가 막막하다고 말한다. 율이 체육관에서 받은 러닝 모임 전단을 꺼내며 "
    "신청이 종이 명단이라 매번 꼬인다더라는 얘기를 하고, 서윤이 '모임 신청 앱'을 떠올린다. "
    "서윤이 동갑인 걸 알고 먼저 반말하자고 제안한다. 서윤이 앱 이름은 율이 지어 달라며 노트를 "
    "내미는 데서 멈춘다. 앱 이름을 먼저 제안하지 않는다."
)
# 장면마다 마무리 한 줄. 다음 날로 넘어가기 전에 장면이 끝났다는 걸 보여 준다.
CLOSINGS = {
    "track_first_meeting": (
        "율은 전단을 접어 주머니에 넣었다. 달리는 손을 흔들고 다시 트랙으로 돌아갔다."
    ),
    "study_first_lesson": "50분 타이머가 울리고, 첫 수업이 끝났다.",
    "hanjari_pitch": "그날 율의 노트 첫 장에 ‘{앱이름}’이 적혔다.",  # noqa: RUF001
    "late_notice": "율은 실행 방법을 적어 두자는 말을 끝내 꺼내지 못했다.",
    "last_lesson": "스터디룸 불이 꺼지고, 과외는 그렇게 끝났다.",
    "demo_failure": (
        "녹화본은 오후 보충 시연부터 시작했다. 화면에는 한 줄만 남았고, 영상에는 율만 남았다."
    ),
}
ROUTE_CLOSINGS = {
    "free05": "{nm}{wa} 헤어질 무렵, 둘 사이의 거리가 조금 가까워졌다.",
    "free09": "{nm}{wa} 헤어질 무렵, 둘 사이의 거리가 조금 가까워졌다.",
    "free12": "{nm}{wa} 헤어질 무렵, 둘 사이의 거리가 조금 가까워졌다.",
    "card": "카드는 {nm}의 손에 남았다. 빈칸 하나가 채워졌다.",
    "date": "둘은 그날 그렇게 헤어졌다. 25일 약속이 하나 생겼다.",
    "news": "끊긴 통화 화면 위로 궁의 번호가 계속 깜박였다.",
    "action": "그날 율이 한 일과 하지 못한 일이 함께 남았다.",
    "reconnect": "23일, 율은 {nm}에게 할 말을 정했다.",
    "reveal": "온실 유리 지붕 위로 눈이 쌓였다. 대답은 내일로 남았다.",
    "repair": "크리스마스까지 하루가 남았다.",
}
NAMES = {"a": "서윤", "b": "도희", "c": "달리"}


def prologue_v12() -> ScenarioDraft:
    """대화 기록 피드백: 설정 설명, 3인칭 내레이션, 존댓말, 근거 있는 연결, 장면 마무리."""
    draft = prologue_v11()
    draft.version = 12
    dumped = TypeAdapter(list[DraftEvent]).dump_json(draft.events).decode()
    dumped = dumped.replace(_json_text(PLAYER_PERSONA), _json_text(PLAYER_PERSONA_V12))
    for before, after in THIRD_PERSON.items():
        dumped = dumped.replace(_json_text(before), _json_text(after))
    dumped = dumped.replace(_json_text(STUDY_CLOSE_FROM), _json_text(STUDY_CLOSE_TO))
    draft.events = TypeAdapter(list[DraftEvent]).validate_json(dumped)
    steps = TypeAdapter(list[ContentStep])
    for event in draft.events:
        content = event.content
        markers = [step for step in content.steps if isinstance(step, GenerateDialogue)]
        if event.name == "palace_briefing":
            name_input = next(
                index
                for index, step in enumerate(content.steps)
                if isinstance(step, Narration) and step.input == "name"
            )
            content.steps[name_input:name_input] = steps.validate_python(BRIEFING_SETUP)
        if event.name == "track_first_meeting":
            markers[1].objective = TRACK_SECOND_V12
        if event.name == "hanjari_pitch":
            markers[0].objective = HANJARI_ASK_V12
        prefix, _, letter = event.name.rpartition("_")
        if event.name.startswith("free") and letter in NAMES:
            content.steps.insert(
                1,
                Narration(
                    type="narration",
                    text=f"율은 오늘 저녁을 {NAMES[letter]}{_with(NAMES[letter])} 보내기로 했다.",
                ),
            )
        closing = CLOSINGS.get(event.name)
        if closing is None and letter in NAMES and prefix in ROUTE_CLOSINGS:
            name = NAMES[letter]
            closing = ROUTE_CLOSINGS[prefix].format(nm=name, wa=_with(name))
        if closing and markers:
            content.steps.append(Narration(type="narration", text=closing))
    return draft


def _json_text(text: str) -> str:
    return TypeAdapter(str).dump_json(text).decode()[1:-1]


def _with(name: str) -> str:
    """Pick 과/와 after a Korean name by its final consonant."""
    return "과" if (ord(name[-1]) - 0xAC00) % 28 else "와"


def prologue_v13() -> ScenarioDraft:
    """동네 이름을 신대방동으로 바꾼다(신대방 교육관, 신대방 지하상가)."""
    draft = prologue_v12()
    draft.version = 13
    return draft


NO_NAME_NARRATION = {
    "태어나서 처음으로, 율의 이름을 정하는 데 율의 의견이 들어갔다.": (
        "태어나서 처음으로, 자기 이름을 자기 뜻으로 정했다."
    ),
    "궁에 한 명, 명단에 두 명. 9시 58분인데 벌써 율이 셋이다.": (
        "본명 하나에 명단 속 가명 둘. 9시 58분인데 그는 벌써 세 사람이 되었다."
    ),
    "궁에서는 아무도 율의 옆자리를 묻지 않았다.": "궁에서는 아무도 그의 옆자리를 묻지 않았다.",
}
EVENING_CLOSING = "{nm}{wa} 헤어질 무렵, 둘 사이의 거리가 조금 가까워졌다."
EVENING_CLOSING_V14 = "{nm}{wa} 보낸 저녁이 그렇게 지나갔다."


def prologue_v14() -> ScenarioDraft:
    """
    두 번째 대화 기록 피드백.

    처음엔 '나'였던 내레이션은 가명으로 바뀌어도 어색하지 않게 이름 없이 쓰고, 저녁 장면
    마무리는 대화가 어떻게 끝나도 맞도록 중립 문장으로 바꾼다.
    """
    draft = prologue_v13()
    draft.version = 14
    dumped = TypeAdapter(list[DraftEvent]).dump_json(draft.events).decode()
    replacements = dict(NO_NAME_NARRATION)
    for name in NAMES.values():
        wa = _with(name)
        before = EVENING_CLOSING.format(nm=name, wa=wa)
        replacements[before] = EVENING_CLOSING_V14.format(nm=name, wa=wa)
    for before, after in replacements.items():
        dumped = dumped.replace(_json_text(before), _json_text(after))
    draft.events = TypeAdapter(list[DraftEvent]).validate_json(dumped)
    return draft


# 진영(minjae)'s pose changes only at these lines: (event, step index) -> expression.
SECRETARY_POSES = {
    "palace_briefing": {1: "reporting", 12: "working"},
    "rehearsal_notice": {1: "reporting", 5: "working"},
}


def prologue_v15() -> ScenarioDraft:
    """진영은 보고할 때 reporting, 정해진 순간에만 working으로 자세를 바꾼다."""
    draft = prologue_v14()
    draft.version = 15
    draft.catalog.characters["minjae"] = {"reporting", "working"}
    for event in draft.events:
        for index, pose in SECRETARY_POSES.get(event.name, {}).items():
            step = event.content.steps[index]
            if not isinstance(step, Dialogue) or step.speaker_id != "minjae":
                message = f"{event.name} step {index} is not 진영's line"
                raise InvalidScenarioError(message)
            step.expression = pose
    return draft


CLEAR_SIGNUP = {
    "태어나서 처음으로, 자기 이름을 자기 뜻으로 정했다.": (
        "황태자로 태어나 처음으로, 이율은 남이 정해 주지 않은 이름을 직접 골랐다."
    ),
    "09:58, SK엔코아 신대방 교육관 402호. 화면에 ‘신청 결과를 확인하고 있습니다’가 남아 있다.": (  # noqa: RUF001
        "09:58, SK엔코아 신대방 교육관 402호. 첫 수업 전, 실습 명단에 이름을 올리는 시간이다."
    ),
    "그럼 실습 명단에 {가명} 님이 두 명인데요.": (
        "그럼 실습 명단에 {가명} 님이 두 번 올라갔어요. 첫 신청도 들어갔던 거예요."
    ),
    "본명 하나에 명단 속 가명 둘. 9시 58분인데 그는 벌써 세 사람이 되었다.": (
        "응답이 늦었을 뿐, 첫 신청은 이미 처리되어 있었다. "
        "명단에는 같은 이름이 두 줄 나란히 떠 있다."
    ),
}
SIGNUP_PRESS = (
    "율은 노트북으로 신청 버튼을 눌렀지만, 화면은 ‘신청 결과를 확인하고 있습니다’에서 "  # noqa: RUF001
    "멈춰 있다. 율은 버튼을 한 번 더 눌렀다."
)


def prologue_v16() -> ScenarioDraft:
    """402호 중복 신청 장면을 처음 보는 사람도 따라갈 수 있게 풀어 쓴다."""
    draft = prologue_v15()
    draft.version = 16
    dumped = TypeAdapter(list[DraftEvent]).dump_json(draft.events).decode()
    for before, after in CLEAR_SIGNUP.items():
        if _json_text(before) not in dumped:
            message = f"Missing line to rewrite: {before}"
            raise InvalidScenarioError(message)
        dumped = dumped.replace(_json_text(before), _json_text(after))
    draft.events = TypeAdapter(list[DraftEvent]).validate_json(dumped)
    signup = next(event for event in draft.events if event.name == "classroom_first_signup")
    signup.content.steps.insert(2, Narration(type="narration", text=SIGNUP_PRESS))
    return draft


# Days the story skips, told in a line or two at the start of the next day's first scene.
GAP_SUMMARIES = {
    "free_time_09": (
        "일요일부터 화요일까지는 금방 지나갔다. 일요일엔 궁에서 즉위식 예복을 맞췄고, "
        "평일엔 402호에서 {앱이름} 신청 화면을 다듬었다."
    ),
    "free_time_12": (
        "목요일과 금요일, 실습 시간마다 {앱이름} 신청 화면을 붙잡았다. "
        "저녁이면 궁으로 돌아가 신년 협력 자료를 읽었다."
    ),
    "rehearsal_notice": "일요일은 궁에서 보냈다. 즉위식까지 남은 날을 세는 달력이 한 장 넘어갔다.",
    "reveal": "22일은 하루 종일 궁에 묶여 있었다. 내일 할 말을 몇 번이나 고쳐 적었다.",
}
# What comes next, at the end of the day's last scene.
TEASERS = {
    "classroom_first_signup": "내일 저녁엔 궁에 돌아가기 전 한 시간이 빈다.",
    "track_first_meeting": "내일 저녁엔 따로 구한 과외 선생님과 첫 수업이 있다.",
    "study_first_lesson": "내일은 402호에서 2인 프로젝트 주제를 정하는 날이다.",
    "hanjari_pitch": "내일은 토요일이다. 학원도 궁 일정도 없는 저녁이 하나 생긴다.",
    "free05": "다음 빈 저녁은 수요일이다.",
    "free09": "토요일 저녁이 또 하나 남아 있다.",
    "free12": "월요일 아침엔 궁에서 일정 보고가 있다.",
    "rehearsal_notice": "내일은 402호 수업 뒤에 도희의 마지막 과외가 있다.",
    "last_lesson": "남은 열흘을 누구와 보낼지, 내일은 정해야 한다.",
    "card": "{nm}{wa}의 첫 약속은 내일이다.",
    "date": "내일 오전 10시, 402호에서 시연이 있다.",
}
# A short bridge over a long gap: a message from the heroine the evening was spent with.
EVENING_MESSAGES = {
    "free05": {
        "a": "오늘 고마웠어. 월요일에 신청 화면 같이 마저 보자.",
        "b": "오늘 정리한 내용, 다음 수업 전까지 한 번 더 읽어 오세요.",
        "c": "다음 주에도 트랙 나와! 이번엔 안 봐준다.",
    },
    "free12": {
        "a": "주말 잘 보내. 월요일에 {앱이름} 시연 연습하자.",
        "b": "월요일 수업 자료 보냈어요. 미리 한 번 봐 두세요.",
        "c": "일요일 아침 한 바퀴, 올 거지?",
    },
}
MESSAGE_ARRIVES = "그날 밤, 휴대폰에 {nm}의 메시지가 왔다."


def prologue_v17() -> ScenarioDraft:
    """날짜가 넘어갈 때 건너뛴 날 요약, 다음 일정 예고, 저녁 뒤 메시지 한 통을 넣는다."""
    draft = prologue_v16()
    draft.version = 17
    for event in draft.events:
        prefix, _, letter = event.name.rpartition("_")
        route = prefix if letter in NAMES else event.name
        name = NAMES.get(letter, "")
        wa = _with(name) if name else ""
        steps = event.content.steps
        summary = GAP_SUMMARIES.get(route)
        if summary:
            steps.insert(0, Narration(type="narration", text=summary))
        message = EVENING_MESSAGES.get(route, {}).get(letter)
        if message:
            hero = f"heroine_{letter}"
            steps.append(Narration(type="narration", text=MESSAGE_ARRIVES.format(nm=name)))
            steps.append(Dialogue(type="dialogue", speaker_id=hero, text=message))
        teaser = TEASERS.get(route)
        if teaser:
            steps.append(Narration(type="narration", text=teaser.format(nm=name, wa=wa)))
    return draft


# Plausible answers that miss what she wanted. They cost a little, without saying so on screen.
QUIET_MISSES = {
    "track_first_meeting": {"keep_cool"},
    "study_first_lesson": {"deflect"},
    "date": {"joke_bread", "joke_revenge", "joke_dumpling"},
    "action": {"action_help", "action_dodge", "action_later"},
    "reconnect": {"wait"},
    "repair": {"postpone"},
}
QUIET_MISS_HEROINE = {"track_first_meeting": "heroine_c", "study_first_lesson": "heroine_b"}


def prologue_v18() -> ScenarioDraft:
    """티 나지 않게 어긋난 고정 선택지에 호감 -1을 붙이고, '서윤가' 오타를 고친다."""
    draft = prologue_v17()
    draft.version = 18
    dumped = TypeAdapter(list[DraftEvent]).dump_json(draft.events).decode()
    dumped = dumped.replace(_json_text("서윤가 "), _json_text("서윤이 "))
    draft.events = TypeAdapter(list[DraftEvent]).validate_json(dumped)
    for event in draft.events:
        prefix, _, letter = event.name.rpartition("_")
        route = prefix if letter in NAMES else event.name
        misses = QUIET_MISSES.get(route)
        if not misses:
            continue
        heroine = QUIET_MISS_HEROINE.get(route, f"heroine_{letter}")
        for step in event.content.steps:
            if step.type != "generate_dialogue" or step.decision is None:
                continue
            for option in step.decision.choices:
                if option.name in misses:
                    option.affection_delta = {heroine: -SMALL_CHANGE}
    return draft


# One event per beat, enough turns for it, and quotes as intent rather than lines to paste.
# Each entry replaces the generated beat at that step with one or more beats (changed fields).
REBEATS: dict[str, dict[int, list[dict[str, object]]]] = {
    "track_first_meeting": {
        2: [
            {
                "objective": (
                    "율은 궁 일정 틈에 체력 관리를 하러 동네 체육관에 처음 왔다. 달리와는 처음 "
                    "보는 사이라 서로 존댓말을 쓴다. 달리가 율을 두 번째로 따라잡으며 그렇게 "
                    "뛰면 오래 못 간다고 페이스를 지적한다. 율의 대답은 플레이어가 고른다."
                ),
            }
        ],
        3: [
            {
                "objective": (
                    "율이 고른 대답(내기, 요령 묻기, 여유)에 달리가 한 번 더 반응하며 나란히 몇 "
                    "걸음 뛴다. 그때 율의 손목시계에 일정 알림이 울리고, 율이 자꾸 시계를 본다. "
                    "달리가 그걸 눈치채고 급한 일이 있냐고 묻는다."
                ),
                "turn_limit": 3,
                "opening_turns": 1,
                "reaction_turns": 2,
            },
            {
                "objective": (
                    "율이 시간이 얼마 없다고 하자, 달리가 그럼 뛰지 말고 걷자며 트랙 바깥쪽에서 "
                    "걸음을 맞춘다. 걸으면서 달리가 자기가 운영진인 동네 러닝 모임 '한 바퀴'의 "
                    "걷기 초보반 전단을 율에게 건넨다. 신청은 체육관 앞 종이 명단에 이름을 적는 "
                    "방식이라 매번 꼬인다고 투덜댄다."
                ),
                "turn_limit": 3,
                "opening_turns": 3,
                "reaction_turns": None,
                "player_input": None,
                "decision": None,
                "fallback_narration": "달리가 트랙 바깥쪽으로 비켜서며 걸음을 늦춘다.",
            },
        ],
    },
    "study_first_lesson": {
        2: [
            {
                "objective": (
                    "율이 따로 구한 개인 과외 첫 시간이다. 도희가 자기를 현업 개발자 석도희라고 "
                    "짧게 소개한다. 도희가 율의 중복 신청 화면을 보고, 두 번째로 누르기 전에 첫 "
                    "신청이 실패했는지 확인했냐고 묻는다. 율의 대답은 플레이어가 고른다."
                ),
            }
        ],
        3: [
            {
                "objective": (
                    "도희가 율의 대답을 받아 카페 진동벨에 빗대어 설명한다. 진동벨이 안 울려도 "
                    "커피를 또 주문하지 않고 주문이 들어갔는지부터 확인하듯, 응답이 없으면 먼저 "
                    "실패했는지 확인해야 한다는 것. 율은 듣고 고개를 끄덕인다."
                ),
                "turn_limit": 2,
                "opening_turns": 2,
                "reaction_turns": None,
                "player_input": None,
                "decision": None,
            },
            {
                "objective": (
                    "도희가 오늘 배운 것을 율에게 직접 설명해 보라고 한다. 묻는 사람은 도희이고 "
                    "율의 설명은 플레이어가 직접 입력한다. 율이 성실하게 설명하면 도희는 율을 "
                    "질문이 많은 수강생으로 기억한다. 율의 말이 무례하면 도희는 선을 긋고 수업을 "
                    "짧게 끝낸다. 수업은 스터디룸에서 끝나고 장소는 바뀌지 않는다."
                ),
                "turn_limit": 3,
                "opening_turns": 1,
                "reaction_turns": 2,
            },
        ],
    },
    "hanjari_pitch": {
        1: [{"turn_limit": 4, "opening_turns": 4}],
        4: [{"turn_limit": 3, "opening_turns": 3}],
    },
    "last_lesson": {2: [{"turn_limit": 3, "opening_turns": 3}]},
    "date_a": {1: [{"turn_limit": 5, "opening_turns": 3}]},
    "date_b": {1: [{"turn_limit": 5, "opening_turns": 3}]},
    "date_c": {1: [{"turn_limit": 5, "opening_turns": 3}]},
    "demo_failure": {8: [{"turn_limit": 5, "opening_turns": 3}]},
    "news_a": {2: [{"turn_limit": 5, "opening_turns": 5}]},
    "news_b": {2: [{"turn_limit": 5, "opening_turns": 5}]},
    "news_c": {2: [{"turn_limit": 5, "opening_turns": 5}]},
    "action_a": {1: [{"turn_limit": 5, "reaction_turns": 3}]},
    "action_b": {1: [{"turn_limit": 5, "reaction_turns": 3}]},
    "action_c": {1: [{"turn_limit": 5, "reaction_turns": 3}]},
    "reconnect_a": {2: [{"turn_limit": 4, "opening_turns": 4}]},
    "reconnect_b": {2: [{"turn_limit": 4, "opening_turns": 4}]},
    "reconnect_c": {2: [{"turn_limit": 4, "opening_turns": 4}]},
}


def prologue_v19() -> ScenarioDraft:
    """한 차례에 일 하나: 넘치는 생성 차례를 나누거나 턴을 늘린다."""
    draft = prologue_v18()
    draft.version = 19
    for event in draft.events:
        changes = REBEATS.get(event.name, {})
        steps = event.content.steps
        for index in sorted(changes, reverse=True):
            beat = steps[index]
            if not isinstance(beat, GenerateDialogue):
                message = f"{event.name} step {index} is not a generated beat"
                raise InvalidScenarioError(message)
            steps[index : index + 1] = [
                GenerateDialogue.model_validate({**beat.model_dump(), **update})
                for update in changes[index]
            ]
    return draft


# Every background and expression the client has images for (frontend catalog.json).
# Staging and the characters may only pick IDs the published version registers.
ALL_BACKGROUNDS = {
    "arcade_evening",
    "arcade_evening_02",
    "bakery_evening_snow",
    "bakery_evening_snow_02",
    "cafe_023",
    "cafe_evening_snow_02",
    "cafe_morning_snow_01",
    "classroom_day",
    "classroom_day_02",
    "fitness_gym_evening",
    "fitness_gym_evening_02",
    "greenhouse_evening_snow",
    "greenhouse_evening_snow_02",
    "gym_track_evening",
    "gym_track_evening_02",
    "market_day_01",
    "market_evening_snow_02",
    "palace_office_morning",
    "palace_office_morning_02",
    "palace_street_evening_snow_01",
    "palace_street_night_snow_02",
    "riverside_park_day_01",
    "riverside_park_evening_snow_02",
    "study_room_evening",
    "study_room_evening_02",
}
ALL_EXPRESSIONS = {
    "heroine_a": {"neutral", "smile", "sad", "surprised", "angry"},
    "heroine_b": {"neutral", "smile", "sad", "surprised", "angry", "flustered"},
    "heroine_c": {"neutral", "smile", "sad", "surprised", "angry", "grin"},
    "player": {"neutral", "smile", "sad", "surprised", "angry", "exhausted", "sweaty"},
}


def prologue_v20() -> ScenarioDraft:
    """새로 넣은 배경(같은 장소의 다른 구도 포함)과 표정을 모두 등록해 고를 수 있게 한다."""
    draft = prologue_v19()
    draft.version = 20
    draft.catalog.backgrounds |= ALL_BACKGROUNDS
    for character, expressions in ALL_EXPRESSIONS.items():
        draft.catalog.characters[character] = (
            draft.catalog.characters.get(character, set()) | expressions
        )
    return draft


GYM_OBJECTIVE = (
    "헬스장 웨이트 구역. 달리는 러닝 모임 '한 바퀴' 초보반에 넣을 근력 운동 순서를 짜는 중이고, "
    "율을 첫 시험 참가자로 삼아 스쿼트와 플랭크를 시킨다. 달리가 휴대폰 타이머로 율이 버틴 "
    "시간을 재고, 생각보다 잘 버틴다며 장난스럽게 놀린다. 다음엔 더 오래 버티기로 내기한다."
)


def prologue_v21() -> ScenarioDraft:
    """달리와 보내는 12일 저녁을 헬스장에서 시작한다(운동복 차림)."""
    draft = prologue_v20()
    draft.version = 21
    evening = next(event for event in draft.events if event.name == "free12_c")
    steps = evening.content.steps
    chosen = steps.pop(1)
    beat = next(step for step in steps if isinstance(step, GenerateDialogue))
    gym = DraftEvent(
        name="gym12_c",
        game_date=evening.game_date,
        event_order=evening.event_order - 10,
        required=evening.required,
        content=EventContent(
            mode="generated",
            title="달리와 보낸 저녁",
            character_ids=evening.content.character_ids,
            background_id="fitness_gym_evening",
            steps=[
                Narration(type="narration", text="12월 12일 19:00, 한결생활체육관 헬스장."),
                chosen,
                GenerateDialogue(
                    type="generate_dialogue",
                    objective=GYM_OBJECTIVE,
                    turn_limit=4,
                    personas=beat.personas,
                    fallback_narration="달리가 휴대폰 타이머를 켜고 매트를 깐다.",
                    player_input="director",
                    opening_turns=3,
                    reaction_turns=1,
                ),
                Narration(type="narration", text="운동을 마치고, 둘은 강변 정류장까지 걸었다."),
            ],
        ),
    )
    draft.events.insert(draft.events.index(evening), gym)
    return draft


FINALE_BACKGROUNDS = {
    "a": "myeongdong_night_snow",
    "b": "jamsil_christmas_market_night_snow",
    "c": "namsan_tower_night_snow",
}


def _line(speaker: str, text: str, expression: str | None = None) -> Dialogue:
    return Dialogue(type="dialogue", speaker_id=speaker, text=text, expression=expression)


def _say(text: str) -> Narration:
    return Narration(type="narration", text=text)


# Per heroine: the walk from the card's place, the last date, and the two ending scenes.
FINALES = {
    "a": {
        "heroine": "heroine_a",
        "name": "서윤",
        "topic": "은",
        "meet": (
            "빵집 셔터가 내려간다. 서윤이 앞치마를 벗고 나와 '오늘은 가게 말고 명동 불빛 보러 "
            "가자'고 말한다. 둘은 명동으로 가기로 한다. 고백이나 대답 이야기는 아직 꺼내지 않는다."
        ),
        "place": "12월 25일 21:40, 명동.",
        "scene": (
            "백화점 외벽 전체가 눈 내리는 크리스마스 영상으로 반짝였다. 거리는 사람들로 붐볐다."
        ),
        "date": (
            "명동 거리를 함께 걷는 마지막 데이트. 서윤이 빵집 식구들에게 줄 작은 선물을 고르자며 "
            "노점 앞에 멈춘다. 402호에서 처음 짝이 됐던 날 이야기가 자연스럽게 나온다. 율이 선물 "
            "고르는 걸 어떻게 도울지 고른다."
        ),
        "moment": (
            "명동성당 앞 큰 트리 아래에서 서윤이 걸음을 멈추고 '오늘은 데리러 온 거야, 빵 사러 온 "
            "거야?'라고 묻는다. 율이 빈손을 펴 보인다. 대답만 남은 순간에서 멈춘다."
        ),
        "fallback": "서윤이 노점 불빛 아래에서 작은 장식품을 집어 든다.",
        "couple": [
            _line("heroine_a", "……카드 마지막 칸, 그거 내가 채워도 돼?", "smile"),
            _say(
                "서윤이 장갑 낀 손으로 율의 손을 먼저 잡는다. "
                "외벽 화면의 눈송이가 둘 위로 쏟아지듯 흘렀다."
            ),
            _line("heroine_a", "내일은 내가 갈게. 나도 네 여자 친구니까.", "smile"),
            _line("player", "그럼 나는 빵 사러 갈게. 데리러도 가고.", "smile"),
            _say("1월 1일. 빵집 식구들이 텔레비전 앞에 모여 서윤의 발표 영상을 함께 본다."),
        ],
        "couple_end": "서윤 커플 결말 · “봐, 맨 앞줄에 네 자리 비워 뒀어.”",
        "declined": "서윤은 한참 동안 트리 불빛만 올려다본다.",
        "solo": [
            _line(
                "heroine_a", "고마워. 근데 나, 아직은 우리 같이 만든 것부터 자랑하고 싶어.", "sad"
            ),
            _say(
                "서윤이 팀원 두 명의 이름을 쓴 포트폴리오 링크를 보낸다. "
                "빨간 목도리가 명동 인파 속으로 멀어졌다."
            ),
        ],
        "solo_end": "서윤 열린 결말 · “다음 약속은 내가 먼저 하고 싶을 때 할게.”",
    },
    "b": {
        "heroine": "heroine_b",
        "name": "도희",
        "topic": "는",
        "meet": (
            "도희가 게임 타이머를 10분으로 맞춘다. 카드에 적은 장소에서 만난 두 사람. 한 판이 "
            "끝나자 도희가 '여긴 너무 시끄러워요. 잠실 마켓 가요, 걸으면서 생각 정리하게'라고 "
            "말한다. 대답 이야기는 아직 꺼내지 않는다."
        ),
        "place": "12월 25일 21:00, 잠실 크리스마스 마켓.",
        "scene": (
            "호숫가 광장에 커다란 트리와 회전목마가 불을 밝혔다. "
            "오두막 모양 가게마다 따뜻한 음료 김이 피어올랐다."
        ),
        "date": (
            "크리스마스 마켓을 함께 걷는 마지막 데이트. 도희가 핫초코 두 잔을 사며 '오늘은 수업 "
            "아니에요'라고 선을 긋는다. 과외 첫날 진동벨 설명 이야기가 나온다. 율이 도희에게 어떤 "
            "이야기를 꺼낼지 고른다."
        ),
        "moment": (
            "회전목마 앞에서 도희가 손목시계 타이머를 다시 10분으로 맞추고 '남은 시간 동안 하고 "
            "싶은 말 하세요'라고 한다. 대답만 남은 순간에서 멈춘다."
        ),
        "fallback": "도희가 핫초코 두 잔을 들고 마켓 입구에서 기다린다.",
        "couple": [
            _say("도희가 바로 타이머를 끈다."),
            _line("heroine_b", "좋아. 오늘부터 우리 사귀자.", "smile"),
            _line("heroine_b", "……왜요. 남은 시간 아까워요?", "flustered"),
            _line("player", "아뇨. 이제 타이머 없이 들어도 되니까요.", "smile"),
            _say("1월 1일. 중계가 끝나자 도희의 문자가 온다."),
        ],
        "couple_end": (
            "도희 커플 결말 · “비유 합격. 끝나면 전화해. 오늘은 내가 발표 연습할 차례야.”"
        ),
        "declined": "도희는 타이머를 끄지 않는다.",
        "solo": [
            _line(
                "heroine_b", "질문은 받습니다. 개인적인 대답은 조금 더 생각해 볼게요.", "neutral"
            ),
            _say(
                "도희가 강연 초대장 링크를 보낸다. 타이머가 울리고, "
                "둘은 회전목마 불빛 아래에서 각자 다른 출구로 걸어갔다."
            ),
        ],
        "solo_end": "도희 열린 결말 · “다음 강연에서 봬요. 질문은 짧게 해 주세요.”",
    },
    "c": {
        "heroine": "heroine_c",
        "name": "달리",
        "topic": "는",
        "meet": (
            "만두 가판대 앞. 달리가 두 번째 버스를 보낸다. 카드에 적은 대로다. 세 번째 버스가 "
            "오자 달리가 '남산 가자. 계단으로, 끝까지 걸어서'라며 율을 태운다. "
            "대답 이야기는 아직 꺼내지 않는다."
        ),
        "place": "12월 25일 20:40, 남산서울타워.",
        "scene": "계단 끝 광장에 트리가 서 있었다. 난간 너머로 서울의 불빛이 끝까지 펼쳐졌다.",
        "date": (
            "남산 계단을 끝까지 함께 걸어 올라온 마지막 데이트. 달리는 숨이 차면서도 오늘은 기록을 "
            "재지 않았다며 웃는다. 12월 2일 트랙에서 처음 만난 날과 12일 헬스장 내기 이야기가 "
            "나온다. 율이 달리에게 무엇을 말할지 고른다."
        ),
        "moment": (
            "자물쇠가 잔뜩 걸린 난간 앞에서 달리가 '나 이번엔 먼저 안 기다릴래. 네가 말해'라고 "
            "한다. 대답만 남은 순간에서 멈춘다."
        ),
        "fallback": "달리가 계단 끝에서 숨을 고르며 서울 불빛을 가리킨다.",
        "couple": [
            _say("달리가 율의 소매를 잡는다."),
            _line("heroine_c", "좋아. 근데 내려갈 때도 걸어가자. 나 너랑 좀 더 걷고 싶어.", "grin"),
            _line("player", "계단 몇 개인지 세면서?", "smile"),
            _line("heroine_c", "아니. 이번엔 아무것도 안 세.", "smile"),
            _say("1월 1일. 율이 남긴 음성 메시지에 달리가 녹음 버튼을 누른다."),
        ],
        "couple_end": "달리 커플 결말 · “나 여기 있어.”",
        "declined": "달리는 난간 너머 불빛을 오래 본다.",
        "solo": [
            _line("heroine_c", "사진 잘 나왔지? 나 그날 진짜 잘 뛰었어.", "smile"),
            _say(
                "달리가 첫 완주 사진을 보여 주고, 계단 갈림길에서 웃으며 손을 흔든다. "
                "다시 보자는 내기는 걸지 않는다."
            ),
        ],
        "solo_end": "달리 열린 결말 · 서울의 불빛 아래, 달리는 혼자 계단을 뛰어 내려갔다.",
    },
}


def _finale(draft: ScenarioDraft, key: str) -> None:
    """Move one heroine's 25th to her date spot: last date, confession and ending scenes."""
    finale = FINALES[key]
    heroine, background = finale["heroine"], FINALE_BACKGROUNDS[key]
    events = {event.name: event for event in draft.events}
    christmas = events[f"christmas_{key}"]
    beat = next(step for step in christmas.content.steps if isinstance(step, GenerateDialogue))
    beat.objective = finale["meet"]
    confession = events[f"confession_{key}"]
    request = next(step for step in confession.content.steps if isinstance(step, ChoiceRequest))
    for option in request.choices:
        if option.name == "ask_out":
            option.verdict = heroine
    date_scene = DraftEvent(
        name=f"finale_{key}",
        game_date=christmas.game_date,
        event_order=christmas.event_order + 1,
        required=christmas.required,
        content=EventContent(
            mode="generated",
            title=f"{finale['name']}와 마지막 데이트",
            character_ids=["player", heroine],
            background_id=background,
            steps=[
                _say(finale["place"]),
                _say(finale["scene"]),
                beat.model_copy(
                    update={
                        "objective": finale["date"],
                        "turn_limit": 3,
                        "player_input": "choice",
                        "opening_turns": 2,
                        "reaction_turns": 1,
                        "fallback_narration": finale["fallback"],
                    }
                ),
                beat.model_copy(update={"objective": finale["moment"], "turn_limit": 2}),
            ],
        ),
    )
    colleague, opened = events[f"ending_colleague_{key}"], events[f"ending_open_{key}"]
    couple = events[f"ending_couple_{key}"]
    base = christmas.event_order
    confession.event_order, colleague.event_order = base + 2, base + 3
    opened.event_order, couple.event_order = base + 4, base + 5
    for event in (confession, colleague, opened, couple):
        event.content.background_id = background
        event.content.character_ids = list(dict.fromkeys(["player", heroine]))
    couple_ending = EndingStep(
        type="ending",
        default=EndingText(
            result=Ending(outcome="couple", target_id=heroine), text=finale["couple_end"]
        ),
    )
    solo_ending = EndingStep(
        type="ending",
        default=EndingText(
            result=Ending(outcome="rejected", target_id=heroine), text=finale["solo_end"]
        ),
    )
    couple.required = Condition(event_name=confession.name, choice_name=ACCEPTED)
    couple.content.steps = [
        _say(
            f"{finale['name']}{'가' if finale['topic'] == '는' else '이'} 율의 말을 끝까지 듣는다."
        ),
        *finale["couple"],
        couple_ending,
    ]
    opened.content.steps = [
        _say(
            f"{finale['name']}{finale['topic']} 바로 대답하지 않는다. "
            "어제 미룬 이야기가 아직 남아 있다."
        ),
        *finale["solo"],
        solo_ending,
    ]
    solo = DraftEvent(
        name=f"ending_solo_{key}",
        game_date=couple.game_date,
        event_order=base + 6,
        required=Condition(event_name=confession.name, choice_name=DECLINED),
        content=couple.content.model_copy(
            update={"steps": [_say(finale["declined"]), *finale["solo"], solo_ending]}
        ),
    )
    draft.events.insert(draft.events.index(christmas) + 1, date_scene)
    draft.events.insert(draft.events.index(couple) + 1, solo)


def prologue_v22() -> ScenarioDraft:
    """히로인마다 25일 마지막 데이트를 서울 크리스마스 명소에서 하고, 그곳에서 결말을 맞는다."""
    draft = prologue_v21()
    draft.version = 22
    draft.catalog.backgrounds |= set(FINALE_BACKGROUNDS.values())
    for key in FINALES:
        _finale(draft, key)
    return draft


CHRISTMAS_EXPRESSIONS = {"neutral", "smile", "confession", "accepted", "rejected"}


def prologue_v23() -> ScenarioDraft:
    """Use the Christmas portraits for confessions and their accepted or rejected endings."""
    draft = prologue_v22().model_copy(deep=True)
    draft.version = 23
    for character in ("player", "heroine_a", "heroine_b", "heroine_c"):
        draft.catalog.characters[character] |= CHRISTMAS_EXPRESSIONS
    events = {event.name: event for event in draft.events}
    for letter in FINALES:
        heroine = f"heroine_{letter}"
        confession = events[f"confession_{letter}"]
        confession.content.steps[:0] = [
            Expression(type="expression", character_id="player", expression="confession"),
            Expression(type="expression", character_id=heroine, expression="confession"),
        ]
        couple = events[f"ending_couple_{letter}"]
        for step in couple.content.steps:
            if isinstance(step, Dialogue):
                step.expression = "accepted"
        first_answer = next(
            index
            for index, step in enumerate(couple.content.steps)
            if isinstance(step, Dialogue) and step.speaker_id == heroine
        )
        couple.content.steps.insert(
            first_answer + 1,
            Expression(type="expression", character_id="player", expression="accepted"),
        )
        for ending_name in (f"ending_open_{letter}", f"ending_solo_{letter}"):
            ending = events[ending_name]
            answer = next(
                index
                for index, step in enumerate(ending.content.steps)
                if isinstance(step, Dialogue) and step.speaker_id == heroine
            )
            ending.content.steps[answer].expression = "rejected"
            ending.content.steps.insert(
                answer + 1,
                Expression(type="expression", character_id="player", expression="rejected"),
            )
    return draft


# v24: the last date's place is open; the screenwriter picks one of the date spots.
OPEN_FINALES = {
    "a": {
        "meet": (
            "빵집 셔터가 내려간다. 서윤이 앞치마를 벗고 나와 '오늘은 가게 말고 크리스마스 불빛 "
            "보러 가자'고 말한다. 둘은 자리를 옮기기로 한다. 고백이나 대답 이야기는 아직 꺼내지 "
            "않는다."
        ),
        "date": (
            "시각은 12월 25일 21:40. 크리스마스 밤의 마지막 데이트. 서윤이 빵집 식구들에게 줄 작은 "
            "선물을 고르자고 한다. 402호에서 처음 짝이 됐던 날 이야기가 자연스럽게 나온다. 율이 "
            "선물 고르는 걸 어떻게 도울지 고른다."
        ),
        "moment": (
            "서윤이 크리스마스 불빛 아래에서 걸음을 멈추고 '오늘은 데리러 온 거야, 빵 사러 온 "
            "거야?'라고 묻는다. 율이 빈손을 펴 보인다. 대답만 남은 순간에서 멈춘다."
        ),
        "fallback": "12월 25일 21:40, 명동 크리스마스 거리. 서윤이 노점 불빛 아래에서 멈춘다.",
        "rewrite": {
            "외벽 화면의 눈송이가 둘 위로 쏟아지듯 흘렀다.": (
                "크리스마스 불빛이 둘 위로 쏟아지듯 반짝였다."
            ),
            "명동 인파 속으로": "크리스마스 인파 속으로",
            "트리 불빛만": "크리스마스 불빛만",
        },
    },
    "b": {
        "meet": (
            "도희가 게임 타이머를 10분으로 맞춘다. 카드에 적은 장소에서 만난 두 사람. 한 판이 "
            "끝나자 도희가 '여긴 너무 시끄러워요. 좀 걸으면서 생각 정리해요'라고 말한다. "
            "대답 이야기는 아직 꺼내지 않는다."
        ),
        "date": (
            "시각은 12월 25일 21:00. 크리스마스 밤의 마지막 데이트. 도희가 따뜻한 음료 두 잔을 "
            "사며 '오늘은 수업 아니에요'라고 선을 긋는다. 과외 첫날 진동벨 설명 이야기가 나온다. "
            "율이 도희에게 어떤 이야기를 꺼낼지 고른다."
        ),
        "moment": (
            "도희가 손목시계 타이머를 다시 10분으로 맞추고 '남은 시간 동안 하고 싶은 말 하세요'"
            "라고 한다. 대답만 남은 순간에서 멈춘다."
        ),
        "fallback": "12월 25일 21:00, 잠실 크리스마스 마켓. 도희가 음료 두 잔을 들고 기다린다.",
        "rewrite": {
            "회전목마 불빛 아래에서 각자 다른 출구로": (
                "크리스마스 불빛 아래에서 각자 다른 방향으로"
            ),
        },
    },
    "c": {
        "meet": (
            "만두 가판대 앞. 달리가 두 번째 버스를 보낸다. 카드에 적은 대로다. 세 번째 버스가 "
            "오자 달리가 '오늘은 좀 멀리 가자. 내려서는 끝까지 걸어서'라며 율을 태운다. "
            "대답 이야기는 아직 꺼내지 않는다."
        ),
        "date": (
            "시각은 12월 25일 20:40. 크리스마스 밤의 마지막 데이트. 버스에서 내려 걸어온 달리는 "
            "숨이 차면서도 오늘은 기록을 재지 않았다며 웃는다. 12월 2일 트랙에서 처음 만난 날과 "
            "12일 헬스장 내기 이야기가 나온다. 율이 달리에게 무엇을 말할지 고른다."
        ),
        "moment": (
            "달리가 걸음을 멈추고 '나 이번엔 먼저 안 기다릴래. 네가 말해'라고 한다. "
            "대답만 남은 순간에서 멈춘다."
        ),
        "fallback": "12월 25일 20:40, 남산서울타워. 달리가 숨을 고르며 서울 불빛을 가리킨다.",
        "rewrite": {
            "내려갈 때도": "돌아갈 때도",
            "계단 몇 개인지 세면서?": "걸음 수 세면서?",
            "계단 갈림길에서": "갈림길에서",
            "난간 너머 불빛을": "크리스마스 불빛을",
            "서울의 불빛 아래, 달리는 혼자 계단을 뛰어 내려갔다.": (
                "크리스마스 불빛 아래, 달리는 혼자 뛰어서 돌아갔다."
            ),
        },
    },
}


def _rewritten(text: str, rewrite: dict[str, str]) -> str:
    for old, new in rewrite.items():
        text = text.replace(old, new)
    return text


def _open_finale(draft: ScenarioDraft, key: str) -> None:
    """Let the screenwriter choose the last date's place; later scenes stay there."""
    opened = OPEN_FINALES[key]
    events = {event.name: event for event in draft.events}
    christmas = events[f"christmas_{key}"]
    meet = next(step for step in christmas.content.steps if isinstance(step, GenerateDialogue))
    meet.objective = opened["meet"]
    date_scene = events[f"finale_{key}"]
    first, second = (
        step for step in date_scene.content.steps if isinstance(step, GenerateDialogue)
    )
    first.objective, first.fallback_narration = opened["date"], opened["fallback"]
    second.objective = opened["moment"]
    date_scene.content.steps = [first, second]
    names = ("finale", "confession", "ending_colleague", "ending_open", "ending_couple")
    for name in (*names, "ending_solo"):
        event = events[f"{name}_{key}"]
        event.content.venue = "date"
        for step in event.content.steps:
            if isinstance(step, (Narration, Dialogue)):
                step.text = _rewritten(step.text, opened["rewrite"])
            elif isinstance(step, EndingStep):
                step.default.text = _rewritten(step.default.text, opened["rewrite"])


def prologue_v24() -> ScenarioDraft:
    """25일 마지막 데이트 장소를 작가 에이전트가 데이트 명소 중에서 고르고, 결말도 그곳에서."""
    draft = prologue_v23().model_copy(deep=True)
    draft.version = 24
    for key in OPEN_FINALES:
        _open_finale(draft, key)
    return draft


# v25: the whole story read once more; unclear links and repeated lines fixed.
SMOOTH_NARRATION = {
    # The 12/1 ending already said the hour was free; the overtaking stays in narration only.
    ("track_first_meeting", 1): (
        "율은 처음 온 체육관 트랙을 뛰고 있다. 옆 레인의 여자가 벌써 두 번째로 율을 앞지른다."
    ),
    ("study_first_lesson", 0): "12월 3일 19:00, 스터디룸.",
    ("study_first_lesson", 1): (
        "402호 진도를 따라가려고 율은 따로 개인 과외를 구했다. 오늘이 첫 시간이다."
    ),
    # The name was already written once; the day closes on what it started.
    ("hanjari_pitch", -2): "그날, 같이 만들 앱 하나와 짝이 생겼다.",
    ("christmas_c", 0): "12월 25일 19:30, 강변 만두 가판대 앞.",
}
SMOOTH_OBJECTIVES = {
    ("track_first_meeting", 0): (
        "율은 궁 일정 틈에 체력 관리를 하러 동네 체육관에 처음 왔다. 달리와는 처음 보는 사이라 "
        "서로 존댓말을 쓴다. 방금 율을 두 번째로 앞지른 달리가 속도를 늦춰 나란히 뛰며, 그렇게 "
        "뛰면 오래 못 간다고 페이스를 지적한다. 앞지른 일은 내레이션에 이미 나왔으니 다시 "
        "서술하거나 말하지 않는다. 율의 대답은 플레이어가 고른다."
    ),
    ("track_first_meeting", 2): (
        "율이 시간이 얼마 없다고 하자, 달리가 그럼 뛰지 말고 걷자며 트랙 바깥쪽에서 걸음을 "
        "맞춘다. 걸으면서 달리가 자기가 운영진인 동네 러닝 모임 '한 바퀴'의 걷기 초보반 전단을 "
        "율에게 건넨다. 신청은 체육관 앞 종이 명단에 이름을 적는 방식이라 매번 꼬인다고 "
        "투덜댄다. 달리가 전단 맨 아래 운영진 칸을 가리키며 자기 이름이 나달리라고 밝힌다."
    ),
    ("study_first_lesson", 0): (
        "도희가 자기를 현업 개발자 석도희라고 짧게 소개한다. 율이 첫날의 중복 신청 화면을 "
        "보여 주자, 도희가 두 번째로 누르기 전에 첫 신청이 실패했는지 확인했냐고 묻는다. "
        "율의 대답은 플레이어가 고른다."
    ),
    ("hanjari_pitch", 1): (
        "율이 지은 앱 이름은 '{앱이름}'이고, 둘은 방금 반말하기로 했다. 서윤이 노트에 적힌 "
        "이름을 한 번 소리 내어 읽고 마음에 들어 한다(이름을 다시 묻지 않는다). 서윤은 신청 "
        "화면을, 율은 신청 처리를 맡기로 한다. 서윤이 첫 시험 사용자로 러닝 모임 운영진이 있으면 "
        "좋겠다고 하자, 율은 트랙에서 전단을 준 달리를 떠올린다. 헤어질 때 서윤이 토요일 저녁엔 "
        "집 빵집인 오후빵집 마감을 돕는다고 지나가듯 말한다."
    ),
    # 12/3 already asked for the same explanation.
    ("last_lesson", 0): (
        "마지막 수업. 도희가 지난 2주 동안 율에게 가장 크게 바뀐 생각 하나를 율 자신의 말로 "
        "말해 보라고 한다. 플레이어가 직접 말한다."
    ),
    # The card holds one day and one place: the 25th, and the place set on the 17th.
    ("card_a", 0): (
        "빵집 마감 뒤 율이 서윤에게 빈칸 카드를 건넨다. 서윤은 날짜 칸에 '25일'을 적고, 장소 "
        "칸은 내일 저녁 만나서 같이 채우자고 한다. 둘의 첫 공식 약속이 내일 저녁으로 잡힌다."
    ),
    ("card_b", 0): (
        "다른 수강생 수업을 마치고 나온 도희에게 율이 빈칸 카드를 건넨다. 15일 농구 게임 "
        "제안에 대한 대답이다. 도희는 날짜 칸에 '25일'을 적고, 시선을 피한 채 '장소는 내일 "
        "농구 게임부터 하고 정해요'라고 한다."
    ),
    ("card_c", 0): (
        "트랙에서 율이 달리에게 빈칸 카드를 건넨다. 달리는 또 내기냐고 웃다가, 내기가 아니라는 "
        "말에 잠깐 조용해진다. 날짜 칸에 '25일'을 적고, 장소는 내일 같이 걸으면서 정하자고 한다."
    ),
    ("news_b", 0): (
        "도희와 통화. 도희가 협력 뉴스를 봤냐며 전부터 알았냐고 묻는다. 율은 '저도 오늘 뉴스로 "
        "처음 봤어요'라고 거짓말한다. 낮에 율이 질문하려고 보낸 사진 한 장에 율의 연습 문단이 "
        "함께 찍혀 있었고, 그 문단에 도희의 진동벨 비유가 들어 있다. 도희가 '그 사진 속 문단, "
        "맨 위에 신년……'이라고 말하는 순간 궁에서 전화가 오고 통화가 끊긴다. 통화는 전화 너머 "
        "목소리로만 진행된다."
    ),
    ("christmas_c", 0): (
        "달리가 두 번째 버스를 보낸다. 카드에 적은 대로다. 세 번째 버스가 오자 달리가 '오늘은 "
        "좀 멀리 가자. 내려서는 끝까지 걸어서'라며 율을 태운다. 대답 이야기는 아직 꺼내지 않는다."
    ),
}
SMOOTH_LABELS = {
    ("action_a", "action_second"): "영상 첫 줄에 서윤의 이름을 넣었다고 말한다.",
    ("repair_a", "repair_record"): (
        "궁의 촬영 지원을 거두고, 둘이 각자 맡은 일을 적은 작업 기록을 건넨다."
    ),
    ("repair_c", "repair_record"): "25일에 비는 시간과, 일정이 바뀌면 연락할 시각을 먼저 말한다.",
    ("repair_c", "repair_ask"): "달리가 원하는 날과 방식에 맞추겠다고 한다.",
}
SMOOTH_LINES = {
    "열일곱 날, 오락실에서도": "17일에, 오락실에서도",
    "……카드 마지막 칸, 그거 내가 채워도 돼?": "……카드 마지막 줄, 나 괜찮아.",
}
CONFESSION_NOTE = "카드 마지막 줄, ‘네가 괜찮다면.’에 대한 대답만 남았다."  # noqa: RUF001
REVEAL_PLACE = "궁 담과 붙어 있어 저녁이면 사람이 드문 곳이다."
ENDING_LABEL = re.compile(r"^[^·]*결말 · ")


def _steps_of(event: DraftEvent, kind: type) -> list:
    return [step for step in event.content.steps if isinstance(step, kind)]


def prologue_v25() -> ScenarioDraft:  # noqa: C901, PLR0912
    """전체 흐름을 다시 읽고 이해가 안 되는 연결(카드 날짜, 이름, 반복 서술)을 고친다."""
    draft = prologue_v24().model_copy(deep=True)
    draft.version = 25
    events = {event.name: event for event in draft.events}
    for (name, index), text in SMOOTH_NARRATION.items():
        _steps_of(events[name], Narration)[index].text = text
    for (name, index), text in SMOOTH_OBJECTIVES.items():
        _steps_of(events[name], GenerateDialogue)[index].objective = text
    for (name, option_name), label in SMOOTH_LABELS.items():
        for beat in _steps_of(events[name], GenerateDialogue):
            for option in beat.decision.choices if beat.decision else []:
                if option.name == option_name:
                    option.label = label
    for event in draft.events:
        for step in event.content.steps:
            if isinstance(step, Dialogue):
                for old, new in SMOOTH_LINES.items():
                    step.text = step.text.replace(old, new)
            elif isinstance(step, EndingStep):
                for ending in (step.default, step.matched):
                    if ending is not None:
                        ending.text = ENDING_LABEL.sub("", ending.text)
        if event.name.startswith("confession_"):
            _steps_of(event, Narration)[0].text = CONFESSION_NOTE
        if event.name.startswith("reveal_"):
            narration = event.content.steps
            place = next(
                index
                for index, step in enumerate(narration)
                if isinstance(step, Narration) and step.text.startswith("12월 23일")
            )
            narration.insert(place + 1, _say(REVEAL_PLACE))
    for option in _steps_of(events["confession_c"], ChoiceRequest)[0].choices:
        if option.name == "ask_out":
            option.line = "이번엔 내기 말고 진짜로. 내 여자 친구가 되어 줄래?"
    message = next(
        step for step in _steps_of(events["free12_c"], Dialogue) if "일요일" in step.text
    )
    message.text = "다음 주에도 한 바퀴, 올 거지?"
    return draft


# v26: a scene on the 24th used a premise from the 19th that no agent could still see, and
# asked to "go on from where it broke off" although nothing broke off. Each repair scene now
# restates its background and follows how the 23rd actually ended.
REPAIR_START = "어제 온실에서 하다 만 이야기가 아직 남아 있다."
REPAIR_FOLLOW = (
    "어제 대화가 어떻게 끝났는지(recap)에 맞춰 시작한다. 어제 율이 무례했다면 상대는 "
    "그 일부터 짚는다. 율은 질문만 했고 상대는 아직 허락하지 않았다. 율이 어떻게 수습할지 "
    "고른다. 이미 지나간 날을 봤다고 바꾸는 말은 쓰지 않는다. 미루면 상대는 서운함을 숨기고 "
    "대화를 짧게 끝낸다."
)
REPAIR_OBJECTIVES = {
    "repair_a": (
        "배경: 18일 시연 녹화본엔 서윤의 첫 발표가 빠졌고, 율은 진영에게 다시 찍어 달라고 "
        "부탁해 두었다. 서윤은 그 일을 어제 알았다. 율이 '어제 하다 만 얘기, 마저 해도 될까?'라고 "
        "묻는다. 서윤은 황실이 다시 만들어 주는 영상은 필요 없다고 말한다. "
    )
    + REPAIR_FOLLOW,
    "repair_b": (
        "배경: 19일 통화 때 율이 질문하려고 보낸 사진에 율의 신년사 연습 문단이 찍혀 있었고, "
        "그 문단에 도희가 수업에서 한 진동벨 비유가 들어 있었다. 어제 도희는 그 원고가 "
        "1월 1일 즉위 신년사, 곧 전 국민 앞에서 할 연설이라는 걸 알았다. 율이 '어제 하다 만 "
        "얘기, 마저 해도 될까요?'라고 묻는다. 도희는 '제 진동벨 비유가 신년사에 나가는 건 "
        "원치 않아요'라고 처음으로 분명히 말한다. "
    )
    + REPAIR_FOLLOW,
    "repair_c": (
        "배경: 20일 겨울 5km 때 율은 궁 리허설과 겹친 일정을 어떻게 했는지에 따라 결승선에 "
        "있었거나 없었다(recap). 율이 '어제 하다 만 얘기, 마저 해도 될까?'라고 묻는다. 달리는 "
        "20일을 그대로 다시 뛰자는 건 싫다고 말한다. "
    )
    + REPAIR_FOLLOW,
}
REVEAL_ENDING = (
    " 플레이어 대답이 무례하거나 엉뚱해도 상대는 성격대로 반응한 뒤, 오늘은 여기까지 하고 "
    "내일 다시 이야기하자고 하며 끝낸다. 대답하지 않은 질문을 대답한 것처럼 말하지 않는다."
)


def prologue_v26() -> ScenarioDraft:
    """24일 수습 장면에 배경을 다시 적고, 23일이 실제로 끝난 방식에서 이어 가게 한다."""
    draft = prologue_v25().model_copy(deep=True)
    draft.version = 26
    events = {event.name: event for event in draft.events}
    for name, objective in REPAIR_OBJECTIVES.items():
        steps = events[name].content.steps
        _steps_of(events[name], GenerateDialogue)[0].objective = objective
        steps.insert(1, _say(REPAIR_START))
    for key in "abc":
        reveal = _steps_of(events[f"reveal_{key}"], GenerateDialogue)[-1]
        reveal.objective += REVEAL_ENDING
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

"""Generated-scene planning, interrupts, choice analysis and checkpoint resumption."""

# ruff: noqa: S101

from collections import deque
from collections.abc import Callable, Mapping
from datetime import date
from uuid import uuid4

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import BaseModel, ValidationError

from app.affection import MAJOR_CHANGE, SMALL_CHANGE
from app.agents.dialogue_block import IDENTITY_RULE, DialogueCharacter
from app.agents.scene_graph import (
    CAST_RULE,
    PLACE_RULE,
    PLAN_INSTRUCTIONS,
    SPEECH_RULE,
    GeneratedSceneGraph,
    SceneThreadError,
)
from app.agents.scene_state import GeneratedSceneInput, SceneChoice
from app.agents.schemas import (
    ActorInput,
    ActorProposal,
    AnalysisInput,
    AnalysisProposal,
    DialogueBlockInput,
    DialogueBlockProposal,
    Emotion,
    SceneDraftProposal,
    ScenePlanInput,
    ScenePlanProposal,
    StagingProposal,
)
from app.scenario_content import ORDINARY_CHOICE_COUNT, AssetCatalog, Observation, StoryEvent
from app.story import Ending

THREAD = "test-scene-thread"
A = "heroine_a"
B = "heroine_b"
C = "heroine_c"
THREE_ATTEMPTS = 3
APPROVED_DELTA = 2


class ScriptedSceneModel:
    """Return a scripted reply by schema and record the real input order."""

    def __init__(self, responses: dict[type[BaseModel], list[object]]) -> None:
        """Queue responses, accepting callables for references to generated IDs."""
        self.responses = {schema: deque(replies) for schema, replies in responses.items()}
        self.calls: list[tuple[str, BaseModel]] = []

    def propose(self, instructions: str, context: BaseModel, schema: type[BaseModel]) -> object:
        """Pop the next expected reply for the active node."""
        self.calls.append((instructions, context))
        replies = self.responses.get(schema)
        if not replies:
            return None
        response = replies.popleft()
        return response(context) if callable(response) else response


@pytest.fixture
def scene() -> GeneratedSceneInput:
    """Supply published constraints, a choice point and an authored observation."""
    fallback = SceneDraftProposal.model_validate(
        {
            "narration": "카페에서 기다린다.",
            "background_id": "cafe",
            "decision": {
                "name": "invitation",
                "prompt": "무엇을 할까?",
                "choices": [
                    {"name": "invite", "label": "함께 가자고 말한다.", "tone": "warm"},
                    {"name": "stay", "label": "조금 더 머무른다.", "tone": "neutral"},
                    {"name": "leave", "label": "인사하고 돌아간다.", "tone": "off"},
                ],
            },
        }
    )
    return GeneratedSceneInput(
        authored=ScenePlanInput(
            scene_id="cafe",
            game_date=date(2026, 12, 10),
            objective="다음 만남을 정한다.",
            character_ids=[A, B, C],
            required_events=["snow"],
            turn_limit=6,
        ),
        characters={
            name: DialogueCharacter(
                persona=f"{name}의 성격",
                emotion=Emotion(kind="neutral", intensity=0),
                hidden_affection=0,
                present=name != C,
            )
            for name in (A, B, C)
        },
        catalog=AssetCatalog(
            backgrounds={"cafe", "park"}, music=set(), characters={A: {"smile"}, B: set(), C: set()}
        ),
        fallback=fallback,
        required_facts=[
            StoryEvent(
                type="story_event",
                name="snow",
                observations=[
                    Observation(
                        character_id=A,
                        observation_type="witnessed",
                        known_fact="창밖에서 눈이 내리기 시작했다.",
                    )
                ],
            )
        ],
        background_id="cafe",
    )


@pytest.fixture
def responses(scene: GeneratedSceneInput) -> dict[type[BaseModel], list[object]]:
    """Script one opening line, two reactions and one analysis draft."""
    block = {
        "objective": "만남을 정한다",
        "guidance": "차분하게",
        "participants": [A, B],
        "first_speaker": A,
        "max_turns": 3,
    }
    return {
        ScenePlanProposal: [
            {
                "objective": "약속을 잡는다",
                "guidance": "다음 만남 제안",
                "required_events": ["snow"],
                "turn_limit": 6,
            }
        ],
        SceneDraftProposal: [
            scene.fallback.model_copy(
                update={"narration": "따뜻한 카페다.", "background_id": "park"}
            )
        ],
        DialogueBlockProposal: [block, block],
        ActorProposal: [
            {"dialogue": "눈이 올 것 같아.", "end_block": True},
            {"dialogue": "좋아, 함께 가자.", "next_speaker": B},
            {"dialogue": "나도 같이 갈게.", "end_block": True},
        ],
        AnalysisProposal: [_valid_analysis],
        StagingProposal: [
            {
                "background_id": "park",
                "character_cues": {
                    A: {"expression": "smile", "action": "창밖을 본다"},
                    B: {"expression": "unregistered"},
                    "stranger": {"expression": "smile"},
                },
            }
        ],
    }


def _valid_analysis(context: AnalysisInput) -> dict[str, object]:
    return {
        "choice_id": context.choice_id,
        "event_id": context.reaction_events[-1].event_id
        if context.reaction_events
        else context.choice_event_id,
        "affection_delta_proposal": {A: APPROVED_DELTA},
        "memory_importance": 0.8,
        "reason": "함께 가기로 약속했다.",
    }


def test_scene_resumes_same_thread_and_analyzes_the_whole_reaction_once(  # noqa: PLR0915
    scene: GeneratedSceneInput, responses: dict[type[BaseModel], list[object]]
) -> None:
    """Persist an interrupt, retry invalid input, then confirm both reactions and one analysis."""
    saver = InMemorySaver()
    model = ScriptedSceneModel(responses)
    started = GeneratedSceneGraph(model, checkpointer=saver).start(scene, thread_id=THREAD)
    assert started.pending_choice is not None
    assert sorted(choice.id for choice in started.pending_choice.choices) == [
        "invite",
        "leave",
        "stay",
    ]
    assert started.progress.draft is not None
    assert started.progress.draft.narration == "따뜻한 카페다."
    assert started.progress.draft.background_id == "cafe"
    assert started.progress.facts[0].observer_ids == [A]
    directive = started.progress.directive
    assert directive is not None
    assert directive.request_id == started.progress.run_id
    assert directive.objective == "약속을 잡는다"
    assert directive.stop_point is not None
    assert len(directive.stop_point.choices) == ORDINARY_CHOICE_COUNT
    assert directive.staging.background_id == "cafe"
    staged = directive.staging.character_cues
    assert staged[A].expression == "smile"
    assert staged[A].action == "창밖을 본다"
    assert staged[B].expression is None
    assert "stranger" not in staged
    assert not directive.used_fallback
    blocks = [context for _, context in model.calls if isinstance(context, DialogueBlockInput)]
    assert blocks
    assert {block.request_id for block in blocks} == {directive.request_id}

    endings = []

    def decide_ending(choice: SceneChoice, affection: Mapping[str, float]) -> Ending:
        endings.append((choice.option.name, affection[A]))
        return Ending(outcome="couple", target_id=A)

    resumed = GeneratedSceneGraph(
        model,
        checkpointer=saver,
        relationship_policy=lambda _name, value, delta: value + delta,
        ending_policy=decide_ending,
    )
    with pytest.raises(SceneThreadError, match="not waiting"):
        resumed.submit_choice("invite", thread_id="another-thread")

    before = len(model.calls)
    invalid = resumed.submit_choice("unknown", thread_id=THREAD)
    assert invalid.pending_choice is not None
    assert invalid.pending_choice.error
    assert invalid.pending_choice.choices == started.pending_choice.choices
    assert invalid.progress.choice is None
    assert invalid.progress.facts == started.progress.facts
    assert len(model.calls) == before

    finished = resumed.submit_choice("invite", thread_id=THREAD)
    progress = finished.progress
    assert progress.run_id == started.progress.run_id
    assert finished.pending_choice is None
    assert progress.completed
    assert progress.choice is not None
    assert progress.choice.option.name == "invite"
    assert progress.choice.observer_ids == [A, B]
    assert progress.reaction is not None
    assert [turn.line.speaker_id for turn in progress.reaction.turns] == [A, B]
    assert progress.analysis_status == "accepted"
    assert endings == [("invite", APPROVED_DELTA)]
    actors = [context for _, context in model.calls if isinstance(context, ActorInput)]
    assert [actor.character_id for actor in actors] == [A, A, B]
    fact_id = progress.facts[0].event_id
    assert fact_id in {event.event_id for event in actors[1].recent_events}
    assert fact_id not in {event.event_id for event in actors[2].recent_events}
    assert progress.choice.event_id in {event.event_id for event in actors[2].recent_events}
    analyses = [context for _, context in model.calls if isinstance(context, AnalysisInput)]
    assert len(analyses) == 1
    assert analyses[0].choice_event_id == progress.choice.event_id
    assert analyses[0].request_id == directive.request_id
    assert analyses[0].reaction_events == [turn.known_event() for turn in progress.reaction.turns]
    assert progress.characters[A].hidden_affection == APPROVED_DELTA
    with pytest.raises(SceneThreadError, match="not waiting"):
        resumed.submit_choice("invite", thread_id=THREAD)
    assert model.calls[-1][1] == analyses[0]


def test_ordinary_dialogue_does_not_call_analysis(
    scene: GeneratedSceneInput, responses: dict[type[BaseModel], list[object]]
) -> None:
    """Finish directly after ordinary dialogue with the authored facts confirmed."""
    scene.fallback.decision = None
    responses[SceneDraftProposal] = [scene.fallback]
    del responses[AnalysisProposal]
    model = ScriptedSceneModel(responses)
    result = GeneratedSceneGraph(model, checkpointer=InMemorySaver()).start(scene, thread_id=THREAD)
    assert result.progress.completed
    assert len(result.progress.facts) == 1
    assert result.pending_choice is None
    assert result.progress.choice is None
    assert result.progress.analysis_status == "not_requested"


def test_r1_uses_the_validated_fallback_after_two_corrections(
    scene: GeneratedSceneInput, responses: dict[type[BaseModel], list[object]]
) -> None:
    """Check required events, asset IDs and the authored decision point on generated drafts."""
    plan = ScenePlanProposal.model_validate(responses[ScenePlanProposal][0])
    responses[ScenePlanProposal] = [plan.model_copy(update={"required_events": []}), plan, plan]
    responses[SceneDraftProposal] = [
        scene.fallback.model_copy(update={"background_id": "unknown_asset"}),
        scene.fallback.model_copy(update={"decision": None}),
    ]
    model = ScriptedSceneModel(responses)
    result = GeneratedSceneGraph(model, checkpointer=InMemorySaver()).start(scene, thread_id=THREAD)
    attempts = [
        instructions for instructions, context in model.calls if isinstance(context, ScenePlanInput)
    ]
    assert len(attempts) == THREE_ATTEMPTS
    assert "필수 사건" in attempts[1]
    assert "등록된 배경" in attempts[2]
    assert result.progress.used_fallback
    assert result.progress.draft == scene.fallback
    assert result.progress.directive is not None
    assert result.progress.directive.used_fallback
    assert result.progress.directive.narration == scene.fallback.narration
    assert result.pending_choice is not None


def test_r1_accepts_a_corrected_draft_and_rejects_unpublished_jumps(
    scene: GeneratedSceneInput, responses: dict[type[BaseModel], list[object]]
) -> None:
    """Regenerate a draft that tries to set an unapproved story destination."""
    plan = responses[ScenePlanProposal][0]
    responses[ScenePlanProposal] = [plan, plan]
    proposed = scene.fallback.model_copy(deep=True)
    assert proposed.decision is not None
    proposed.decision.choices[0].jump_to = "unknown_scene"
    responses[SceneDraftProposal] = [proposed, scene.fallback]
    model = ScriptedSceneModel(responses)
    result = GeneratedSceneGraph(model, checkpointer=InMemorySaver()).start(scene, thread_id=THREAD)
    assert not result.progress.used_fallback
    assert _unordered(result.progress.draft) == _unordered(scene.fallback)


def _unordered(draft: SceneDraftProposal | None) -> object:
    assert draft is not None
    assert draft.decision is not None
    choices = sorted(draft.decision.choices, key=lambda choice: choice.name)
    return draft.model_copy(
        update={"decision": draft.decision.model_copy(update={"choices": choices})}
    )


@pytest.mark.parametrize(("policy_rejects", "authored_delta"), [(True, None), (True, MAJOR_CHANGE)])
def test_r2_defers_an_invalid_analysis_without_any_partial_relationship_change(
    scene: GeneratedSceneInput,
    responses: dict[type[BaseModel], list[object]],
    *,
    policy_rejects: bool,
    authored_delta: int | None,
) -> None:
    """Defer invalid model analysis while honoring a published choice's score."""

    def invalid(context: AnalysisInput) -> dict[str, object]:
        reply = _valid_analysis(context)
        if policy_rejects:
            return {**reply, "affection_delta_proposal": {A: APPROVED_DELTA, B: 100}}
        return {**reply, "event_id": uuid4(), "affection_delta_proposal": {C: 5}}

    def policy(_name: str, value: float, delta: int) -> float | None:
        return value + delta if delta <= APPROVED_DELTA else None

    responses[AnalysisProposal] = [invalid] * THREE_ATTEMPTS
    if authored_delta is not None:
        decision = scene.fallback.decision.model_copy(deep=True)
        decision.choices[0].affection_delta = {A: authored_delta}
        scene.fallback = scene.fallback.model_copy(update={"decision": decision})
        scene.use_published_choices = True
    model = ScriptedSceneModel(responses)
    graph = GeneratedSceneGraph(model, checkpointer=InMemorySaver(), relationship_policy=policy)
    graph.start(scene, thread_id=THREAD)
    result = graph.submit_choice("invite", thread_id=THREAD)
    attempts = [context for _, context in model.calls if isinstance(context, AnalysisInput)]
    assert len(attempts) == THREE_ATTEMPTS
    assert attempts[0] == attempts[-1]
    assert result.progress.completed
    assert result.progress.analysis is None
    assert result.progress.analysis_status == "deferred"
    assert {
        name: character.hidden_affection for name, character in result.progress.characters.items()
    } == {
        A: authored_delta or 0,
        B: 0,
        C: 0,
    }


def test_analyzes_the_choice_even_when_the_reaction_block_ends_before_a_line(
    scene: GeneratedSceneInput, responses: dict[type[BaseModel], list[object]]
) -> None:
    """When the reaction cannot start, analyze the already confirmed choice as its evidence."""
    alternate = {
        "objective": "반응",
        "guidance": "차분하게",
        "participants": [C],
        "first_speaker": C,
        "max_turns": 3,
    }
    responses[DialogueBlockProposal][-1] = alternate
    model = ScriptedSceneModel(responses)
    graph = GeneratedSceneGraph(model, checkpointer=InMemorySaver())
    graph.start(scene, thread_id=THREAD)
    result = graph.submit_choice("invite", thread_id=THREAD).progress
    assert result.reaction is not None
    assert result.reaction.end_reason == "first_speaker_unavailable"
    assert result.analysis is not None
    assert result.choice is not None
    assert result.analysis.event_id == result.choice.event_id
    assert result.analysis_status == "accepted"
    assert result.characters[A].hidden_affection == 0


def test_reaction_keeps_the_only_available_turn(
    scene: GeneratedSceneInput, responses: dict[type[BaseModel], list[object]]
) -> None:
    """Go straight to the designated choice if the scene can afford only its reaction."""
    scene.authored.turn_limit = 1
    plan = ScenePlanProposal.model_validate(responses[ScenePlanProposal][0])
    responses[ScenePlanProposal] = [plan.model_copy(update={"turn_limit": 1})]
    model = ScriptedSceneModel(responses)
    graph = GeneratedSceneGraph(model, checkpointer=InMemorySaver())
    assert graph.start(scene, thread_id=THREAD).progress.opening is None
    result = graph.submit_choice("invite", thread_id=THREAD)
    assert result.progress.reaction is not None
    assert len(result.progress.reaction.turns) == 1
    assert result.progress.reaction.end_reason == "scene_limit"
    assert result.progress.analysis_status == "accepted"


@pytest.mark.parametrize(
    "break_input",
    [
        lambda data: data["fallback"].update(background_id="unknown_asset"),
        lambda data: data["required_facts"].clear(),
    ],
)
def test_authored_constraints_and_fallback_are_validated_before_start(
    scene: GeneratedSceneInput, break_input: Callable[[dict], None]
) -> None:
    """Reject an invalid fallback and missing authored facts at the input boundary."""
    data = scene.model_dump(mode="json")
    break_input(data)
    with pytest.raises(ValidationError):
        GeneratedSceneInput.model_validate(data)


def test_director_plan_reads_the_story_guide() -> None:
    """Load the bundled director guide ahead of the scene planning request."""
    assert PLAN_INSTRUCTIONS.startswith("# 감독 가이드")
    assert "12/23" in PLAN_INSTRUCTIONS
    assert "필수 사건 ID와 순서를 유지한다." in PLAN_INSTRUCTIONS
    assert PLAN_INSTRUCTIONS.endswith(f"{PLACE_RULE} {SPEECH_RULE} {IDENTITY_RULE}")
    assert CAST_RULE in PLAN_INSTRUCTIONS


def test_writer_must_hide_exactly_one_off_answer_and_the_order_is_mixed(
    scene: GeneratedSceneInput, responses: dict[type[BaseModel], list[object]]
) -> None:
    """Retry a draft without one quietly wrong answer; mix the order of the accepted one."""
    plan = responses[ScenePlanProposal][0]
    responses[ScenePlanProposal] = [plan, plan]
    assert scene.fallback.decision is not None
    all_neutral = scene.fallback.model_copy(deep=True)
    assert all_neutral.decision is not None
    for choice in all_neutral.decision.choices:
        choice.tone = "neutral"
    responses[SceneDraftProposal] = [all_neutral, scene.fallback]
    model = ScriptedSceneModel(responses)
    result = GeneratedSceneGraph(model, checkpointer=InMemorySaver()).start(scene, thread_id=THREAD)
    assert not result.progress.used_fallback
    assert any("정확히 하나의 tone" in instructions for instructions, _ in model.calls)
    draft = result.progress.draft
    assert draft is not None
    assert draft.decision is not None
    assert [choice.tone for choice in draft.decision.choices].count("off") == 1
    assert _unordered(draft) == _unordered(scene.fallback)


def test_analysis_knows_the_tone_and_keeps_a_judgement_with_wrong_ids(
    scene: GeneratedSceneInput, responses: dict[type[BaseModel], list[object]]
) -> None:
    """Score every answer: fix a wrong evidence ID and drop characters who were not there."""

    def sloppy(context: AnalysisInput) -> dict[str, object]:
        return {
            **_valid_analysis(context),
            "event_id": uuid4(),
            "affection_delta_proposal": {A: -SMALL_CHANGE, C: 5},
        }

    responses[AnalysisProposal] = [sloppy]
    model = ScriptedSceneModel(responses)
    graph = GeneratedSceneGraph(model, checkpointer=InMemorySaver())
    graph.start(scene, thread_id=THREAD)
    progress = graph.submit_choice("leave", thread_id=THREAD).progress
    context = next(context for _, context in model.calls if isinstance(context, AnalysisInput))
    assert context.choice_tone == "off"
    assert not context.player_wrote
    assert progress.analysis_status == "accepted"
    assert progress.choice is not None
    assert progress.analysis is not None
    assert progress.analysis.affection_delta_proposal == {A: -SMALL_CHANGE}
    assert progress.analysis.event_id in {progress.choice.event_id} | {
        turn.event_id for turn in (progress.reaction.turns if progress.reaction else [])
    }


def test_an_off_answer_costs_a_little_even_when_the_analysis_fails(
    scene: GeneratedSceneInput, responses: dict[type[BaseModel], list[object]]
) -> None:
    """Without a usable analysis, the quietly wrong answer still lowers affection by one."""
    responses[AnalysisProposal] = [{"choice_id": "broken"}] * THREE_ATTEMPTS
    graph = GeneratedSceneGraph(ScriptedSceneModel(responses), checkpointer=InMemorySaver())
    graph.start(scene, thread_id=THREAD)
    progress = graph.submit_choice("leave", thread_id=THREAD).progress
    assert progress.analysis_status == "deferred"
    assert progress.characters[A].hidden_affection == -SMALL_CHANGE
    assert progress.characters[C].hidden_affection == 0


def test_blocks_carry_on_from_the_beat_before_and_lead_into_the_next_line(
    scene: GeneratedSceneInput, responses: dict[type[BaseModel], list[object]]
) -> None:
    """A later beat starts from the last line; the last block sets up the authored line after it."""
    scene.follows_beat = True
    scene.next_line = "율은 전단을 접어 주머니에 넣었다."
    model = ScriptedSceneModel(responses)
    graph = GeneratedSceneGraph(model, checkpointer=InMemorySaver())
    graph.start(scene, thread_id=THREAD)
    graph.submit_choice("invite", thread_id=THREAD)
    opening, reaction = [
        context.objective for _, context in model.calls if isinstance(context, DialogueBlockInput)
    ][:2]
    assert "recap 마지막 대사에 바로 이어서" in opening
    assert scene.next_line not in opening
    assert scene.next_line in reaction
    assert "recap 마지막 대사에 바로 이어서" not in reaction

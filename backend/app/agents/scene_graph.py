"""Generated-scene graph with checkpointed player choices and bounded retries."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from math import isfinite
from typing import Any, Literal, TypedDict
from uuid import uuid5

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, GraphOutput, interrupt

from app.affection import SMALL_CHANGE, STANDARD_CHANGE, apply_affection
from app.agents.dialogue_block import DialogueBlock, DialogueBlockState, DialogueCharacter
from app.agents.model import InvalidModelResponseError, ProposalModel, request_proposal
from app.agents.runtime import SceneRuntime
from app.agents.scene_state import (
    GeneratedSceneInput,
    GeneratedSceneProgress,
    SceneChoice,
    SceneFact,
    check_draft,
)
from app.agents.schemas import (
    AnalysisInput,
    AnalysisProposal,
    DecisionProposal,
    DialogueBlockInput,
    Emotion,
    KnownEvent,
    SceneDraftInput,
    SceneDraftProposal,
    ScenePlanProposal,
)
from app.scenario_content import ContentModel, Name
from app.story import Choice, Ending

PLAN_ATTEMPTS = 3
ANALYSIS_ATTEMPTS = 3
INVALID_CHOICE = "현재 장면의 선택지에서 다시 골라 주세요."

PLAN_INSTRUCTIONS = (
    "게시된 장면의 목표와 턴 한도 안에서 장면을 계획한다. 필수 사건 ID와 순서를 유지한다."
)
WRITE_INSTRUCTIONS = (
    "장면 도입 내레이션을 한국어로 쓰고, 지정된 경우에만 일반 선택지 3개를 제안한다. "
    "배경과 BGM은 등록된 ID를 고른다. 선택지에는 장면 점프를 지정하지 않는다."
)
ANALYSIS_INSTRUCTIONS = (
    "확정된 플레이어 선택과 반응 블록 전체를 분석한다. 근거 ID는 선택 또는 확정된 반응 사건에서 "
    "고른다. 허용된 캐릭터의 관계 변화와 기억 중요도를 제안한다. "
    f"관계 변화는 정수로 제안한다. 영향 없으면 0, 작은 변화는 ±{SMALL_CHANGE} 전후, "
    f"분명한 영향은 ±{STANDARD_CHANGE} 이내다. 결정적 사건의 점수는 게시된 시나리오가 관리한다."
)

type RelationshipPolicy = Callable[[str, float, int], float | None]
type EndingPolicy = Callable[[SceneChoice, Mapping[str, float]], Ending | None]
type BlockPhase = Literal["opening", "reaction"]


class SceneThreadError(ValueError):
    """A scene start or choice conflicts with the thread's current position."""


class ChoicePrompt(ContentModel):
    """The public payload shown when the scene awaits a player choice."""

    scene_id: Name
    decision_id: Name
    prompt: str
    choices: list[Choice]
    error: str | None = None


@dataclass(frozen=True, slots=True)
class SceneStep:
    """The current internal scene state and any pending public choice prompt."""

    progress: GeneratedSceneProgress
    pending_choice: ChoicePrompt | None


class _State(TypedDict):
    progress: dict[str, Any]


def _patch(progress: GeneratedSceneProgress, **updates: object) -> _State:
    return {"progress": progress.model_copy(update=updates).model_dump(mode="json")}


def _thread_config(thread_id: str) -> RunnableConfig:
    if not thread_id.strip():
        message = "A generated scene requires a thread ID"
        raise SceneThreadError(message)
    return {"configurable": {"thread_id": thread_id}}


class GeneratedSceneGraph:
    """Plan and run one generated scene with a caller-provided checkpointer."""

    def __init__(
        self,
        model: ProposalModel,
        *,
        checkpointer: BaseCheckpointSaver,
        relationship_policy: RelationshipPolicy | None = None,
        ending_policy: EndingPolicy | None = None,
    ) -> None:
        """Compile the scene graph and inject pure engine policies."""
        self._model = model
        self._dialogue = DialogueBlock(model)
        self._relationship_policy = relationship_policy
        self._ending_policy = ending_policy
        graph = StateGraph(_State, context_schema=SceneRuntime)
        graph.add_node("prepare_scene", self._prepare_scene)
        graph.add_node("opening_dialogue", self._opening_dialogue)
        graph.add_node("confirm_facts", self._confirm_facts)
        graph.add_node("wait_for_choice", self._wait_for_choice)
        graph.add_node("reaction_dialogue", self._reaction_dialogue)
        graph.add_node("analyze_choice", self._analyze_choice)
        graph.add_node("finish_scene", self._finish_scene)
        graph.add_conditional_edges(
            START,
            self._entry,
            {
                "new": "prepare_scene",
                "opening": "opening_dialogue",
                "waiting": "wait_for_choice",
                "reaction": "reaction_dialogue",
                "done": END,
            },
        )
        graph.add_edge("prepare_scene", "opening_dialogue")
        graph.add_conditional_edges(
            "opening_dialogue",
            self._after_opening,
            {"continue": "opening_dialogue", "done": "confirm_facts"},
        )
        graph.add_conditional_edges(
            "confirm_facts",
            self._after_facts,
            {"choice": "wait_for_choice", "done": "finish_scene"},
        )
        graph.add_conditional_edges(
            "wait_for_choice",
            self._after_choice,
            {"retry": "wait_for_choice", "chosen": "reaction_dialogue"},
        )
        graph.add_conditional_edges(
            "reaction_dialogue",
            self._after_reaction,
            {"continue": "reaction_dialogue", "done": "analyze_choice"},
        )
        graph.add_edge("analyze_choice", "finish_scene")
        graph.add_edge("finish_scene", END)
        self.graph = graph.compile(name="generated_scene", checkpointer=checkpointer)

    def start(self, scene: GeneratedSceneInput, *, thread_id: str) -> SceneStep:
        """Start a fresh thread and run until a choice or the end of the scene."""
        config = _thread_config(thread_id)
        if self.graph.get_state(config).values:
            message = "This scene thread has already started"
            raise SceneThreadError(message)
        progress = GeneratedSceneProgress(scene=scene, characters=scene.characters)
        return self._step(
            self.graph.invoke(_patch(progress), config, version="v2", durability="sync")
        )

    def submit_choice(self, choice_id: str, *, thread_id: str) -> SceneStep:
        """Resume the current interrupt, or return a fresh prompt after invalid input."""
        config = _thread_config(thread_id)
        if not self.graph.get_state(config).interrupts:
            message = "This scene thread is not waiting for a choice"
            raise SceneThreadError(message)
        result = self.graph.invoke(
            Command(resume=choice_id), config, version="v2", durability="sync"
        )
        return self._step(result)

    def advance_visible(
        self,
        progress: GeneratedSceneProgress,
        *,
        thread_id: str,
        choice: str | None = None,
        services: SceneRuntime | None = None,
    ) -> SceneStep:
        """Rehydrate the committed position and produce at most one public story beat."""
        config = _thread_config(thread_id)
        options = {
            "context": services,
            "version": "v2",
            "durability": "sync",
            "interrupt_after": [
                "prepare_scene",
                "opening_dialogue",
                "reaction_dialogue",
            ],
        }
        result = self.graph.invoke(_patch(progress), config, **options)
        if choice is not None:
            result = self.graph.invoke(Command(resume=choice), config, **options)
        while True:
            step = self._step(result)
            updated = step.progress
            if (
                step.pending_choice is not None
                or updated.completed
                or progress.draft is None
                or _turn_count(updated) > _turn_count(progress)
            ):
                return step
            result = self.graph.invoke(None, config, **options)

    @staticmethod
    def _step(result: GraphOutput[_State]) -> SceneStep:
        prompt = (
            ChoicePrompt.model_validate(result.interrupts[0].value) if result.interrupts else None
        )
        return SceneStep(GeneratedSceneProgress.model_validate(result.value["progress"]), prompt)

    def _prepare_scene(self, state: _State, runtime: Runtime[SceneRuntime | None]) -> _State:
        progress = GeneratedSceneProgress.model_validate(state["progress"])
        scene = progress.scene
        authored = scene.authored
        decision_required = scene.fallback.decision is not None
        feedback = ""
        services = runtime.context
        writer_attempt = 0
        for attempt in range(1, PLAN_ATTEMPTS + 1):
            try:
                plan = request_proposal(
                    self._model,
                    instructions=PLAN_INSTRUCTIONS + feedback,
                    context=authored,
                    schema=ScenePlanProposal,
                    trace=services.track("director", "plan_scene", attempt=attempt)
                    if services
                    else None,
                )
            except InvalidModelResponseError:
                feedback = " 직전 계획이 맞지 않았습니다. 요청한 계획 형식을 따르세요."
                continue
            if (
                plan.turn_limit > authored.turn_limit
                or plan.required_events != authored.required_events
            ):
                feedback = " 게시된 턴 한도와 필수 사건 순서를 지켜야 합니다."
                continue
            try:
                writer_attempt += 1
                draft = request_proposal(
                    self._model,
                    instructions=WRITE_INSTRUCTIONS + feedback,
                    context=SceneDraftInput(
                        scene_id=authored.scene_id,
                        plan=plan,
                        catalog=scene.catalog,
                        character_ids=authored.character_ids,
                        decision_required=decision_required,
                        published_decision=_choice_template(scene),
                    ),
                    schema=SceneDraftProposal,
                    trace=services.track("screenwriter", "draft_scene", attempt=writer_attempt)
                    if services
                    else None,
                )
            except InvalidModelResponseError:
                feedback = " 직전 응답이 맞지 않았습니다. 요청한 응답 형식을 따르세요."
                continue
            try:
                check_draft(draft, scene.catalog, decision_required=decision_required)
                draft = self._published_choices(scene, draft)
            except ValueError as error:
                feedback = f" 직전 검증 결과를 반영하세요. {error}"
                continue
            return _patch(
                progress, plan=plan, draft=self._authored_media(scene, draft), phase="opening"
            )

        plan = ScenePlanProposal(
            objective=authored.objective,
            guidance=authored.objective,
            required_events=authored.required_events,
            turn_limit=authored.turn_limit,
        )
        return _patch(
            progress,
            plan=plan,
            draft=self._authored_media(scene, scene.fallback),
            used_fallback=True,
            phase="opening",
        )

    @staticmethod
    def _published_choices(
        scene: GeneratedSceneInput, draft: SceneDraftProposal
    ) -> SceneDraftProposal:
        decision = draft.decision
        published = scene.fallback.decision
        if not scene.use_published_choices or decision is None or published is None:
            return draft
        if decision.name != published.name or [item.name for item in decision.choices] != [
            item.name for item in published.choices
        ]:
            message = "게시된 선택 지점과 선택 ID의 순서를 지켜야 합니다."
            raise ValueError(message)
        return draft.model_copy(
            update={"decision": decision.model_copy(update={"choices": published.choices})}
        )

    @staticmethod
    def _authored_media(
        scene: GeneratedSceneInput, draft: SceneDraftProposal
    ) -> SceneDraftProposal:
        return draft.model_copy(
            update={
                "background_id": scene.background_id or draft.background_id,
                "bgm_id": scene.bgm_id or draft.bgm_id,
            }
        )

    def _opening_dialogue(self, state: _State, runtime: Runtime[SceneRuntime | None]) -> _State:
        return self._advance_dialogue(state, "opening", runtime.context)

    def _reaction_dialogue(self, state: _State, runtime: Runtime[SceneRuntime | None]) -> _State:
        return self._advance_dialogue(state, "reaction", runtime.context)

    def _advance_dialogue(
        self, state: _State, phase: BlockPhase, services: SceneRuntime | None
    ) -> _State:
        progress = GeneratedSceneProgress.model_validate(state["progress"])
        block = progress.opening if phase == "opening" else progress.reaction
        if block is None:
            block = self._new_block(progress, phase)
        if block is None or block.end_reason is not None:
            return state
        advanced = self._dialogue.advance(block, services=services).state
        characters = advanced.characters.copy()
        if advanced.end_reason is not None:
            for turn in advanced.turns:
                for name in turn.observer_ids:
                    characters[name] = _with_observation(characters[name], turn.known_event())
        return _patch(progress, **{phase: advanced}, characters=characters)

    @staticmethod
    def _new_block(
        progress: GeneratedSceneProgress, phase: BlockPhase
    ) -> DialogueBlockState | None:
        authored = progress.scene.authored
        plan = progress.plan
        opening_turns = progress.opening.turns if progress.opening is not None else []
        choice = progress.choice
        remaining = plan.turn_limit - len(opening_turns)
        objective = f"{plan.objective} {plan.guidance}"
        recent_events = [turn.known_event() for turn in opening_turns]
        if phase == "opening":
            reserved = int(progress.draft.decision is not None)
            remaining = min(remaining - reserved, (4 * plan.turn_limit + 4) // 5)
        else:
            objective = f"{objective} 플레이어가 고른 행동에 반응한다. {choice.option.label}"
            recent_events.append(
                KnownEvent(event_id=choice.event_id, known_fact=choice.option.label)
            )
        if remaining <= 0:
            return None
        return DialogueBlockState(
            block_id=uuid5(progress.run_id, phase),
            request=DialogueBlockInput(
                scene_id=authored.scene_id,
                objective=objective,
                character_ids=authored.character_ids,
                remaining_turns=remaining,
                recent_events=recent_events,
                choice_id=choice.option.name if choice is not None else None,
            ),
            characters=progress.characters,
        )

    @staticmethod
    def _confirm_facts(state: _State) -> _State:
        progress = GeneratedSceneProgress.model_validate(state["progress"])
        if progress.facts:
            return state
        facts = []
        characters = progress.characters.copy()
        for fact in progress.scene.required_facts:
            event_id = uuid5(progress.run_id, f"fact:{fact.name}")
            observers = []
            for observation in fact.observations:
                character = characters[observation.character_id]
                if not character.present:
                    continue
                observers.append(observation.character_id)
                event = KnownEvent(event_id=event_id, known_fact=observation.known_fact)
                character = _with_observation(character, event)
                if observation.emotion is not None:
                    emotion = Emotion(kind=observation.emotion, intensity=observation.intensity)
                    character = character.model_copy(update={"emotion": emotion})
                delta = fact.affection_delta.get(observation.character_id)
                if delta is not None:
                    character = _changed_character(character, delta)
                characters[observation.character_id] = character
            facts.append(SceneFact(event_id=event_id, fact=fact, observer_ids=observers))
        return _patch(progress, facts=facts, characters=characters, phase="waiting")

    @staticmethod
    def _wait_for_choice(state: _State) -> _State:
        progress = GeneratedSceneProgress.model_validate(state["progress"])
        decision = progress.draft.decision
        prompt = ChoicePrompt(
            scene_id=progress.scene.authored.scene_id,
            decision_id=decision.name,
            prompt=decision.prompt,
            choices=[Choice(id=option.name, label=option.label) for option in decision.choices],
            error=progress.choice_error,
        )
        picked = interrupt(prompt.model_dump(mode="json"))
        option = next((option for option in decision.choices if option.name == picked), None)
        if option is None:
            return _patch(progress, choice_error=INVALID_CHOICE)

        event_id = uuid5(progress.run_id, f"choice:{decision.name}")
        observed = KnownEvent(event_id=event_id, known_fact=option.label)
        observers = [name for name, character in progress.characters.items() if character.present]
        choice = SceneChoice(
            event_id=event_id, decision_id=decision.name, option=option, observer_ids=observers
        )
        characters = progress.characters.copy()
        for name in observers:
            characters[name] = _with_observation(characters[name], observed)
        return _patch(
            progress,
            choice=choice,
            choice_error=None,
            characters=characters,
            analysis_status="pending",
            phase="reaction",
        )

    def _analyze_choice(self, state: _State, runtime: Runtime[SceneRuntime | None]) -> _State:
        progress = GeneratedSceneProgress.model_validate(state["progress"])
        choice = progress.choice
        if choice is None or progress.analysis_status != "pending":
            return state
        turns = progress.reaction.turns if progress.reaction is not None else []
        eligible = set(choice.observer_ids).union(*(turn.observer_ids for turn in turns))
        context = AnalysisInput(
            choice_id=choice.option.name,
            choice_label=choice.option.label,
            choice_event_id=choice.event_id,
            reaction_events=[turn.known_event() for turn in turns],
            eligible_character_ids=sorted(eligible),
        )
        evidence = {choice.event_id, *(turn.event_id for turn in turns)}
        authored = _authored_relationships(progress.characters, choice, eligible)
        instructions = ANALYSIS_INSTRUCTIONS
        services = runtime.context
        block_id = progress.reaction.block_id if progress.reaction is not None else None
        for attempt in range(1, ANALYSIS_ATTEMPTS + 1):
            try:
                proposal = request_proposal(
                    self._model,
                    instructions=instructions,
                    context=context,
                    schema=AnalysisProposal,
                    trace=services.track(
                        "analysis", "analyze_choice", attempt=attempt, block_id=block_id
                    )
                    if services
                    else None,
                )
            except InvalidModelResponseError:
                proposal = None
            if (
                proposal is not None
                and proposal.choice_id == choice.option.name
                and proposal.event_id in evidence
                and proposal.affection_delta_proposal.keys() <= eligible
            ):
                characters = self._apply_relationship_policy(progress.characters, proposal)
                if characters is not None:
                    return _patch(
                        progress,
                        analysis=proposal,
                        analysis_status="accepted",
                        characters=authored if authored is not None else characters,
                    )
            instructions = ANALYSIS_INSTRUCTIONS + " 근거 ID, 대상, 관계 변화 범위를 확인하세요."
        characters = authored if authored is not None else progress.characters
        return _patch(progress, analysis_status="deferred", characters=characters)

    def _apply_relationship_policy(
        self, current: dict[str, DialogueCharacter], proposal: AnalysisProposal
    ) -> dict[str, DialogueCharacter] | None:
        if self._relationship_policy is None:
            return current
        characters = current.copy()
        for name, delta in proposal.affection_delta_proposal.items():
            character = current[name]
            result = self._relationship_policy(name, character.hidden_affection, delta)
            if result is None or not isfinite(result):
                return None
            characters[name] = character.model_copy(update={"hidden_affection": result})
        return characters

    def _finish_scene(self, state: _State) -> _State:
        progress = GeneratedSceneProgress.model_validate(state["progress"])
        ending = None
        if progress.choice is not None and self._ending_policy is not None:
            affection = {
                name: character.hidden_affection for name, character in progress.characters.items()
            }
            ending = self._ending_policy(progress.choice, affection)
        return _patch(progress, ending=ending, completed=True, phase="done")

    @staticmethod
    def _entry(state: _State) -> str:
        return state["progress"]["phase"]

    @staticmethod
    def _after_opening(state: _State) -> Literal["continue", "done"]:
        return _after_block(state, "opening")

    @staticmethod
    def _after_facts(state: _State) -> Literal["choice", "done"]:
        return "choice" if state["progress"]["draft"]["decision"] is not None else "done"

    @staticmethod
    def _after_choice(state: _State) -> Literal["retry", "chosen"]:
        return "retry" if state["progress"]["choice"] is None else "chosen"

    @staticmethod
    def _after_reaction(state: _State) -> Literal["continue", "done"]:
        return _after_block(state, "reaction")


def _after_block(state: _State, phase: BlockPhase) -> Literal["continue", "done"]:
    block = state["progress"][phase]
    return "continue" if block is not None and block["end_reason"] is None else "done"


def _with_observation(character: DialogueCharacter, event: KnownEvent) -> DialogueCharacter:
    return character.model_copy(update={"recent_events": [*character.recent_events, event]})


def _choice_template(scene: GeneratedSceneInput) -> DecisionProposal | None:
    decision = scene.fallback.decision
    if not scene.use_published_choices or decision is None:
        return None
    return decision.model_copy(
        update={
            "choices": [
                option.model_copy(update={"affection_delta": None}) for option in decision.choices
            ]
        }
    )


def _changed_character(character: DialogueCharacter, delta: int) -> DialogueCharacter:
    return character.model_copy(
        update={"hidden_affection": apply_affection(character.hidden_affection, delta)}
    )


def _authored_relationships(
    current: dict[str, DialogueCharacter], choice: SceneChoice, eligible: set[str]
) -> dict[str, DialogueCharacter] | None:
    deltas = choice.option.affection_delta
    if deltas is None:
        return None
    return {
        **current,
        **{
            name: _changed_character(current[name], delta)
            for name, delta in deltas.items()
            if name in eligible
        },
    }


def _turn_count(progress: GeneratedSceneProgress) -> int:
    return sum(
        len(block.turns) for block in (progress.opening, progress.reaction) if block is not None
    )

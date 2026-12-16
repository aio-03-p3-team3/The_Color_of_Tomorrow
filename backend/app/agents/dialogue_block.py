"""Run one confirmed turn at a time through a resumable LangGraph dialogue block."""

from dataclasses import dataclass
from typing import Annotated, Literal, NotRequired, Self, TypedDict
from uuid import UUID, uuid4, uuid5

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from pydantic import Field, model_validator

from app.agents.line_rules import (
    MAX_SENTENCES,
    first_sentences,
    line_has_other_speaker,
    own_part,
    reveals_identity,
    sentences,
)
from app.agents.model import InvalidModelResponseError, ProposalModel, request_proposal
from app.agents.runtime import SceneRuntime
from app.agents.schemas import (
    ActorInput,
    ActorProposal,
    AgentText,
    DialogueBlockInput,
    DialogueBlockProposal,
    Emotion,
    EmotionProposal,
    KnownEvent,
    PositiveTurns,
)
from app.scenario_content import ContentModel, Dialogue, Name

type ForcedStop = Literal["decision_point", "urgent_event", "scene_limit", "objective_complete"]
type BlockEnd = (
    ForcedStop
    | Literal[
        "invalid_plan",
        "first_speaker_unavailable",
        "no_eligible_speaker",
        "invalid_turn",
        "block_limit",
        "actor_finished",
    ]
)

IDENTITY_RULE = (
    "신분 규칙: 율은 가명으로 지내는 황태자이고, 12월 23일 정체를 밝히기 전에는 궁이 아닌 곳에서 "
    "대사로 궁, 황실, 황태자, 전하, 즉위, 의전 같은 신분이 드러나는 말을 하지 않는다. "
    "궁 일정은 '집안일', '가족 일', '집 일정'처럼 돌려 말한다. 내레이션은 예외다."
)
DIRECTOR_INSTRUCTIONS = (
    "장면 목표를 이루는 대화 블록 하나를 계획한다. 주어진 등장인물에서 참여자와 첫 화자를 "
    "고르고, 1~2턴으로 짧게 잡되 장면의 남은 턴을 넘기지 않는다. 실제 대사는 작성하지 않는다. "
    "recap(직전 대화)에서 이어지게 하고, 이미 나온 말과 사건은 되풀이하지 않는다. "
    "지금 배경의 장소를 벗어나는 이동은 계획하지 않는다. 주어진 등장인물 밖의 인물은 "
    "등장시키지 않고, player는 언제나 주인공 율이다. 장면 목표가 이 블록에서 끝나면 "
    "인사, 다음 약속, 자리를 뜨는 말처럼 장면을 마무리하는 말로 끝낸다. "
    f"{IDENTITY_RULE}"
)
ACTOR_INSTRUCTIONS = (
    "선택된 인물의 대사 한 줄을 한국어로 작성한다. 대사는 1~2문장, 40자 안팎으로 짧게 쓰고 "
    "블록 목표를 한 걸음 진전시킨다. 앞에서 한 말을 되풀이하거나 목표와 상관없는 잡담을 하지 "
    "않는다. 이 인물의 말만 쓰고 다른 사람의 대사나 '이름:' 표기는 넣지 않는다. "
    "목표를 이뤘으면 블록 종료를 제안한다. 해당 인물이 아는 확정 사건과 개인 기억을 "
    "바탕으로 행동, 표정, 다음 화자 또는 블록 종료를 제안할 수 있다. 감정 변화는 최근에 관찰한 "
    "사건 ID로 근거를 댄다. 표정은 주어진 등록 ID에서 선택한다. "
    "지금 장소를 벗어나 이동하는 말이나 행동은 쓰지 않는다. 등장인물 밖의 사람을 "
    "불러내지 않는다. player는 주인공 율이며 다른 역할(경호원 등)을 연기하지 않는다. "
    "율(player)은 처음 만난 사람, 학원 동기, 과외 선생님에게 존댓말(해요체)을 쓰고, "
    "반말하기로 한 일이 recap에 나온 뒤에만 반말한다. 같은 상대에게 존댓말과 반말을 섞지 않는다. "
    f"{IDENTITY_RULE} "
    "율의 말이 무례하면 상대는 성격대로 불쾌해하고 칭찬이나 좋은 평가로 받지 않는다. "
    "recent_events와 recap에 이미 나온 제안, 질문, 표현은 다시 말하지 않는다. "
    "앞에 소개되지 않은 물건이나 일을 처음 꺼낼 때는 그게 무엇인지 알 수 있게 말한다. "
    "만남이나 수업을 여기서 끝내거나 자리를 뜨는 말을 했으면 ends_scene을 true로 한다. "
    "마무리 말을 한 뒤에는 대화를 더 잇지 않는다."
)


class DialogueCharacter(ContentModel):
    """Current character state and observations supplied by the game runtime."""

    persona: AgentText
    emotion: Emotion
    hidden_affection: float
    present: bool = True
    can_speak: bool = True
    expressions: set[Name] = Field(default_factory=set)
    recent_events: list[KnownEvent] = Field(default_factory=list)
    memories: list[KnownEvent] = Field(default_factory=list)


class ConfirmedTurn(ContentModel):
    """A validated utterance and the observations it creates in the block."""

    event_id: UUID
    line: Dialogue
    action: AgentText | None = None
    observer_ids: list[Name]
    emotion_change: EmotionProposal | None = None

    def known_event(self) -> KnownEvent:
        """Build the account of this turn for its observers."""
        text = f"{self.line.speaker_id}: {self.line.text}"
        if self.action is not None:
            text = f"{text} {self.action}"
        return KnownEvent(event_id=self.event_id, known_fact=text)


class DialogueBlockState(ContentModel):
    """Serializable state carried from one advance to the next."""

    block_id: UUID = Field(default_factory=uuid4)
    request: DialogueBlockInput
    characters: dict[Name, DialogueCharacter]
    scene_turn_limit: PositiveTurns | None = None
    plan: DialogueBlockProposal | None = None
    turns: list[ConfirmedTurn] = Field(default_factory=list)
    next_speaker: Name | None = None
    end_reason: BlockEnd | None = None
    # Characters who do not speak in this block (율 right after the player spoke for him).
    silent: list[Name] = Field(default_factory=list)
    # A speaker ended the meeting in this block: the scene skips its remaining beats.
    scene_closed: bool = False
    # 율 keeps his identity secret here: his lines must not mention the palace or his title.
    hide_identity: bool = False

    @model_validator(mode="after")
    def check_scene_budget(self) -> Self:
        """Keep the remaining turns within the caller's scene limit."""
        if (
            self.scene_turn_limit is not None
            and self.request.remaining_turns > self.scene_turn_limit
        ):
            message = "Remaining turns cannot exceed the scene turn limit"
            raise ValueError(message)
        return self

    @property
    def available_turns(self) -> int:
        """Calculate the budget at block start, including the scene's closing threshold."""
        remaining = self.request.remaining_turns
        if self.scene_turn_limit is None:
            return remaining
        closing_threshold = (4 * self.scene_turn_limit + 4) // 5
        used_at_start = self.scene_turn_limit - remaining
        return max(0, closing_threshold - used_at_start)


@dataclass(frozen=True, slots=True)
class DialogueAdvance:
    """The caller's next state and the single new turn, if one was confirmed."""

    state: DialogueBlockState
    turn: ConfirmedTurn | None


class DialogueBlockPolicy(ContentModel):
    """Configurable limits for speaker selection, invalid turns and early exits."""

    max_consecutive_turns: PositiveTurns = 1
    invalid_turn_retries: Annotated[int, Field(strict=True, ge=0)] = 1
    allow_actor_end: bool = True


class _GraphState(TypedDict):
    state: DialogueBlockState
    stop: NotRequired[ForcedStop | None]
    speaker: NotRequired[str]
    proposal: NotRequired[ActorProposal]
    emotion_change: NotRequired[EmotionProposal | None]


class DialogueBlock:
    """Compile the dialogue graph and advance caller-owned state one turn at a time."""

    def __init__(self, model: ProposalModel, policy: DialogueBlockPolicy | None = None) -> None:
        """Use one model interface for both the Director and the active Actor."""
        self._model = model
        self._policy = policy if policy is not None else DialogueBlockPolicy()
        graph = StateGraph(_GraphState, context_schema=SceneRuntime)
        graph.add_node("plan_block", self._plan)
        graph.add_node("dialogue_router", self._route)
        graph.add_node("actor", self._actor)
        graph.add_node("commit_turn", self._commit)
        graph.add_edge(START, "plan_block")
        graph.add_edge("plan_block", "dialogue_router")
        graph.add_conditional_edges(
            "dialogue_router", self._route_after_node, {"continue": "actor", "stop": END}
        )
        graph.add_conditional_edges(
            "actor", self._route_after_node, {"continue": "commit_turn", "stop": END}
        )
        graph.add_edge("commit_turn", END)
        self._graph = graph.compile(name="dialogue_block")

    def advance(
        self,
        state: DialogueBlockState,
        *,
        stop: ForcedStop | None = None,
        services: SceneRuntime | None = None,
    ) -> DialogueAdvance:
        """Resume a block, accepting a forced stop from the enclosing scene."""
        updated = self._graph.invoke({"state": state, "stop": stop}, context=services)["state"]
        turn = updated.turns[-1] if len(updated.turns) > len(state.turns) else None
        return DialogueAdvance(state=updated, turn=turn)

    @staticmethod
    def _route_after_node(graph: _GraphState) -> Literal["stop", "continue"]:
        return "stop" if graph["state"].end_reason is not None else "continue"

    def _plan(self, graph: _GraphState, runtime: Runtime[SceneRuntime | None]) -> _GraphState:
        state = graph["state"]
        if state.end_reason is not None:
            return graph
        stop = graph.get("stop")
        remaining = state.available_turns - len(state.turns)
        if remaining <= 0 and stop is None:
            stop = "scene_limit"
        if stop is not None:
            return {"state": state.model_copy(update={"end_reason": stop})}
        if state.plan is not None:
            return graph

        try:
            plan = request_proposal(
                self._model,
                instructions=DIRECTOR_INSTRUCTIONS,
                context=state.request.model_copy(update={"remaining_turns": remaining}),
                schema=DialogueBlockProposal,
                trace=runtime.context.track("director", "plan_block", block_id=state.block_id)
                if runtime.context is not None
                else None,
            )
        except InvalidModelResponseError:
            return {"state": state.model_copy(update={"end_reason": "invalid_plan"})}
        if not set(plan.participants).issubset(state.request.character_ids):
            return {"state": state.model_copy(update={"end_reason": "invalid_plan"})}
        plan = plan.model_copy(update={"max_turns": min(plan.max_turns, remaining)})
        return {"state": state.model_copy(update={"plan": plan})}

    def _route(self, graph: _GraphState) -> _GraphState:
        state = graph["state"]
        plan = state.plan
        if state.end_reason is not None or plan is None:
            return graph
        if len(state.turns) >= plan.max_turns:
            return {"state": state.model_copy(update={"end_reason": "block_limit"})}

        eligible = [
            name
            for name in plan.participants
            if (character := state.characters.get(name)) is not None
            and character.present
            and character.can_speak
            and name not in state.silent
        ]
        if not state.turns:
            first = plan.first_speaker
            if first in state.silent and eligible:
                first = eligible[0]
            if first in eligible:
                return {"state": state, "speaker": first}
            return {"state": state.model_copy(update={"end_reason": "first_speaker_unavailable"})}

        limit = self._policy.max_consecutive_turns
        latest = state.turns[-limit:]
        last_speaker = latest[-1].line.speaker_id
        if (
            last_speaker in eligible
            and len(latest) == limit
            and all(turn.line.speaker_id == last_speaker for turn in latest)
        ):
            eligible.remove(last_speaker)
        if not eligible:
            return {"state": state.model_copy(update={"end_reason": "no_eligible_speaker"})}
        speaker = state.next_speaker if state.next_speaker in eligible else eligible[0]
        return {"state": state, "speaker": speaker}

    def _actor(self, graph: _GraphState, runtime: Runtime[SceneRuntime | None]) -> _GraphState:
        state, speaker = graph["state"], graph["speaker"]
        character = state.characters[speaker]
        observed_turns = [
            turn.known_event() for turn in state.turns if speaker in turn.observer_ids
        ]
        recent = [*character.recent_events, *observed_turns]
        services = runtime.context
        memories = character.memories
        if services is not None and services.recall is not None:
            query = "\n".join(
                [state.request.objective, *(event.known_fact for event in recent[-3:])]
            )
            memories = services.recall(services, speaker, query)
        context = ActorInput(
            character_id=speaker,
            persona=character.persona,
            block=state.plan,
            emotion=character.emotion,
            hidden_affection=character.hidden_affection,
            recent_events=recent,
            memories=memories,
            allowed_expressions=sorted(character.expressions),
        )
        observed_ids = {event.event_id for event in context.recent_events}
        for attempt in range(1, self._policy.invalid_turn_retries + 2):
            try:
                proposal = request_proposal(
                    self._model,
                    instructions=ACTOR_INSTRUCTIONS,
                    context=context,
                    schema=ActorProposal,
                    trace=services.track(
                        "actor",
                        "write_utterance",
                        attempt=attempt,
                        block_id=state.block_id,
                        character_id=speaker,
                    )
                    if services is not None
                    else None,
                )
            except InvalidModelResponseError:
                continue
            if proposal.expression is not None and proposal.expression not in character.expressions:
                continue
            last_try = attempt > self._policy.invalid_turn_retries
            proposal = _checked_line(state, speaker, proposal, last_try=last_try)
            if proposal is None:
                continue
            emotion = proposal.emotion_proposal
            if emotion is not None and emotion.trigger_event_id not in observed_ids:
                emotion = None
            return {"state": state, "proposal": proposal, "emotion_change": emotion}
        return {"state": state.model_copy(update={"end_reason": "invalid_turn"})}

    def _commit(self, graph: _GraphState) -> _GraphState:
        state, speaker, proposal = graph["state"], graph["speaker"], graph["proposal"]
        emotion = graph["emotion_change"]
        turn = ConfirmedTurn(
            event_id=uuid5(state.block_id, str(len(state.turns))),
            line=Dialogue(
                type="dialogue",
                text=proposal.dialogue,
                speaker_id=speaker,
                expression=proposal.expression,
            ),
            action=proposal.action,
            observer_ids=[
                name
                for name in state.request.character_ids
                if name in state.characters and state.characters[name].present
            ],
            emotion_change=emotion,
        )
        turns = [*state.turns, turn]
        characters = state.characters
        if emotion is not None:
            character = characters[speaker].model_copy(
                update={"emotion": Emotion(kind=emotion.kind, intensity=emotion.intensity)}
            )
            characters = {**characters, speaker: character}

        reason = None
        if proposal.ends_scene:
            reason = "actor_finished"
        elif len(turns) >= state.available_turns:
            reason = "scene_limit"
        elif len(turns) >= state.plan.max_turns:
            reason = "block_limit"
        elif self._policy.allow_actor_end and proposal.end_block:
            reason = "actor_finished"
        return {
            "state": state.model_copy(
                update={
                    "turns": turns,
                    "characters": characters,
                    "next_speaker": proposal.next_speaker,
                    "end_reason": reason,
                    "scene_closed": state.scene_closed or proposal.ends_scene,
                }
            )
        }


def _checked_line(
    state: DialogueBlockState, speaker: str, proposal: ActorProposal, *, last_try: bool
) -> ActorProposal | None:
    """Apply the line rules; None asks the Actor again."""
    text = proposal.dialogue
    if speaker == "player" and state.hide_identity and reveals_identity(text):
        return None
    # 1~2 sentences per line: ask again once, then keep the first two sentences.
    if len(sentences(text)) > MAX_SENTENCES:
        if not last_try:
            return None
        text = first_sentences(text)
    # One person's line per box: keep only the speaker's own words.
    if line_has_other_speaker(text):
        text = own_part(text)
        if not text:
            return None
    return proposal if text == proposal.dialogue else proposal.model_copy(update={"dialogue": text})

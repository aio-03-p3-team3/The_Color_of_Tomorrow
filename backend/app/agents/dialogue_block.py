"""Run one confirmed turn at a time through a resumable LangGraph dialogue block."""

import logging
from dataclasses import dataclass
from typing import Annotated, Literal, NotRequired, Self, TypedDict
from uuid import UUID, uuid4, uuid5

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from pydantic import Field, model_validator

from app.agents.line_rules import (
    MAX_SENTENCES,
    addresses_self,
    first_sentences,
    leaks_internal,
    line_has_other_speaker,
    narrates,
    own_part,
    reveals_identity,
    sentences,
    spoken_part,
)
from app.agents.model import InvalidModelResponseError, ProposalModel, request_proposal
from app.agents.moods import upset_expression, upset_note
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
from app.guard import report_output
from app.scenario_content import ContentModel, Dialogue, Name

logger = logging.getLogger(__name__)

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
# Objectives quote lines from the setting book. Pasted as is, they jump past their cause.
QUOTE_RULE = (
    "목표에 따옴표로 적힌 말은 예시다. 그 뜻을 지금 흐름에 맞는 말로 쓰고, 그 말이 나올 "
    "계기(질문, 행동, 제안)가 앞에 없으면 계기부터 만든다. 질문 없이 대답만, 제안 없이 수락만 "
    "하지 않는다."
)
# Objectives often hold more events than the turns allow: the middle used to drop out.
BUDGET_RULE = (
    "목표의 일을 이번 턴 안에 다 담을 수 없으면 앞의 일부터 순서대로 담고, 담지 못한 일의 "
    "결론이나 결과를 미리 말하지 않는다."
)
# Fixed narration, the writer's intro and the lines all told the same moment again.
REPEAT_RULE = (
    "recap의 '내레이션:' 줄은 플레이어가 이미 읽은 서술이다. 내레이션이나 대사로 이미 보여 준 "
    "사건, 행동, 정보는 다시 서술하거나 대사로 되풀이하지 않는다. 목표에 적힌 일이 recap에 이미 "
    "나왔으면 그 다음부터 이어 간다."
)
# A line answered permission nobody gave ("이어가도 된다고 하셨지만") and invented a past
# detail ("공개 연설 비유") no input mentioned.
FACT_RULE = (
    "상대가 하지 않은 말, 허락, 약속을 했다고 전제하지 않는다. 질문을 받았으면 질문에 답한다. "
    "목표, recap, recent_events, memories에 없는 과거 일, 물건, 비유, 약속은 지어내지 않는다. "
    "목표의 '배경:'에 적힌 지난 일을 처음 꺼낼 때는 무슨 일인지 알 수 있게 짧게 짚는다."
)
# The model shortened or "corrected" a name the player typed (오빠달려 -> 달리).
NAME_RULE = (
    "{앱이름}처럼 중괄호로 된 말은 플레이어가 직접 지은 이름의 자리표시다(실제 이름은 "
    "given_names). 그 이름을 말하거나 쓸 때는 자리표시를 중괄호째 그대로 쓰고, 이름을 줄이거나 "
    "고치거나 인물 이름으로 바꾸지 않는다. 이미 정해진 이름이니 인물이 이름을 다시 묻지 않는다."
)
# One author writes the whole exchange: lines written one by one by separate Actors swapped
# speakers (율 introducing 달리), presumed lines nobody said and dropped the middle events.
SCRIPT_RULE = (
    "이번 대화 차례의 대본을 한 번에 쓴다. script에 화자(speaker_id)와 대사(text)를 말하는 "
    "순서대로 쓰고, 줄 수는 remaining_turns를 넘기지 않는다. 대사는 1~2문장, 40자 안팎이다. "
    "목표의 사건과 정보는 그 일을 하는 인물의 대사에 넣는다. 히로인이 물건을 건네거나 자기 "
    "이름을 밝히면 그 히로인의 대사다. 율(player)의 대사에 다른 인물이 할 말, 다른 인물의 "
    "자기소개나 설명을 넣지 않는다. 대답이나 반응 앞에는 그 계기(질문, 행동)가 먼저 나온다. "
    "목표가 전제로 삼는 일이 recap에 없으면 그 일부터 대본에 넣는다. "
    "cast의 말투와 기분을 따른다. checklist에는 목표의 사건과 정보를 하나씩 적고, 그것이 "
    "들어간 줄 번호(0부터)와 그 줄의 화자를 적는다. 줄 수 안에 다 담지 못하면 앞의 사건부터 "
    "담고 담지 못한 사건은 checklist에 넣지 않는다. 목표 뒤에 바로 이어질 고정 문장이 있으면 "
    "그 문장이 사실이 되게 쓴다(건넨 물건은 대사에서 실제로 건넨다). 목표에 율이 방금 한 말이나 "
    "고른 행동이 있으면 첫 줄은 히로인이 바로 그 말·행동에 직접 반응하는 대사이고, 미리 정한 "
    "흐름보다 율의 말에 맞는 반응을 먼저 둔다. participants는 script의 "
    "화자들, first_speaker는 첫 줄 화자, max_turns는 script 줄 수로 맞춘다."
)
DIRECTOR_INSTRUCTIONS = (
    "장면 목표를 이루는 대화 블록 하나를 대본으로 쓴다. 주어진 등장인물에서 참여자를 고르고, "
    "1~2턴으로 짧게 잡되 장면의 남은 턴을 넘기지 않는다. "
    "recap(직전 대화)에서 이어지게 하고, 이미 나온 말과 사건은 되풀이하지 않는다. "
    "지금 배경의 장소를 벗어나는 이동은 계획하지 않는다. 주어진 등장인물 밖의 인물은 "
    "등장시키지 않고, player는 언제나 주인공 율이다. 장면 목표가 이 블록에서 끝나면 "
    "인사, 다음 약속, 자리를 뜨는 말처럼 장면을 마무리하는 말로 끝낸다. "
    f"{SCRIPT_RULE} "
    f"{IDENTITY_RULE} {QUOTE_RULE} {BUDGET_RULE} {REPEAT_RULE} {NAME_RULE} {FACT_RULE}"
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
    "마무리 말을 한 뒤에는 대화를 더 잇지 않는다. "
    "율(player)의 대사에서 율 자신을 이름이나 '{가명} 씨'로 부르지 않고, 상대가 할 질문이나 "
    "지시(설명해 보라, 대답해 보라 등)를 율이 대신 하지 않는다. "
    "대사에는 그 인물이 소리 내어 하는 말만 쓴다. '달리가 말한다'처럼 인물을 3인칭으로 "
    "서술하는 문장, 따옴표, 다른 사람의 말은 넣지 않는다. "
    "script_line이 있으면 그것이 이 차례의 대본이다. 대본의 내용, 정보, 물건, 순서를 바꾸거나 "
    "더하지 않고, 이 인물의 말투와 감정에 맞게 표현만 다듬는다. 표정과 감정 변화는 고를 수 "
    "있다. "
    "mood가 있으면 이 인물은 율에게 화가 나 있다. 대사의 말투와 표정에 그 감정이 분명히 "
    "드러나게 쓰고, 웃거나 들뜬 반응을 하지 않는다. 호감도 숫자는 말하지 않는다. "
    f"{QUOTE_RULE} {REPEAT_RULE} {NAME_RULE} {FACT_RULE}"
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

        context = state.request.model_copy(
            update={"remaining_turns": remaining, "cast": _cast(state)}
        )
        feedback = ""
        plan = None
        for attempt in range(1, SCRIPT_ATTEMPTS + 1):
            try:
                proposal = request_proposal(
                    self._model,
                    instructions=DIRECTOR_INSTRUCTIONS + feedback,
                    context=context,
                    schema=DialogueBlockProposal,
                    trace=runtime.context.track(
                        "screenwriter", "write_script", attempt=attempt, block_id=state.block_id
                    )
                    if runtime.context is not None
                    else None,
                )
            except InvalidModelResponseError:
                feedback = " 직전 응답이 형식에 맞지 않았습니다. 요청한 형식을 따르세요."
                continue
            if not set(proposal.participants).issubset(state.request.character_ids):
                feedback = " 주어진 등장인물만 참여자로 쓰세요."
                continue
            problem = _script_problem(state, proposal, remaining)
            if problem is None:
                plan = _scripted(proposal)
                break
            logger.info("script rejected block=%s attempt=%d %s", state.block_id, attempt, problem)
            feedback = f" 직전 대본을 고쳐 다시 쓰세요. {problem}"
            # Still unusable at the end: let each Actor write its line alone, as before.
            plan = proposal.model_copy(update={"script": [], "checklist": []})
        if plan is None:
            return {"state": state.model_copy(update={"end_reason": "invalid_plan"})}
        plan = plan.model_copy(update={"max_turns": min(plan.max_turns, remaining)})
        return {"state": state.model_copy(update={"plan": plan})}

    def _route(self, graph: _GraphState) -> _GraphState:  # noqa: PLR0911 - one exit per route.
        state = graph["state"]
        plan = state.plan
        if state.end_reason is not None or plan is None:
            return graph
        if len(state.turns) >= plan.max_turns:
            return {"state": state.model_copy(update={"end_reason": "block_limit"})}
        if plan.script:
            return _scripted_speaker(state)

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
        script = state.plan.script if state.plan is not None else []
        scripted = script[len(state.turns)] if len(state.turns) < len(script) else None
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
            recap=state.request.recap,
            given_names=state.request.given_names,
            mood=upset_note(speaker, character.hidden_affection),
            script_line=scripted.text if scripted is not None else None,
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
            expression = upset_expression(
                speaker, character.hidden_affection, proposal.expression, character.expressions
            )
            if expression != proposal.expression:
                proposal = proposal.model_copy(update={"expression": expression})
            if scripted is not None and _drifted(scripted.text, proposal.dialogue):
                # The polish rewrote the scene: keep the checked script line.
                proposal = proposal.model_copy(update={"dialogue": scripted.text})
            last_try = attempt > self._policy.invalid_turn_retries
            proposal = _checked_line(state, speaker, proposal, last_try=last_try)
            if proposal is None:
                continue
            emotion = proposal.emotion_proposal
            if emotion is not None and emotion.trigger_event_id not in observed_ids:
                emotion = None
            return {"state": state, "proposal": proposal, "emotion_change": emotion}
        if scripted is not None:
            # The Actor could not polish it: the script line was already checked, so say it.
            expression = upset_expression(
                speaker,
                character.hidden_affection,
                scripted.expression if scripted.expression in character.expressions else None,
                character.expressions,
            )
            proposal = ActorProposal(dialogue=scripted.text, expression=expression)
            return {"state": state, "proposal": proposal, "emotion_change": None}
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
        scripted = bool(state.plan.script)
        last_line = len(turns) >= state.plan.max_turns
        if proposal.ends_scene and (last_line or not scripted):
            reason = "actor_finished"
        elif len(turns) >= state.available_turns:
            reason = "scene_limit"
        elif len(turns) >= state.plan.max_turns:
            reason = "block_limit"
        elif self._policy.allow_actor_end and proposal.end_block and not scripted:
            reason = "actor_finished"
        return {
            "state": state.model_copy(
                update={
                    "turns": turns,
                    "characters": characters,
                    "next_speaker": proposal.next_speaker,
                    "end_reason": reason,
                    "scene_closed": state.scene_closed
                    or (proposal.ends_scene and (last_line or not scripted)),
                }
            )
        }


SCRIPT_ATTEMPTS = 2
# A polished line this much longer than its script line has added something of its own.
DRIFT_RATIO = 1.8


def _cast(state: DialogueBlockState) -> dict[str, str]:
    """Who may speak in this block and how they sound, for the script writer."""
    cast = {}
    for name in state.request.character_ids:
        character = state.characters.get(name)
        if character is None or not character.present or not character.can_speak:
            continue
        if name in state.silent:
            cast[name] = "이번 차례에는 말하지 않는다."
            continue
        mood = upset_note(name, character.hidden_affection)
        cast[name] = f"{character.persona} {mood}" if mood else character.persona
    return cast


def _script_problem(  # noqa: C901, PLR0911 - one reason per broken rule, for the rewrite.
    state: DialogueBlockState, proposal: DialogueBlockProposal, remaining: int
) -> str | None:
    """Check the block's script before any line is shown; a reason asks for a rewrite."""
    script = proposal.script
    if not script:
        return None
    if len(script) > remaining:
        return f"대본은 {remaining}줄 이하로 쓰세요."
    speakers = {
        name
        for name, character in state.characters.items()
        if name in state.request.character_ids
        and character.present
        and character.can_speak
        and name not in state.silent
    }
    for index, line in enumerate(script):
        if line.speaker_id not in speakers:
            return f"{index}번 줄의 화자 {line.speaker_id}는 이번 차례에 말할 수 없습니다."
        text = line.text
        if len(sentences(text)) > MAX_SENTENCES:
            return f"{index}번 줄은 1~2문장으로 줄이세요."
        if leaks_internal(text) or narrates(text) or line_has_other_speaker(text):
            return f"{index}번 줄에는 그 인물이 소리 내어 하는 말만 쓰세요."
        if line.speaker_id == "player" and (
            addresses_self(text) or (state.hide_identity and reveals_identity(text))
        ):
            return f"{index}번 율의 대사가 규칙(자기 호칭, 신분)을 어겼습니다."
    if not proposal.checklist:
        return "checklist에 목표의 사건마다 그 사건이 들어간 줄과 화자를 적으세요."
    for check in proposal.checklist:
        if check.line >= len(script):
            return f"checklist '{check.event}'의 줄 번호 {check.line}이 대본에 없습니다."
        actual = script[check.line].speaker_id
        if actual != check.speaker_id:
            return (
                f"'{check.event}'는 {check.speaker_id}의 일인데 {check.line}번 줄은 "
                f"{actual}의 대사입니다. 그 일을 하는 인물의 대사로 옮기세요."
            )
    return None


def _scripted(proposal: DialogueBlockProposal) -> DialogueBlockProposal:
    """Make the cast, first speaker and length agree with the checked script."""
    speakers = list(dict.fromkeys(line.speaker_id for line in proposal.script))
    if not speakers:
        return proposal
    return proposal.model_copy(
        update={
            "participants": speakers,
            "first_speaker": proposal.script[0].speaker_id,
            "max_turns": len(proposal.script),
        }
    )


def _scripted_speaker(state: DialogueBlockState) -> _GraphState:
    """Give the turn to whoever the checked script gives the next line to."""
    speaker = state.plan.script[len(state.turns)].speaker_id
    character = state.characters.get(speaker)
    if character is None or not character.present or speaker in state.silent:
        return {"state": state.model_copy(update={"end_reason": "no_eligible_speaker"})}
    return {"state": state, "speaker": speaker}


def _drifted(script: str, polished: str) -> bool:
    return len(polished) > DRIFT_RATIO * len(script) + 10


def _checked_line(
    state: DialogueBlockState, speaker: str, proposal: ActorProposal, *, last_try: bool
) -> ActorProposal | None:
    """Apply the line rules; None asks the Actor again."""
    text = proposal.dialogue
    # Output guardrail: never let a character talk about the score, prompt or AI.
    if leaks_internal(text):
        report_output("leak", text)
        return None
    if speaker == "player" and state.hide_identity and reveals_identity(text):
        return None
    # 율 speaking someone else's line ("…{가명} 씨 말로 설명해 보시겠어요?"): ask again.
    if speaker == "player" and addresses_self(text):
        return None
    # 1~2 sentences per line: ask again once, then keep the first two sentences.
    if len(sentences(text)) > MAX_SENTENCES:
        if not last_try:
            return None
        text = first_sentences(text)
    text = _own_words(text, last_try=last_try)
    if not text:
        return None
    return proposal if text == proposal.dialogue else proposal.model_copy(update={"dialogue": text})


def _own_words(text: str, *, last_try: bool) -> str | None:
    """Keep only what the speaker says aloud; None asks the Actor again."""
    # A line that narrates or quotes someone: ask again, then keep only the spoken part.
    if narrates(text):
        if not last_try:
            return None
        text = spoken_part(text)
    # One person's line per box: keep only the speaker's own words.
    if line_has_other_speaker(text):
        text = own_part(text)
    return text or None

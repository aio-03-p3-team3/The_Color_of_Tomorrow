"""Drive the dialogue StateGraph with a scripted Director and Actors."""

# ruff: noqa: S101

from collections import deque
from uuid import uuid4

import pytest
from pydantic import BaseModel

from app.agents.dialogue_block import (
    DialogueBlock,
    DialogueBlockPolicy,
    DialogueBlockState,
    DialogueCharacter,
)
from app.agents.schemas import (
    ActorInput,
    DialogueBlockInput,
    DialogueBlockProposal,
    Emotion,
    KnownEvent,
)


class ScriptedModel:
    """Return a plan or an Actor response and record each input."""

    def __init__(self, plan: dict[str, object], *replies: object) -> None:
        """Make model calls inspectable while keeping the graph behavior real."""
        self.plan = plan
        self.replies = deque(replies)
        self.calls: list[BaseModel] = []

    def propose(self, _instructions: str, context: BaseModel, schema: type[BaseModel]) -> object:
        """Return the next pre-scripted proposal."""
        self.calls.append(context)
        return self.plan if schema is DialogueBlockProposal else self.replies.popleft()

    @property
    def actors(self) -> list[ActorInput]:
        """Expose the inputs actually received by each Actor call."""
        return [call for call in self.calls if isinstance(call, ActorInput)]


@pytest.fixture
def state() -> DialogueBlockState:
    """Create a scene with two active cast members and an absent third character."""
    return DialogueBlockState(
        request=DialogueBlockInput(
            scene_id="cafe",
            objective="다음 만남을 정한다.",
            character_ids=["heroine_a", "heroine_b", "heroine_c"],
            remaining_turns=8,
            recent_events=[],
        ),
        characters={
            character_id: DialogueCharacter(
                persona=f"{character_id}의 페르소나",
                emotion=Emotion(kind="neutral", intensity=0),
                hidden_affection=0,
                present=character_id != "heroine_c",
                expressions={"smile"},
                memories=[KnownEvent(event_id=uuid4(), known_fact=f"{character_id}의 기억")],
            )
            for character_id in ("heroine_a", "heroine_b", "heroine_c")
        },
    )


@pytest.fixture
def plan() -> dict[str, object]:
    """Start with A even though B has first priority as a fallback."""
    return {
        "objective": "약속을 잡는다.",
        "guidance": "최대한 차분하게",
        "participants": ["heroine_b", "heroine_a"],
        "first_speaker": "heroine_a",
        "max_turns": 3,
    }


def test_resume_each_turn_with_one_director_and_scoped_visible_history(
    state: DialogueBlockState, plan: dict[str, object]
) -> None:
    """Resume the same plan across separate graph instances and confirm A, B, then A."""
    model = ScriptedModel(
        plan,
        {"dialogue": "토요일에 만날까?", "next_speaker": "heroine_b", "expression": "smile"},
        {"dialogue": "토요일 좋아.", "next_speaker": "heroine_a"},
        {"dialogue": "그때 보자."},
    )
    first = DialogueBlock(model).advance(state)
    assert first.turn is not None
    assert first.turn.line.speaker_id == "heroine_a"
    assert first.turn.observer_ids == ["heroine_a", "heroine_b"]
    assert first.turn.line.expression == "smile"
    assert [type(call) for call in model.calls] == [DialogueBlockInput, ActorInput]
    assert state.turns == []

    saved = DialogueBlockState.model_validate_json(first.state.model_dump_json())
    runtime = DialogueBlock(model)
    second = runtime.advance(saved)
    third = runtime.advance(second.state)
    finished = runtime.advance(third.state)

    assert second.turn is not None
    assert third.turn is not None
    assert [turn.line.speaker_id for turn in third.state.turns] == [
        "heroine_a",
        "heroine_b",
        "heroine_a",
    ]
    assert sum(isinstance(call, DialogueBlockInput) for call in model.calls) == 1
    assert model.actors[1].persona == state.characters["heroine_b"].persona
    assert model.actors[1].recent_events[-1].event_id == first.turn.event_id
    assert model.actors[1].recent_events[-1].known_fact == "heroine_a: 토요일에 만날까?"
    assert model.actors[1].memories == state.characters["heroine_b"].memories
    assert all(call.character_id != "heroine_c" for call in model.actors)
    assert third.state.end_reason == "block_limit"
    assert finished.turn is None
    assert finished.state == third.state


@pytest.mark.parametrize("bad_speaker", ["heroine_c", "heroine_a", "unknown", "Heroine C", None])
def test_invalid_next_speaker_falls_back_in_participant_order(
    state: DialogueBlockState, plan: dict[str, object], bad_speaker: str | None
) -> None:
    """Wrong or unavailable speakers and immediate repeats use the first eligible participant."""
    plan["participants"] = ["heroine_c", "heroine_b", "heroine_a"]
    model = ScriptedModel(
        plan, {"dialogue": "안녕.", "next_speaker": bad_speaker}, {"dialogue": "어서 와."}
    )
    runtime = DialogueBlock(model)
    first = runtime.advance(state)
    second = runtime.advance(first.state)
    assert second.turn is not None
    assert second.turn.line.speaker_id == "heroine_b"


def test_unavailable_first_speaker_stops_before_actor_call(
    state: DialogueBlockState, plan: dict[str, object]
) -> None:
    """Return control to the enclosing graph when the assigned opener cannot speak."""
    state.characters["heroine_a"].can_speak = False
    model = ScriptedModel(plan)
    result = DialogueBlock(model).advance(state)
    assert result.turn is None
    assert result.state.end_reason == "first_speaker_unavailable"
    assert len(model.calls) == 1


def test_solo_block_stops_when_no_next_speaker_is_eligible(
    state: DialogueBlockState, plan: dict[str, object]
) -> None:
    """The consecutive limit applies even when only one Actor is available."""
    plan["participants"] = ["heroine_a"]
    model = ScriptedModel(plan, {"dialogue": "혼자 기다린다.", "next_speaker": "heroine_a"})
    runtime = DialogueBlock(model)
    first = runtime.advance(state)
    result = runtime.advance(first.state)
    assert result.turn is None
    assert result.state.end_reason == "no_eligible_speaker"
    assert len(model.actors) == 1


def test_director_plan_cannot_add_characters_outside_the_scene(
    state: DialogueBlockState, plan: dict[str, object]
) -> None:
    """Fail the plan before routing a Director-invented cast member."""
    plan["participants"] = ["heroine_a", "unknown"]
    model = ScriptedModel(plan)
    result = DialogueBlock(model).advance(state)
    assert result.state.end_reason == "invalid_plan"
    assert model.actors == []


def test_forced_stop_takes_priority_over_the_next_speaker(
    state: DialogueBlockState, plan: dict[str, object]
) -> None:
    """A scene decision point ends the block before its next Actor call."""
    model = ScriptedModel(plan, {"dialogue": "갈까?", "next_speaker": "heroine_b"})
    runtime = DialogueBlock(model)
    first = runtime.advance(state)
    stopped = runtime.advance(first.state, stop="decision_point")
    assert stopped.state.end_reason == "decision_point"
    assert stopped.turn is None
    assert stopped.state.turns == first.state.turns
    assert len(model.actors) == 1


@pytest.mark.parametrize("scene_limit", [None, 10])
def test_scene_budget_caps_the_block_and_preserves_closing_turns(
    state: DialogueBlockState, plan: dict[str, object], scene_limit: int | None
) -> None:
    """End on the last usable turn, including when the scene reaches its 80% mark."""
    state.scene_turn_limit = scene_limit
    state.request.remaining_turns = 1 if scene_limit is None else 3
    plan["max_turns"] = 6
    model = ScriptedModel(plan, {"dialogue": "끝나기 전에 약속을 잡자.", "end_block": True})
    result = DialogueBlock(model).advance(state)
    assert result.turn is not None
    assert result.state.plan is not None
    assert result.state.plan.max_turns == 1
    assert result.state.end_reason == "scene_limit"
    request = model.calls[0]
    assert isinstance(request, DialogueBlockInput)
    assert request.remaining_turns == 1


def test_actor_can_end_early_after_a_confirmed_line(
    state: DialogueBlockState, plan: dict[str, object]
) -> None:
    """An accepted end proposal includes its final visible line."""
    model = ScriptedModel(plan, {"dialogue": "그럼 토요일에 봐.", "end_block": True})
    result = DialogueBlock(model).advance(state)
    assert result.turn is not None
    assert result.state.end_reason == "actor_finished"


@pytest.mark.parametrize("valid_trigger", [False, True])
def test_emotion_proposal_applies_only_to_the_actor_with_an_observed_trigger(
    state: DialogueBlockState, plan: dict[str, object], *, valid_trigger: bool
) -> None:
    """Reject evidence from another character while keeping the valid spoken line."""
    event = KnownEvent(event_id=uuid4(), known_fact="플레이어가 약속을 제안했다.")
    observer = "heroine_a" if valid_trigger else "heroine_b"
    state.characters[observer].recent_events = [event]
    model = ScriptedModel(
        plan,
        {
            "dialogue": "좋아.",
            "emotion_proposal": {
                "kind": "happy",
                "intensity": 2,
                "trigger_event_id": event.event_id,
            },
        },
    )
    result = DialogueBlock(model).advance(state)
    assert result.turn is not None
    assert (result.turn.emotion_change is not None) is valid_trigger
    assert result.state.characters["heroine_a"].emotion.kind == (
        "happy" if valid_trigger else "neutral"
    )
    assert result.state.characters["heroine_b"].emotion.kind == "neutral"


def test_malformed_optional_emotion_keeps_a_valid_actor_line(
    state: DialogueBlockState, plan: dict[str, object]
) -> None:
    """Drop malformed emotion data without dropping the rest of the turn."""
    model = ScriptedModel(
        plan, {"dialogue": "좋아.", "emotion_proposal": {"kind": "happy", "intensity": 0}}
    )
    result = DialogueBlock(model).advance(state)
    assert result.turn is not None
    assert result.turn.emotion_change is None
    assert result.state.characters["heroine_a"].emotion.kind == "neutral"


def test_invalid_actor_response_retries_without_a_partial_commit(
    state: DialogueBlockState, plan: dict[str, object]
) -> None:
    """Retry once using the same speaker and context, then confirm one valid line."""
    model = ScriptedModel(
        plan, {"dialogue": "버릴 대사", "expression": "unknown"}, {"dialogue": "유효한 대사"}
    )
    result = DialogueBlock(model).advance(state)
    assert result.turn is not None
    assert [turn.line.text for turn in result.state.turns] == ["유효한 대사"]
    assert model.actors[0] == model.actors[1]


def test_invalid_turn_retry_limit_can_end_without_commits(
    state: DialogueBlockState, plan: dict[str, object]
) -> None:
    """Configured retry limits consume neither turns nor emotion changes on failure."""
    model = ScriptedModel(plan, {"next_speaker": "heroine_b"})
    result = DialogueBlock(model, DialogueBlockPolicy(invalid_turn_retries=0)).advance(state)
    assert result.state.end_reason == "invalid_turn"
    assert result.turn is None
    assert result.state.turns == []
    assert len(model.actors) == 1


def test_silent_character_does_not_speak_right_after_the_player(
    state: DialogueBlockState, plan: dict[str, object]
) -> None:
    """율 is silent in the reply to the player's line, even when planned to speak first."""
    state.silent = ["heroine_a"]
    model = ScriptedModel(
        plan, {"dialogue": "그래, 그렇게 하자.", "next_speaker": "heroine_a"}, {"dialogue": "끝"}
    )
    runtime = DialogueBlock(model)
    first = runtime.advance(state)
    assert first.turn is not None
    assert first.turn.line.speaker_id == "heroine_b"
    second = runtime.advance(first.state)
    assert second.turn is None
    assert second.state.end_reason == "no_eligible_speaker"


def test_ending_the_meeting_closes_the_scene(
    state: DialogueBlockState, plan: dict[str, object]
) -> None:
    """A walk-out line ends the block at once and marks the scene closed."""
    model = ScriptedModel(plan, {"dialogue": "오늘 수업은 여기까지입니다.", "ends_scene": True})
    result = DialogueBlock(model).advance(state)
    assert result.turn is not None
    assert result.state.end_reason == "actor_finished"
    assert result.state.scene_closed


def test_player_line_that_gives_away_the_palace_is_rewritten(
    state: DialogueBlockState, plan: dict[str, object]
) -> None:
    """Before the reveal, 율's line mentioning the palace is retried."""
    state.request.character_ids = ["player", "heroine_a"]
    state.characters["player"] = state.characters["heroine_a"].model_copy()
    state.hide_identity = True
    plan["participants"] = ["player", "heroine_a"]
    plan["first_speaker"] = "player"
    model = ScriptedModel(
        plan,
        {"dialogue": "궁 일정 사이에 뛰는 중이에요."},
        {"dialogue": "집안일 사이에 뛰는 중이에요."},
    )
    result = DialogueBlock(model).advance(state)
    assert result.turn is not None
    assert result.turn.line.text == "집안일 사이에 뛰는 중이에요."


def test_a_line_longer_than_two_sentences_is_asked_again_then_trimmed(
    state: DialogueBlockState, plan: dict[str, object]
) -> None:
    """Retry a four-sentence line once; if it is still long, keep its first two sentences."""
    long = "흐름이 좋아. 화면도 선명해졌어. 이름 후보를 적어볼까? 편하게 말하자."
    model = ScriptedModel(plan, {"dialogue": long}, {"dialogue": long})
    result = DialogueBlock(model).advance(state)
    assert result.turn is not None
    assert result.turn.line.text == "흐름이 좋아. 화면도 선명해졌어."
    assert len(model.actors) == 2  # noqa: PLR2004 - one retry.


def test_player_line_asking_himself_a_question_is_rewritten(
    state: DialogueBlockState, plan: dict[str, object]
) -> None:
    """율 does not speak the teacher's line ("…{가명} 씨 말로 설명해 보시겠어요?")."""
    state.request.character_ids = ["player", "heroine_a"]
    state.characters["player"] = state.characters["heroine_a"].model_copy()
    plan["participants"] = ["player", "heroine_a"]
    plan["first_speaker"] = "player"
    model = ScriptedModel(
        plan,
        {"dialogue": "중복될 수 있겠네요. 이 원리를 {가명} 씨 말로 설명해 보시겠어요?"},
        {"dialogue": "다시 누르기 전에 첫 신청이 들어갔는지부터 볼게요."},
    )
    result = DialogueBlock(model).advance(state)
    assert result.turn is not None
    assert result.turn.line.text == "다시 누르기 전에 첫 신청이 들어갔는지부터 볼게요."


class RewritingModel(ScriptedModel):
    """Return one block script per Director call, then the Actor replies."""

    def __init__(self, plans: list[dict[str, object]], *replies: object) -> None:
        """Keep the scripts in call order so a rejected one can be followed by a fix."""
        super().__init__(plans[0], *replies)
        self.plans = deque(plans)
        self.instructions: list[str] = []

    def propose(self, instructions: str, context: BaseModel, schema: type[BaseModel]) -> object:
        """Return the next script for the Director and the next reply for an Actor."""
        self.calls.append(context)
        if schema is DialogueBlockProposal:
            self.instructions.append(instructions)
            return self.plans.popleft()
        return self.replies.popleft()


def _script(lines: list[tuple[str, str]], checks: list[tuple[str, int, str]]) -> dict[str, object]:
    return {
        "objective": "약속을 잡는다.",
        "guidance": "차분하게",
        "participants": ["heroine_a"],
        "first_speaker": "heroine_a",
        "max_turns": 1,
        "script": [{"speaker_id": speaker, "text": text} for speaker, text in lines],
        "checklist": [
            {"event": event, "line": line, "speaker_id": speaker} for event, line, speaker in checks
        ],
    }


def _run(model: ScriptedModel, state: DialogueBlockState) -> DialogueBlockState:
    runtime = DialogueBlock(model)
    current = state
    for _ in range(6):
        step = runtime.advance(current)
        current = step.state
        if step.turn is None:
            break
    return current


def test_a_checked_script_is_spoken_in_order_by_its_own_speakers(
    state: DialogueBlockState,
) -> None:
    """Speakers come from the script, not from each Actor's next_speaker."""
    script = _script(
        [
            ("heroine_b", "토요일에 시간 돼?"),
            ("heroine_a", "응, 오후면 좋아."),
            ("heroine_b", "그럼 두 시."),
        ],
        [("토요일 제안", 0, "heroine_b"), ("시간 확정", 2, "heroine_b")],
    )
    model = RewritingModel(
        [script],
        {"dialogue": "토요일에 시간 돼요?", "next_speaker": "heroine_b"},
        {"dialogue": "응, 오후면 좋아요.", "next_speaker": "heroine_a"},
        {"dialogue": "그럼 두 시에 봬요."},
    )
    finished = _run(model, state)

    assert [turn.line.speaker_id for turn in finished.turns] == [
        "heroine_b",
        "heroine_a",
        "heroine_b",
    ]
    assert [call.script_line for call in model.actors] == [
        "토요일에 시간 돼?",
        "응, 오후면 좋아.",
        "그럼 두 시.",
    ]
    assert finished.end_reason == "block_limit"


def test_an_event_given_to_the_wrong_speaker_is_sent_back_for_a_rewrite(
    state: DialogueBlockState,
) -> None:
    """A heroine's introduction inside someone else's line is caught by the checklist."""
    wrong = _script(
        [("heroine_a", "저는 도희예요. 반가워요."), ("heroine_b", "네.")],
        [("도희 자기소개", 0, "heroine_b")],
    )
    fixed = _script(
        [("heroine_a", "처음 뵙네요."), ("heroine_b", "저는 도희예요.")],
        [("도희 자기소개", 1, "heroine_b")],
    )
    model = RewritingModel(
        [wrong, fixed], {"dialogue": "처음 뵙네요."}, {"dialogue": "저는 도희예요."}
    )
    finished = _run(model, state)

    assert len(model.instructions) == len([wrong, fixed])
    assert "도희 자기소개" in model.instructions[1]
    assert [turn.line.text for turn in finished.turns] == ["처음 뵙네요.", "저는 도희예요."]


def test_a_script_for_an_absent_or_silent_speaker_is_rejected(state: DialogueBlockState) -> None:
    """Absent characters and the silent player never get a scripted line."""
    silent = state.model_copy(update={"silent": ["heroine_b"]})
    bad = _script([("heroine_b", "제가 말할게요.")], [("말하기", 0, "heroine_b")])
    good = _script([("heroine_a", "좋아요.")], [("대답", 0, "heroine_a")])
    model = RewritingModel([bad, good], {"dialogue": "좋아요."})
    finished = _run(model, silent)

    assert "heroine_b" in model.instructions[1]
    assert [turn.line.speaker_id for turn in finished.turns] == ["heroine_a"]


def test_a_polish_that_drifts_keeps_the_scripted_line(state: DialogueBlockState) -> None:
    """The Actor may adjust tone, but a rewrite much longer than the script is ignored."""
    script = _script([("heroine_a", "좋아요.")], [("대답", 0, "heroine_a")])
    model = RewritingModel(
        [script], {"dialogue": "좋아요. 그런데 사실 저는 오래전부터 이 카페를 정말 좋아했어요."}
    )
    finished = _run(model, state)

    assert [turn.line.text for turn in finished.turns] == ["좋아요."]


def test_an_actor_failure_falls_back_to_the_scripted_line(state: DialogueBlockState) -> None:
    """When every polish is unusable the checked script line is still shown."""
    script = _script([("heroine_a", "좋아요.")], [("대답", 0, "heroine_a")])
    leak = {"dialogue": "호감도가 올랐어요."}
    model = RewritingModel([script], leak, leak, leak, leak)
    finished = _run(model, state)

    assert [turn.line.text for turn in finished.turns] == ["좋아요."]


def test_a_script_that_never_passes_falls_back_to_one_actor_per_line(
    state: DialogueBlockState, plan: dict[str, object]
) -> None:
    """Two bad scripts leave the old flow, where each Actor writes its own line."""
    bad = _script([("heroine_c", "안녕.")], [("인사", 0, "heroine_c")])
    model = RewritingModel(
        [{**plan, **{k: bad[k] for k in ("script", "checklist")}}] * 2,
        {"dialogue": "토요일에 만날까?", "next_speaker": "heroine_b"},
        {"dialogue": "토요일 좋아.", "next_speaker": "heroine_a"},
        {"dialogue": "그때 보자."},
    )
    finished = _run(model, state)

    assert all(call.script_line is None for call in model.actors)
    assert [turn.line.speaker_id for turn in finished.turns] == [
        "heroine_a",
        "heroine_b",
        "heroine_a",
    ]

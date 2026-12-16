"""Structured proposals with fake model responses and no network calls."""

# ruff: noqa: S101

import json
from datetime import date
from unittest.mock import Mock, call
from uuid import uuid4

import httpx
import openai
import pytest
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, SecretStr, ValidationError

from app.agents import model
from app.agents.model import (
    InvalidModelResponseError,
    ModelConfigurationError,
    ModelUnavailableError,
    OpenAIProposalModel,
    request_proposal,
)
from app.agents.schemas import (
    AnalysisProposal,
    DialogueBlockProposal,
    EmotionProposal,
    SceneDraftProposal,
    ScenePlanInput,
    ScenePlanProposal,
)
from app.settings import Settings

RETRIED_CALLS = 3


@pytest.fixture
def scene_context() -> ScenePlanInput:
    """Supply the Director with authored stage constraints."""
    return ScenePlanInput(
        scene_id="opening",
        game_date=date(2026, 12, 10),
        objective="다음 약속을 이야기한다.",
        character_ids=["heroine_a"],
        required_events=[],
        turn_limit=5,
    )


def test_model_client_uses_configured_credentials_and_structured_output(
    monkeypatch: pytest.MonkeyPatch, scene_context: ScenePlanInput
) -> None:
    """Pass instructions and scene data as separate messages to ChatOpenAI."""
    settings = Settings(openai_api_key=SecretStr("test-only"), openai_model="test-model")
    expected = ScenePlanProposal(
        objective=scene_context.objective, guidance="차분하게", required_events=[], turn_limit=4
    )
    provider = Mock()
    create = provider.with_raw_response.create
    create.return_value.parse.return_value = {
        "choices": [
            {
                "finish_reason": "tool_calls",
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call_test",
                            "type": "function",
                            "function": {
                                "name": "ScenePlanProposal",
                                "arguments": expected.model_dump_json(),
                            },
                        }
                    ],
                },
            }
        ]
    }
    chat = ChatOpenAI(model="test-model", api_key=settings.openai_api_key, client=provider)
    # The plan must go to the planning client; the everyday client would fail the test.
    chat_class = Mock(side_effect=[Mock(name="everyday"), chat])
    monkeypatch.setattr(model, "ChatOpenAI", chat_class)
    planner = OpenAIProposalModel.from_settings(settings)

    result = request_proposal(
        planner, instructions="장면을 계획한다.", context=scene_context, schema=ScenePlanProposal
    )

    assert result == expected
    # Most calls think briefly; the Director's plan (this call) uses the planning client.
    assert chat_class.call_args_list == [
        call(
            model="test-model",
            api_key=settings.openai_api_key,
            max_retries=0,
            timeout=8,
            reasoning_effort="low",
        ),
        call(
            model="test-model",
            api_key=settings.openai_api_key,
            max_retries=0,
            timeout=30,
            reasoning_effort="medium",
        ),
    ]
    payload = create.call_args.kwargs
    assert payload["tools"][0]["function"]["name"] == "ScenePlanProposal"
    assert payload["messages"][0] == {"role": "system", "content": "장면을 계획한다."}
    assert payload["messages"][1]["role"] == "user"
    assert json.loads(payload["messages"][1]["content"]) == scene_context.model_dump(mode="json")


def test_generation_model_requires_explicit_settings() -> None:
    """Check credentials only when constructing a generation client."""
    with pytest.raises(ModelConfigurationError, match="OPENAI_API_KEY and OPENAI_MODEL"):
        OpenAIProposalModel.from_settings(Settings(openai_api_key=None, openai_model=None))


class FakeProposalModel:
    """Return a controlled reply through the same interface as the production adapter."""

    def __init__(self, reply: object) -> None:
        """Set the reply for the next call."""
        self.reply = reply

    def propose(self, _instructions: str, _context: BaseModel, _schema: type[BaseModel]) -> object:
        """Return the controlled reply without calling a provider."""
        return self.reply


def test_fake_model_uses_the_same_validation(scene_context: ScenePlanInput) -> None:
    """Accept well-formed proposals and discard unparseable or malformed replies."""
    reply = {
        "objective": "약속을 잡는다",
        "guidance": "차분하게",
        "required_events": [],
        "turn_limit": 3,
    }
    fake = FakeProposalModel(reply)
    assert request_proposal(
        fake, instructions="계획", context=scene_context, schema=ScenePlanProposal
    ) == ScenePlanProposal.model_validate(reply)

    for invalid in (None, "invalid raw response", {**reply, "turn_limit": "3"}):
        fake.reply = invalid
        with pytest.raises(InvalidModelResponseError, match="ScenePlanProposal"):
            request_proposal(
                fake, instructions="계획", context=scene_context, schema=ScenePlanProposal
            )


@pytest.mark.parametrize(
    ("schema", "response", "message"),
    [
        (
            DialogueBlockProposal,
            {
                "objective": "약속을 잡는다",
                "guidance": "차분하게",
                "participants": ["heroine_a"],
                "first_speaker": "heroine_b",
                "max_turns": 3,
            },
            "first speaker must be a block participant",
        ),
        (
            SceneDraftProposal,
            {
                "narration": "눈이 내린다.",
                "decision": {"name": "invite", "prompt": "어떻게 할까?", "choices": []},
            },
            "choices",
        ),
        (
            EmotionProposal,
            {
                "kind": "happy",
                "intensity": 0,
                "trigger_event_id": uuid4(),
            },
            "Only a neutral emotion has zero intensity",
        ),
        (
            AnalysisProposal,
            {
                "choice_id": "invite_date",
                "affection_delta_proposal": {"heroine_a": 1},
                "memory_importance": 1.1,
                "event_id": uuid4(),
                "reason": "약속이 성립했다.",
            },
            "memory_importance",
        ),
    ],
)
def test_proposal_schemas_reject_invalid_agent_outputs(
    schema: type[BaseModel], response: dict, message: str
) -> None:
    """Reject invalid block, choice, emotion and importance fields at the model boundary."""
    with pytest.raises(ValidationError, match=message):
        schema.model_validate(response)


class _FlakyChat:
    """A chat client whose first calls time out."""

    def __init__(self, failures: int, reply: object) -> None:
        self.failures = failures
        self.reply = reply
        self.calls = 0

    def with_structured_output(self, *_args: object, **_kwargs: object) -> "_FlakyChat":
        return self

    def invoke(self, _messages: object) -> dict[str, object]:
        self.calls += 1
        if self.calls <= self.failures:
            raise openai.APITimeoutError(request=httpx.Request("POST", "https://api.openai.com"))
        return {"parsed": self.reply}


def test_a_timed_out_call_heals_by_a_retry(
    scene_context: ScenePlanInput, monkeypatch: pytest.MonkeyPatch
) -> None:
    """First line of defence: retry a call that timed out and record that it healed."""
    monkeypatch.setattr(model.time, "sleep", lambda _seconds: None)
    reports: list[dict[str, object]] = []
    monkeypatch.setattr(model, "report", lambda **kwargs: reports.append(kwargs))
    chat = _FlakyChat(failures=2, reply={"ok": True})
    flaky = OpenAIProposalModel(chat, retries=2)  # type: ignore[arg-type]
    assert flaky.propose("지시", scene_context, ScenePlanProposal) == {"ok": True}
    assert chat.calls == RETRIED_CALLS
    assert [item["outcome"] for item in reports] == ["retried", "retried", "recovered"]
    assert reports[-1]["category"] == "llm_timeout"


def test_a_call_out_of_retries_reports_the_model_unavailable(
    scene_context: ScenePlanInput, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After every retry fails, raise so the scene can turn to the interlude."""
    monkeypatch.setattr(model.time, "sleep", lambda _seconds: None)
    reports: list[dict[str, object]] = []
    monkeypatch.setattr(model, "report", lambda **kwargs: reports.append(kwargs))
    chat = _FlakyChat(failures=5, reply=None)
    flaky = OpenAIProposalModel(chat, retries=2)  # type: ignore[arg-type]
    with pytest.raises(ModelUnavailableError) as raised:
        flaky.propose("지시", scene_context, ScenePlanProposal)
    assert raised.value.category == "llm_timeout"
    assert chat.calls == RETRIED_CALLS
    assert reports[-1]["outcome"] == "exhausted"

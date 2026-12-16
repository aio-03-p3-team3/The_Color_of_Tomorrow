"""Structured proposal calls through a replaceable chat model."""

import time
from contextlib import AbstractContextManager, nullcontext
from typing import Protocol, Self

from langchain_openai import ChatOpenAI
from pydantic import BaseModel, ValidationError

from app.recovery import TRANSIENT_ERRORS, category_of, report
from app.settings import Settings

# Seconds to wait before each retry of a failed call.
RETRY_BACKOFF = (0.5, 1.0, 2.0)


class ModelConfigurationError(ValueError):
    """The generated-scene model credentials or name are missing."""


class InvalidModelResponseError(ValueError):
    """The model failed to produce a proposal that matches its schema."""


class ModelUnavailableError(RuntimeError):
    """The model kept timing out or failing after every allowed retry."""

    def __init__(self, category: str) -> None:
        """Keep the kind of failure for the incident record."""
        super().__init__(f"Model unavailable: {category}")
        self.category = category


class ProposalModel(Protocol):
    """Provider boundary shared by production calls and test doubles."""

    def propose(self, instructions: str, context: BaseModel, schema: type[BaseModel], /) -> object:
        """Return a proposal for schema validation."""


# The Director's scene plan and the screenwriter's draft follow many rules: they think longer.
PLANNING_SCHEMAS = frozenset({"ScenePlanProposal", "SceneDraftProposal"})


class OpenAIProposalModel:
    """Use LangChain to make one explicit structured chat call per proposal."""

    def __init__(
        self, chat: ChatOpenAI, planning: ChatOpenAI | None = None, *, retries: int = 0
    ) -> None:
        """Accept a configured chat client, optionally one for planning calls, and retries."""
        self._chat = chat
        self._planning = planning or chat
        self.retries = retries

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        """Configure the client when a caller requests a generation model."""
        key = settings.openai_api_key
        model = (settings.openai_model or "").strip()
        if key is None or not key.get_secret_value().strip() or not model:
            message = "Generated scenes require OPENAI_API_KEY and OPENAI_MODEL"
            raise ModelConfigurationError(message)

        def client(effort: str, timeout: float) -> ChatOpenAI:
            options = {"reasoning_effort": effort.strip()} if effort.strip() else {}
            # Retries are ours (propose), so each one is counted for the recovery report.
            return ChatOpenAI(model=model, api_key=key, max_retries=0, timeout=timeout, **options)

        chat = client(settings.openai_reasoning_effort, settings.openai_timeout_seconds)
        planning = client(settings.openai_planning_effort, settings.openai_planning_timeout_seconds)
        return cls(chat, planning, retries=settings.openai_retries)

    def propose(self, instructions: str, context: BaseModel, schema: type[BaseModel]) -> object:
        """Ask for a structured response using separate instructions and scene data."""
        chat = self._planning if schema.__name__ in PLANNING_SCHEMAS else self._chat
        structured = chat.with_structured_output(
            schema, method="function_calling", strict=False, include_raw=True
        )
        messages = [("system", instructions), ("human", context.model_dump_json())]
        failed = "llm_other"
        for attempt in range(1, self.retries + 2):
            try:
                response = structured.invoke(messages)
            except TRANSIENT_ERRORS as error:
                category = failed = category_of(error)
                if attempt > self.retries:
                    report(
                        scope="call",
                        category=category,
                        outcome="exhausted",
                        attempts=attempt,
                        detail=schema.__name__,
                    )
                    raise ModelUnavailableError(category) from error
                report(
                    scope="call",
                    category=category,
                    outcome="retried",
                    attempts=attempt,
                    detail=schema.__name__,
                )
                time.sleep(RETRY_BACKOFF[min(attempt, len(RETRY_BACKOFF)) - 1])
                continue
            if attempt > 1:
                report(
                    scope="call",
                    category=failed,
                    outcome="recovered",
                    attempts=attempt,
                    detail=schema.__name__,
                )
            return response["parsed"]
        message = "unreachable"
        raise AssertionError(message)


def request_proposal[ProposalT: BaseModel](
    model: ProposalModel,
    *,
    instructions: str,
    context: BaseModel,
    schema: type[ProposalT],
    trace: AbstractContextManager[None] | None = None,
) -> ProposalT:
    """Validate the model's proposal before handing it to game rules."""
    with trace if trace is not None else nullcontext():
        response = model.propose(instructions, context, schema)
        try:
            return schema.model_validate(response)
        except ValidationError:
            message = f"Model response does not match {schema.__name__}"
            raise InvalidModelResponseError(message) from None

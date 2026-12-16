"""Structured proposal calls through a replaceable chat model."""

from contextlib import AbstractContextManager, nullcontext
from typing import Protocol, Self

from langchain_openai import ChatOpenAI
from pydantic import BaseModel, ValidationError

from app.settings import Settings


class ModelConfigurationError(ValueError):
    """The generated-scene model credentials or name are missing."""


class InvalidModelResponseError(ValueError):
    """The model failed to produce a proposal that matches its schema."""


class ProposalModel(Protocol):
    """Provider boundary shared by production calls and test doubles."""

    def propose(self, instructions: str, context: BaseModel, schema: type[BaseModel], /) -> object:
        """Return a proposal for schema validation."""


# The Director's scene plan and the screenwriter's draft follow many rules: they think longer.
PLANNING_SCHEMAS = frozenset({"ScenePlanProposal", "SceneDraftProposal"})


class OpenAIProposalModel:
    """Use LangChain to make one explicit structured chat call per proposal."""

    def __init__(self, chat: ChatOpenAI, planning: ChatOpenAI | None = None) -> None:
        """Accept a configured chat client, and optionally one for planning calls."""
        self._chat = chat
        self._planning = planning or chat

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        """Configure the client when a caller requests a generation model."""
        key = settings.openai_api_key
        model = (settings.openai_model or "").strip()
        if key is None or not key.get_secret_value().strip() or not model:
            message = "Generated scenes require OPENAI_API_KEY and OPENAI_MODEL"
            raise ModelConfigurationError(message)

        def client(effort: str) -> ChatOpenAI:
            options = {"reasoning_effort": effort.strip()} if effort.strip() else {}
            return ChatOpenAI(model=model, api_key=key, max_retries=0, **options)

        chat = client(settings.openai_reasoning_effort)
        if settings.openai_planning_effort.strip() == settings.openai_reasoning_effort.strip():
            return cls(chat)
        return cls(chat, client(settings.openai_planning_effort))

    def propose(self, instructions: str, context: BaseModel, schema: type[BaseModel]) -> object:
        """Ask for a structured response using separate instructions and scene data."""
        chat = self._planning if schema.__name__ in PLANNING_SCHEMAS else self._chat
        structured = chat.with_structured_output(
            schema, method="function_calling", strict=False, include_raw=True
        )
        response = structured.invoke(
            [("system", instructions), ("human", context.model_dump_json())]
        )
        return response["parsed"]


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

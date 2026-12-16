"""FastAPI entry point for the visual novel."""

import logging
import re
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from http import HTTPStatus
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.affection_view import AffectionView
from app.agent_monitor import AgentCallMonitor
from app.agents.scene_graph import CHAT_CHOICE
from app.api.agent_calls import router as agent_calls_router
from app.api.auth import AccountOwner, Owner, require_token
from app.api.auth import router as auth_router
from app.api.dependencies import Store
from app.api.errors import Error, error_responses, register_error_handlers
from app.api.ops import router as ops_router
from app.api.recovery import router as recovery_router
from app.api.snapshots import router as snapshots_router
from app.database import database_url, game_engine
from app.generation import configured_graph
from app.given_names import GIVEN_NAME_PATTERN, GIVEN_NAMES
from app.guard import DEFLECTED_LINE, openai_moderation
from app.memory import configured_embeddings
from app.sessions import SessionStore
from app.settings import Settings, get_settings
from app.story import SessionView


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Own the database engine for the server lifetime."""
    settings = getattr(application.state, "settings", None) or get_settings()
    engine = game_engine(database_url(settings))
    try:
        with (
            configured_graph(settings, engine.url) as graph,
            ThreadPoolExecutor(max_workers=6, thread_name_prefix="director-prefetch") as prefetch,
            ThreadPoolExecutor(max_workers=16, thread_name_prefix="scene") as foreground,
        ):
            application.state.session_store = SessionStore(
                engine,
                graph,
                monitor=getattr(application.state, "agent_monitor", None),
                embeddings=configured_embeddings(settings) if graph is not None else None,
                embedding_name=settings.openai_embedding_model,
                prefetch=prefetch,
                foreground=foreground,
                scene_wait_seconds=settings.scene_wait_seconds,
                moderation=openai_moderation(settings.openai_api_key.get_secret_value())
                if graph is not None and settings.openai_api_key is not None
                else None,
            )
            lifecycle = application.state.session_store.lifecycle
            lifecycle.start()
            try:
                yield
            finally:
                # Runs on SIGTERM (docker stop): a kill skips it, and the next start says so.
                lifecycle.stop()
    finally:
        engine.dispose()


game_router = APIRouter(
    prefix="/api/game/sessions",
    tags=["게임"],
    dependencies=[Depends(require_token)],
    responses=error_responses(
        Error.AUTH_REQUIRED, Error.INVALID_TOKEN, Error.TOKEN_EXPIRED, Error.AUTH_NOT_CONFIGURED
    ),
)


class CreateSession(BaseModel):
    """Client-generated key reused if creating a game is retried."""

    model_config = ConfigDict(extra="forbid")

    client_request_id: UUID
    scenario_id: UUID | None = None


class AdvanceSession(BaseModel):
    """The revision the player is viewing."""

    model_config = ConfigDict(extra="forbid")

    revision: Annotated[int, Field(ge=0, strict=True)]


class SubmitChoice(AdvanceSession):
    """A choice offered by the current scene and its revision."""

    choice_id: Annotated[str, Field(min_length=1)]


CHAT_MAX_LENGTH = 120


class SendChat(AdvanceSession):
    """One free chat line from the player, accepted only when the Director opened chat."""

    text: Annotated[str, Field(max_length=400)]

    @field_validator("text")
    @classmethod
    def guard_text(cls, value: str) -> str:
        """Input guard: plain one-line speech, no markup that could close the prompt's tags."""
        cleaned = "".join(
            " " if not character.isprintable() else character
            for character in value
            if character not in "<>{}`"
        )
        text = " ".join(cleaned.split())
        if not text:
            message = "할 말을 입력해 주세요."
            raise ValueError(message)
        if len(text) > CHAT_MAX_LENGTH:
            message = f"한 번에 {CHAT_MAX_LENGTH}자까지 말할 수 있습니다."
            raise ValueError(message)
        return text


DEFAULT_PLAYER_NAME = "강이준"
REAL_NAME = "이율"
PLAYER_NAME_PATTERN = re.compile(r"[0-9A-Za-z가-힣 ]{1,12}")


class PlayerName(BaseModel):
    """The name shown to other students; blank uses the default alias."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(max_length=40)]

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        """Collapse spaces, apply the default, and refuse the prince's real name."""
        name = " ".join(value.split()) or DEFAULT_PLAYER_NAME
        if not PLAYER_NAME_PATTERN.fullmatch(name):
            message = "이름은 한글, 영문, 숫자, 공백으로 12자까지 입력할 수 있습니다."
            raise ValueError(message)
        if name.replace(" ", "") == REAL_NAME:
            message = "본명과 같은 이름은 쓸 수 없습니다."
            raise ValueError(message)
        return name


class GivenName(BaseModel):
    """A name the player gives something in the story; blank keeps the default."""

    model_config = ConfigDict(extra="forbid")

    key: Literal["app_name"]
    name: Annotated[str, Field(max_length=40)]

    @model_validator(mode="after")
    def normalize_name(self) -> "GivenName":
        """Collapse spaces and apply the story's default name."""
        name = " ".join(self.name.split()) or GIVEN_NAMES[self.key][1]
        if not GIVEN_NAME_PATTERN.fullmatch(name):
            message = "이름은 한글, 영문, 숫자, 공백으로 12자까지 쓸 수 있습니다."
            raise ValueError(message)
        self.name = name
        return self


class GivenNamesView(BaseModel):
    """Names the player gave things in a session."""

    given_names: dict[str, str]


class PlayerNameView(BaseModel):
    """The saved display name of a session."""

    player_name: str | None


def health() -> dict[str, Literal["ok"]]:
    """Return the service status."""
    return {"status": "ok"}


@game_router.post("", status_code=HTTPStatus.CREATED)
def create_session(command: CreateSession, store: Store, owner: Owner) -> SessionView:
    """Start or recover a game using a stable creation request ID."""
    return store.create(command.client_request_id, owner, command.scenario_id)


@game_router.get("/latest")
def resume_latest(owner: AccountOwner, store: Store) -> SessionView:
    """Resume the most recently committed game for the current account."""
    return store.latest(owner)


@game_router.get("/latest/affection")
def latest_affection(owner: AccountOwner, store: Store) -> AffectionView:
    """Show the latest game's hidden scores and why they moved (operations screen only)."""
    return store.latest_affection(owner)


@game_router.get("/{session_id}")
def read_session(session_id: UUID, store: Store, owner: Owner) -> SessionView:
    """Resume at the current scene, choice, or ending."""
    return store.read(session_id, owner)


@game_router.post("/{session_id}/advance")
def advance_session(
    session_id: UUID, command: AdvanceSession, store: Store, owner: Owner
) -> SessionView:
    """Advance after reading the current scene."""
    return store.move(session_id, owner, command.revision)


@game_router.post("/{session_id}/choices")
def submit_choice(
    session_id: UUID, command: SubmitChoice, store: Store, owner: Owner
) -> SessionView:
    """Apply a choice from the current decision and return its result."""
    return store.move(session_id, owner, command.revision, command.choice_id)


@game_router.post("/{session_id}/chat")
def send_chat(session_id: UUID, command: SendChat, store: Store, owner: Owner) -> SessionView:
    """Say one line as 율 when the scene waits for free chat."""
    text = command.text
    rule = store.guard.check(text)
    if rule is not None:
        # Input guardrail: record the attack and let the scene hear a harmless line instead.
        store.guard.record(session_id, rule, text)
        text = DEFLECTED_LINE
    return store.move(session_id, owner, command.revision, CHAT_CHOICE, chat=text)


@game_router.put("/{session_id}/player-name")
def save_player_name(
    session_id: UUID, command: PlayerName, store: Store, owner: Owner
) -> PlayerNameView:
    """Save the display name chosen in the prologue."""
    return PlayerNameView(player_name=store.set_player_name(session_id, owner, command.name))


@game_router.get("/{session_id}/player-name")
def read_player_name(session_id: UUID, store: Store, owner: Owner) -> PlayerNameView:
    """Read the saved display name, or null before it is chosen."""
    return PlayerNameView(player_name=store.player_name(session_id, owner))


@game_router.put("/{session_id}/given-names")
def save_given_name(
    session_id: UUID, command: GivenName, store: Store, owner: Owner
) -> GivenNamesView:
    """Save a name the player gave something, such as the app."""
    return GivenNamesView(
        given_names=store.set_given_name(session_id, owner, command.key, command.name)
    )


@game_router.get("/{session_id}/given-names")
def read_given_names(session_id: UUID, store: Store, owner: Owner) -> GivenNamesView:
    """Read the names the player gave things so far."""
    return GivenNamesView(given_names=store.given_names(session_id, owner))


def _show_agent_logs() -> None:
    """Print the app's INFO logs (director hand-off, staging) next to Uvicorn's output."""
    logger = logging.getLogger("app")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s:     %(name)s %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the API with development routes only in the explicit development environment."""
    config = settings or get_settings()
    _show_agent_logs()
    application = FastAPI(title=config.app_name, lifespan=lifespan)
    if settings is not None:
        application.state.settings = settings
        application.dependency_overrides[get_settings] = lambda: settings
    register_error_handlers(application)
    application.add_api_route("/api/health", health)
    application.include_router(auth_router, prefix="/api")
    application.include_router(game_router)
    application.include_router(snapshots_router)
    # The operations log (agent calls, recovery rate, blocked attacks) is part of the demo.
    application.state.agent_monitor = AgentCallMonitor()
    application.include_router(ops_router)
    if config.app_env == "development":
        application.include_router(agent_calls_router)
        application.include_router(recovery_router)
    return application


app = create_app()

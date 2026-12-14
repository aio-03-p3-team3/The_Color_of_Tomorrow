"""FastAPI entry point for the visual novel."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from http import HTTPStatus
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel, ConfigDict, Field

from app.agent_monitor import AgentCallMonitor
from app.api.agent_calls import router as agent_calls_router
from app.api.auth import AccountOwner, Owner, require_token
from app.api.auth import router as auth_router
from app.api.dependencies import Store
from app.api.errors import Error, error_responses, register_error_handlers
from app.api.snapshots import router as snapshots_router
from app.database import database_url, game_engine
from app.generation import configured_graph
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
        with configured_graph(settings, engine.url) as graph:
            application.state.session_store = SessionStore(
                engine,
                graph,
                monitor=getattr(application.state, "agent_monitor", None),
                embeddings=configured_embeddings(settings) if graph is not None else None,
                embedding_name=settings.openai_embedding_model,
            )
            yield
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


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the API with development routes only in the explicit development environment."""
    config = settings or get_settings()
    application = FastAPI(title=config.app_name, lifespan=lifespan)
    if settings is not None:
        application.state.settings = settings
        application.dependency_overrides[get_settings] = lambda: settings
    register_error_handlers(application)
    application.add_api_route("/api/health", health)
    application.include_router(auth_router, prefix="/api")
    application.include_router(game_router)
    application.include_router(snapshots_router)
    if config.app_env == "development":
        application.state.agent_monitor = AgentCallMonitor()
        application.include_router(agent_calls_router)
    return application


app = create_app()

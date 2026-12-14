"""FastAPI entry point for the visual novel."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from http import HTTPStatus
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import create_engine

from app.api.auth import require_token
from app.api.auth import router as auth_router
from app.api.errors import Error, error_responses, register_error_handlers
from app.database import database_url
from app.sessions import SavedSession, SessionStore
from app.settings import get_settings
from app.story import NEXT_STEP, GameState, SessionView, Step, apply_choice, present


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Own the database engine for the server lifetime."""
    engine = create_engine(database_url(get_settings()), pool_pre_ping=True)
    try:
        application.state.session_store = SessionStore(engine)
        yield
    finally:
        engine.dispose()


app = FastAPI(title=get_settings().app_name, lifespan=lifespan)
register_error_handlers(app)
app.include_router(auth_router, prefix="/api")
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


class AdvanceSession(BaseModel):
    """The revision the player is viewing."""

    model_config = ConfigDict(extra="forbid")

    revision: Annotated[int, Field(ge=0, strict=True)]


class SubmitChoice(AdvanceSession):
    """A choice offered by the current scene and its revision."""

    choice_id: Annotated[str, Field(min_length=1)]


def get_store(request: Request) -> SessionStore:
    """Return the session store for the running application."""
    return request.app.state.session_store


Store = Annotated[SessionStore, Depends(get_store)]


def _stale_revision() -> HTTPException:
    return HTTPException(
        HTTPStatus.CONFLICT,
        detail={
            "code": "STALE_REVISION",
            "message": "게임 상태가 바뀌었습니다. 다시 조회해 주세요.",
        },
    )


def _load(store: SessionStore, session_id: UUID) -> SavedSession:
    saved = store.get(session_id)
    if saved is None:
        raise HTTPException(
            HTTPStatus.NOT_FOUND,
            detail={"code": "SESSION_NOT_FOUND", "message": "게임 세션을 찾을 수 없습니다."},
        )
    return saved


def _require_revision(saved: SavedSession, revision: int) -> None:
    if saved.revision != revision:
        raise _stale_revision()


def _save(store: SessionStore, saved: SavedSession, state: GameState) -> SessionView:
    updated = store.save(saved.id, saved.revision, state)
    if updated is None:
        raise _stale_revision()
    return present(updated.id, updated.revision, updated.state)


@app.get("/api/health")
def health() -> dict[str, Literal["ok"]]:
    """Return the service status."""
    return {"status": "ok"}


@game_router.post("", status_code=HTTPStatus.CREATED)
def create_session(command: CreateSession, store: Store) -> SessionView:
    """Start or recover a game using a stable creation request ID."""
    saved = store.create(command.client_request_id)
    return present(saved.id, saved.revision, saved.state)


@game_router.get("/{session_id}")
def read_session(session_id: UUID, store: Store) -> SessionView:
    """Resume at the current scene, choice, or ending."""
    saved = _load(store, session_id)
    return present(saved.id, saved.revision, saved.state)


@game_router.post("/{session_id}/advance")
def advance_session(session_id: UUID, command: AdvanceSession, store: Store) -> SessionView:
    """Advance after reading the current scene."""
    saved = _load(store, session_id)
    _require_revision(saved, command.revision)
    next_step = NEXT_STEP.get(saved.state.step)
    if next_step is None:
        raise HTTPException(
            HTTPStatus.CONFLICT,
            detail={
                "code": "CANNOT_ADVANCE",
                "message": "현재 장면은 다음 장면으로 넘길 수 없습니다.",
            },
        )
    return _save(store, saved, saved.state.model_copy(update={"step": next_step}))


@game_router.post("/{session_id}/choices")
def submit_choice(session_id: UUID, command: SubmitChoice, store: Store) -> SessionView:
    """Apply a choice from the current decision and return its result."""
    saved = _load(store, session_id)
    _require_revision(saved, command.revision)
    if saved.state.step not in (Step.INVITATION, Step.CONFESSION):
        raise HTTPException(
            HTTPStatus.CONFLICT,
            detail={
                "code": "CHOICE_NOT_PENDING",
                "message": "현재 선택을 기다리는 장면이 아닙니다.",
            },
        )
    next_state = apply_choice(saved.state, command.choice_id)
    if next_state is None:
        raise HTTPException(
            HTTPStatus.UNPROCESSABLE_ENTITY,
            detail={"code": "INVALID_CHOICE", "message": "현재 장면의 선택지가 아닙니다."},
        )
    return _save(store, saved, next_state)


app.include_router(game_router)

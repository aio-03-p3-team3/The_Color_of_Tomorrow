"""Persistent sessions and atomic changes to their story revision."""

from dataclasses import dataclass
from http import HTTPStatus
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import Connection, Row, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine

from app.database import upgrade_sqlite
from app.history import HistoryWriter, ensure_history
from app.scenario_runtime import Cursor, InvalidMoveError, MoveError, Timeline
from app.scenarios import DEFAULT_SCENARIO
from app.schema import game_sessions, scenario_metadata
from app.story import NEXT_STEP, GameState, SessionView, Step, apply_choice, present


@dataclass(frozen=True, slots=True)
class SavedSession:
    """The stored game state at a particular revision."""

    id: UUID
    revision: int
    scenario_id: UUID | None
    state: GameState | Cursor

    @classmethod
    def from_row(cls, row: Row) -> "SavedSession":
        """Read legacy saves and published scenario cursors using their original format."""
        state_type = GameState if row.scenario_id is None else Cursor
        return cls(row.id, row.revision, row.scenario_id, state_type.model_validate(row.state))


def _session_error(status: HTTPStatus, code: str, message: str) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message})


def _not_found() -> HTTPException:
    return _session_error(
        HTTPStatus.NOT_FOUND, "SESSION_NOT_FOUND", "게임 세션을 찾을 수 없습니다."
    )


def _move_legacy(state: GameState, choice: str | None) -> GameState:
    if choice is None:
        next_step = NEXT_STEP.get(state.step)
        if next_step is None:
            raise InvalidMoveError(MoveError.CANNOT_ADVANCE)
        return state.model_copy(update={"step": next_step})
    if state.step not in (Step.INVITATION, Step.CONFESSION):
        raise InvalidMoveError(MoveError.CHOICE_NOT_PENDING)
    next_state = apply_choice(state, choice)
    if next_state is None:
        raise InvalidMoveError(MoveError.INVALID_CHOICE)
    return next_state


def _session_view(connection: Connection, saved: SavedSession) -> SessionView:
    if isinstance(saved.state, GameState):
        return present(saved.id, saved.revision, saved.state)
    return Timeline.load(connection, saved.scenario_id).present(
        saved.id, saved.scenario_id, saved.revision, saved.state
    )


class SessionStore:
    """Persist sessions with scoped creation keys and compare-and-swap updates."""

    def __init__(self, engine: Engine) -> None:
        """Migrate local SQLite or use the remotely migrated PostgreSQL schema."""
        self.engine = engine
        if engine.dialect.name == "sqlite":
            self.engine = engine.execution_options(schema_translate_map={"game": None})
            upgrade_sqlite(self.engine)

    def create(self, request_id: UUID, owner: UUID | None, scenario_id: UUID | None) -> SessionView:
        """Create a game pinned to a published version or recover an existing request."""
        request_scope = (game_sessions.c.account_id == owner) & (
            game_sessions.c.client_request_id == request_id
        )
        with self.engine.connect() as connection:
            existing = connection.execute(select(game_sessions).where(request_scope)).one_or_none()
            if existing is not None:
                return _session_view(connection, SavedSession.from_row(existing))
            if owner is None:
                raise _session_error(
                    HTTPStatus.FORBIDDEN,
                    "ACCOUNT_REQUIRED",
                    "새 게임을 시작하려면 로그인해 주세요.",
                )
            published = select(scenario_metadata.c.id).where(
                scenario_metadata.c.status == "published"
            )
            if scenario_id is None:
                published = (
                    published.where(scenario_metadata.c.name == DEFAULT_SCENARIO)
                    .order_by(scenario_metadata.c.version.desc())
                    .limit(1)
                )
            else:
                published = published.where(scenario_metadata.c.id == scenario_id)
            pinned_id = connection.execute(published).scalar_one_or_none()
            if pinned_id is None:
                raise _session_error(
                    HTTPStatus.NOT_FOUND,
                    "SCENARIO_NOT_FOUND",
                    "게시된 시나리오를 찾을 수 없습니다.",
                )
            timeline = Timeline.load(connection, pinned_id)
            opening = timeline.start()
        insert = sqlite_insert if self.engine.dialect.name == "sqlite" else pg_insert
        with self.engine.begin() as connection:
            row = connection.execute(
                insert(game_sessions)
                .values(
                    id=uuid4(),
                    account_id=owner,
                    client_request_id=request_id,
                    scenario_id=pinned_id,
                    revision=0,
                    state=opening.cursor.model_dump(mode="json"),
                )
                .on_conflict_do_nothing(index_elements=["account_id", "client_request_id"])
                .returning(game_sessions)
            ).one_or_none()
            if row is None:
                existing = connection.execute(select(game_sessions).where(request_scope)).one()
                return _session_view(connection, SavedSession.from_row(existing))
            cursor = HistoryWriter(connection, row.id).record(opening)
            connection.execute(
                update(game_sessions)
                .where(game_sessions.c.id == row.id)
                .values(state=cursor.model_dump(mode="json"))
            )
            return timeline.present(row.id, pinned_id, row.revision, cursor)

    def read(self, session_id: UUID, owner: UUID | None) -> SessionView:
        """Resume a session at its current committed point."""
        with self.engine.connect() as connection:
            row = connection.execute(
                select(game_sessions).where(
                    game_sessions.c.id == session_id, game_sessions.c.account_id == owner
                )
            ).one_or_none()
            if row is None:
                raise _not_found()
            return _session_view(connection, SavedSession.from_row(row))

    def move(
        self, session_id: UUID, owner: UUID | None, revision: int, choice: str | None = None
    ) -> SessionView:
        """Advance or submit a choice once, with an atomic revision check."""
        scope = (game_sessions.c.id == session_id) & (game_sessions.c.account_id == owner)
        try:
            with self.engine.begin() as connection:
                row = connection.execute(
                    update(game_sessions)
                    .where(scope, game_sessions.c.revision == revision)
                    .values(revision=revision + 1)
                    .returning(game_sessions)
                ).one_or_none()
                if row is None:
                    if (
                        connection.execute(
                            select(game_sessions.c.id).where(scope)
                        ).scalar_one_or_none()
                        is None
                    ):
                        raise _not_found()
                    raise _session_error(
                        HTTPStatus.CONFLICT,
                        "STALE_REVISION",
                        "게임 상태가 바뀌었습니다. 다시 조회해 주세요.",
                    )
                saved = SavedSession.from_row(row)
                if isinstance(saved.state, GameState):
                    state = _move_legacy(saved.state, choice)
                    view = present(session_id, saved.revision, state)
                else:
                    timeline = Timeline.load(connection, saved.scenario_id)
                    writer = HistoryWriter(connection, session_id)
                    previous = ensure_history(saved.state, timeline, writer)
                    state = writer.record(timeline.move(previous, choice), previous, choice)
                    view = timeline.present(session_id, saved.scenario_id, saved.revision, state)
                connection.execute(
                    update(game_sessions).where(scope).values(state=state.model_dump(mode="json"))
                )
                return view
        except InvalidMoveError as exc:
            status = (
                HTTPStatus.UNPROCESSABLE_ENTITY
                if exc.error == MoveError.INVALID_CHOICE
                else HTTPStatus.CONFLICT
            )
            raise _session_error(status, exc.error.name, exc.error.value) from exc

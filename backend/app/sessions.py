"""Persistent sessions and atomic changes to their story revision."""

from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy import JSON, Column, Integer, MetaData, Table, Uuid, insert, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from app.story import GameState

metadata = MetaData()
game_sessions = Table(
    "visual_novel_sessions",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("client_request_id", Uuid, nullable=False, unique=True),
    Column("revision", Integer, nullable=False),
    Column("state", JSON, nullable=False),
    schema="game",
)


@dataclass(frozen=True, slots=True)
class SavedSession:
    """The stored game state at a particular revision."""

    id: UUID
    revision: int
    state: GameState


class SessionStore:
    """Save sessions with a request key for creation and a revision for updates."""

    def __init__(self, engine: Engine) -> None:
        """Create the local SQLite table or use the migrated PostgreSQL schema."""
        self.engine = engine
        if engine.dialect.name == "sqlite":
            self.engine = engine.execution_options(schema_translate_map={"game": None})
            metadata.create_all(self.engine)

    def create(self, client_request_id: UUID) -> SavedSession:
        """Create an opening state, or load the same session on a creation retry."""
        saved = SavedSession(id=uuid4(), revision=0, state=GameState())
        try:
            with self.engine.begin() as connection:
                connection.execute(
                    insert(game_sessions).values(
                        id=saved.id,
                        client_request_id=client_request_id,
                        revision=saved.revision,
                        state=saved.state.model_dump(mode="json"),
                    ),
                )
        except IntegrityError:
            with self.engine.connect() as connection:
                row = connection.execute(
                    select(game_sessions).where(
                        game_sessions.c.client_request_id == client_request_id
                    ),
                ).one_or_none()
            if row is None:
                raise
            return SavedSession(row.id, row.revision, GameState.model_validate(row.state))
        return saved

    def get(self, session_id: UUID) -> SavedSession | None:
        """Load a session by its public identifier."""
        with self.engine.connect() as connection:
            row = connection.execute(
                select(game_sessions).where(game_sessions.c.id == session_id),
            ).one_or_none()
        if row is None:
            return None
        return SavedSession(row.id, row.revision, GameState.model_validate(row.state))

    def save(self, session_id: UUID, revision: int, state: GameState) -> SavedSession | None:
        """Commit only if the revision still matches, including after a concurrent update."""
        with self.engine.begin() as connection:
            result = connection.execute(
                update(game_sessions)
                .where(game_sessions.c.id == session_id, game_sessions.c.revision == revision)
                .values(revision=revision + 1, state=state.model_dump(mode="json")),
            )
            if result.rowcount != 1:
                return None
        return SavedSession(session_id, revision + 1, state)

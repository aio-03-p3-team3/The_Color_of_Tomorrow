"""Bound SQL and common operations shared by game persistence."""

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb
from sqlalchemy import text
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.errors import ApiError, Error


class Store:
    """A database session and the server timestamp captured for its work."""

    def __init__(self, session: AsyncSession | None, *, now: datetime | None = None) -> None:
        """Associate the database session with the request clock."""
        self._session = session
        self.now = now if now is not None else datetime.now(UTC)

    @property
    def session(self) -> AsyncSession:
        """Defer an unavailable DB error until the route validates its inputs."""
        if self._session is None:
            raise ApiError(Error.SERVICE_UNAVAILABLE)
        return self._session

    async def execute(self, sql: str, **params: object) -> None:
        """Execute a mutation with bound values."""
        await self.session.execute(text(sql), params)

    async def one(self, sql: str, **params: object) -> RowMapping | None:
        """Fetch one row or return None."""
        result = await self.session.execute(text(sql), params)
        return result.mappings().one_or_none()

    async def all(self, sql: str, **params: object) -> Sequence[RowMapping]:
        """Fetch rows in query order."""
        result = await self.session.execute(text(sql), params)
        return result.mappings().all()

    async def require(self, error: Error, sql: str, **params: object) -> RowMapping:
        """Fetch a row protected by the caller's scope."""
        row = await self.one(sql, **params)
        if row is None:
            raise ApiError(error)
        return row

    async def count(self, sql: str, **params: object) -> int:
        """Return a count or sequence expression."""
        result = await self.session.execute(text(sql), params)
        return result.scalar_one()

    async def game(self, session_id: UUID, *, lock: bool = False) -> RowMapping:
        """Resolve the session and optionally serialize changes within it."""
        query = "SELECT * FROM game.game_sessions WHERE id=:session_id"
        if lock:
            query += " FOR UPDATE"
        return await self.require(Error.SESSION_NOT_FOUND, query, session_id=session_id)

    async def queue(self, session_id: UUID, kind: str, key: str, **payload: object) -> None:
        """Register one durable job for a given logical action."""
        await self.execute(
            """
            INSERT INTO integration.game_jobs (id, session_id, kind, dedupe_key, payload, run_after)
            VALUES (:id,:session_id,:kind,:key,:payload,:now)
            ON CONFLICT (session_id,kind,dedupe_key) DO NOTHING
            """,
            id=uuid4(),
            session_id=session_id,
            kind=kind,
            key=key,
            payload=Jsonb(payload),
            now=self.now,
        )

    async def room(self, session_id: UUID, conversation_id: UUID) -> RowMapping:
        """Read a conversation and its public NPC profile in the current session."""
        return await self.require(
            Error.CONVERSATION_NOT_FOUND,
            """
            SELECT a.*, c.id AS conversation_id, c.last_read_seq, c.npc_actor_id
            FROM game.conversations c JOIN game.session_actors a
              ON (a.session_id,a.id)=(c.session_id,c.npc_actor_id)
            WHERE c.session_id=:sid AND c.id=:cid
            """,
            sid=session_id,
            cid=conversation_id,
        )

    async def player(self, session_id: UUID) -> UUID:
        """Read the sole player actor for the session."""
        row = await self.require(
            Error.INTERNAL_ERROR,
            "SELECT id FROM game.session_actors WHERE session_id=:sid AND kind='player'",
            sid=session_id,
        )
        return row["id"]

    async def add_item(self, session_id: UUID, conversation_id: UUID, **item: object) -> RowMapping:
        """Append a timeline entry while the game session is locked."""
        seq = await self.count(
            """
            SELECT coalesce(max(seq),0)+1 FROM game.conversation_items
            WHERE session_id=:sid AND conversation_id=:cid
            """,
            sid=session_id,
            cid=conversation_id,
        )
        return await self.insert(
            "game.conversation_items",
            id=uuid4(),
            session_id=session_id,
            conversation_id=conversation_id,
            seq=seq,
            **item,
        )

    async def notify(
        self, session_id: UUID, at: datetime, summary: str, key: str, **target: object
    ) -> None:
        """Save a home notification alongside its source action."""
        await self.insert(
            "game.notifications",
            id=uuid4(),
            session_id=session_id,
            occurred_at=at,
            summary=summary,
            dedupe_key=key,
            **target,
        )

    async def insert(self, table: str, **values: object) -> RowMapping:
        """Insert values using internal table and column names."""
        columns = ", ".join(values)
        binds = ", ".join(f":{column}" for column in values)
        return await self.require(
            Error.INTERNAL_ERROR,
            # Table names and keyword names come from the calling modules.
            f"INSERT INTO {table} ({columns}) VALUES ({binds}) RETURNING *",  # noqa: S608
            **values,
        )


def character_view(actor: RowMapping) -> dict[str, Any]:
    """Return the public subset of a session actor."""
    return {"id": actor["id"], "name": actor["display_name"], "avatar_url": actor["avatar_url"]}

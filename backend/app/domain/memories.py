"""NPC-owned observations, reflection ranges, and semantic memory lookup."""

from collections.abc import Sequence
from math import isfinite
from uuid import UUID

from pgvector import Vector
from sqlalchemy.engine import RowMapping

from app.api.errors import Error
from app.db.store import Store
from app.workflows.provider import EMBEDDING_DIMENSIONS, EMBEDDING_MODEL

REFLECTION_THRESHOLD = 30


async def add_memory(db: Store, sid: UUID, npc: UUID, key: str, **values: object) -> int:
    """Append a memory under the NPC state lock and enqueue its embedding."""
    await db.require(
        Error.INTERNAL_ERROR,
        "SELECT version FROM game.npc_states WHERE "
        "session_id=:sid AND npc_actor_id=:npc FOR UPDATE",
        sid=sid,
        npc=npc,
    )
    prior = await db.one(
        "SELECT seq FROM game.npc_memories WHERE session_id=:sid "
        "AND npc_actor_id=:npc AND dedupe_key=:key",
        sid=sid,
        npc=npc,
        key=key,
    )
    if prior:
        return prior["seq"]
    seq = await db.count(
        "SELECT coalesce(max(seq),0)+1 FROM game.npc_memories "
        "WHERE session_id=:sid AND npc_actor_id=:npc",
        sid=sid,
        npc=npc,
    )
    await db.insert(
        "game.npc_memories",
        session_id=sid,
        npc_actor_id=npc,
        seq=seq,
        dedupe_key=key,
        **values,
    )
    await queue_embedding(db, sid, npc, seq)
    return seq


async def queue_embedding(db: Store, sid: UUID, npc: UUID, seq: int) -> None:
    """Schedule a single embedding for a committed NPC memory."""
    await db.queue(
        sid,
        "embed",
        f"{npc}:{seq}:{EMBEDDING_MODEL}",
        npc=str(npc),
        seq=seq,
        model=EMBEDDING_MODEL,
    )


async def latest_reflection(db: Store, sid: UUID, npc: UUID) -> RowMapping | None:
    """Find the last successful result for one NPC."""
    return await db.one(
        """
        SELECT * FROM game.npc_memories
        WHERE session_id=:sid AND npc_actor_id=:npc AND kind='reflection'
        ORDER BY seq DESC LIMIT 1
        """,
        sid=sid,
        npc=npc,
    )


async def observations(
    db: Store,
    sid: UUID,
    npc: UUID,
    lower: int,
    upper: int,
) -> Sequence[RowMapping]:
    """Return exactly the observations within the supplied reflection range."""
    return await db.all(
        """
        SELECT * FROM game.npc_memories
        WHERE session_id=:sid AND npc_actor_id=:npc AND kind='observation'
            AND seq > :lower AND seq <= :upper ORDER BY seq
        """,
        sid=sid,
        npc=npc,
        lower=lower,
        upper=upper,
    )


async def queue_reflection(db: Store, sid: UUID, npc: UUID, *, force: bool = False) -> None:
    """Schedule reflection when importance or a game boundary calls for it."""
    latest = await latest_reflection(db, sid, npc)
    bounds = await db.one(
        """
        SELECT max(seq) AS upper, coalesce(sum(importance),0) AS importance
        FROM game.npc_memories WHERE session_id=:sid AND npc_actor_id=:npc
            AND kind='observation' AND seq > :lower
        """,
        sid=sid,
        npc=npc,
        lower=latest["through_seq"] if latest else 0,
    )
    if (
        bounds
        and bounds["upper"]
        and (bounds["importance"] >= REFLECTION_THRESHOLD or (force and bounds["importance"]))
    ):
        await db.queue(sid, "reflect", f"{npc}:{bounds['upper']}", npc=str(npc))


def vector_parameter(vector: Sequence[float]) -> str:
    """Validate a dense, nonzero vector before casting it in PostgreSQL."""
    if (
        len(vector) != EMBEDDING_DIMENSIONS
        or not all(isfinite(value) for value in vector)
        or not any(vector)
    ):
        message = "Expected a finite, nonzero 1536-dimensional embedding"
        raise ValueError(message)
    return Vector(vector).to_text()


async def relevant_memories(
    db: Store,
    sid: UUID,
    npc: UUID,
    query: Sequence[float] | None = None,
) -> Sequence[RowMapping]:
    """Read up to eight owned memories by cosine distance or recency."""
    if query is not None:
        rows = await db.all(
            """
            SELECT m.seq, m.kind, m.content FROM game.npc_memory_embeddings e
            JOIN game.npc_memories m ON (m.session_id,m.npc_actor_id,m.seq)
                = (e.session_id,e.npc_actor_id,e.memory_seq)
            WHERE e.session_id=:sid AND e.npc_actor_id=:npc AND e.model=:model
            ORDER BY e.embedding OPERATOR(public.<=>) CAST(:vector AS public.vector(1536)),
                e.memory_seq DESC LIMIT 8
            """,
            sid=sid,
            npc=npc,
            model=EMBEDDING_MODEL,
            vector=vector_parameter(query),
        )
        if rows:
            return rows
    return await db.all(
        """
        SELECT seq, kind, content FROM game.npc_memories
        WHERE session_id=:sid AND npc_actor_id=:npc ORDER BY seq DESC LIMIT 8
        """,
        sid=sid,
        npc=npc,
    )

"""NPC-owned observations, reflection ranges, and recent memory lookup."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.engine import RowMapping

from app.api.errors import Error
from app.db.store import Store

REFLECTION_THRESHOLD = 30


async def add_memory(db: Store, sid: UUID, npc: UUID, key: str, **values: object) -> int:
    """Append a memory under the NPC state lock."""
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
    return seq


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


async def relevant_memories(
    db: Store,
    sid: UUID,
    npc: UUID,
) -> Sequence[RowMapping]:
    """Read up to eight owned memories in reverse chronological order."""
    return await db.all(
        """
        SELECT seq, kind, content FROM game.npc_memories
        WHERE session_id=:sid AND npc_actor_id=:npc ORDER BY seq DESC LIMIT 8
        """,
        sid=sid,
        npc=npc,
    )

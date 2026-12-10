"""Queue embeddings for saved memories in restartable batches."""

import asyncio

from app.db.connection import transaction
from app.settings import Settings, get_settings
from app.workflows.provider import EMBEDDING_MODEL

BATCH_SIZE = 100


async def backfill(settings: Settings) -> int:
    """Enqueue old memories with the same keys used for new writes."""
    queued = 0
    while True:
        async with transaction(settings) as db:
            batch = await db.one(
                """
                WITH missing AS (
                    SELECT m.session_id,m.npc_actor_id,m.seq,
                        concat(m.npc_actor_id, ':', m.seq, ':', CAST(:model AS text)) AS job_key
                    FROM game.npc_memories m
                    WHERE NOT EXISTS (
                        SELECT 1 FROM game.npc_memory_embeddings e
                        WHERE (e.session_id,e.npc_actor_id,e.memory_seq)
                            =(m.session_id,m.npc_actor_id,m.seq)
                    ) AND NOT EXISTS (
                        SELECT 1 FROM integration.game_jobs j
                        WHERE j.session_id=m.session_id AND j.kind='embed'
                            AND j.dedupe_key=concat(m.npc_actor_id, ':', m.seq, ':',
                                CAST(:model AS text))
                    ) ORDER BY m.session_id,m.npc_actor_id,m.seq LIMIT :limit
                ), added AS (
                    INSERT INTO integration.game_jobs
                        (id,session_id,kind,dedupe_key,payload,run_after)
                    SELECT gen_random_uuid(),session_id,'embed',job_key,
                        jsonb_build_object('npc',npc_actor_id,'seq',seq,'model',CAST(:model AS
                            text)),:now
                    FROM missing ON CONFLICT (session_id,kind,dedupe_key) DO NOTHING RETURNING id
                )
                SELECT (SELECT count(*) FROM missing) AS selected,
                    (SELECT count(*) FROM added) AS inserted
                """,
                model=EMBEDDING_MODEL,
                limit=BATCH_SIZE,
                now=db.now,
            )
        if batch is None or batch["selected"] == 0:
            return queued
        queued += batch["inserted"]


if __name__ == "__main__":
    total = asyncio.run(backfill(get_settings()))
    print(f"Queued {total} NPC memory embeddings.")  # noqa: T201

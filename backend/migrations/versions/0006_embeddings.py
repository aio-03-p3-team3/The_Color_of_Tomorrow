"""Model-specific NPC memory embeddings."""

from alembic import op
from sqlalchemy import DDL

revision = "0006"
down_revision = "0005"


def upgrade() -> None:
    op.execute(DDL("""
CREATE TABLE game.npc_memory_embeddings (
    session_id uuid NOT NULL,
    npc_actor_id uuid NOT NULL,
    memory_seq bigint NOT NULL,
    embedding public.vector(1536) NOT NULL,
    model text NOT NULL CHECK (model = 'text-embedding-3-small'),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (session_id, npc_actor_id, memory_seq),
    FOREIGN KEY (session_id, npc_actor_id, memory_seq)
        REFERENCES game.npc_memories(session_id, npc_actor_id, seq) ON DELETE CASCADE
);
    """))


def downgrade() -> None:
    op.execute(DDL("""
DROP TABLE game.npc_memory_embeddings;
DELETE FROM integration.game_jobs WHERE kind = 'embed';
    """))

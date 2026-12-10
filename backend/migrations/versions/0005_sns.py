"""Published SNS posts with author and memory provenance."""

from alembic import op
from sqlalchemy import DDL

revision = "0005"
down_revision = "0004"


def upgrade() -> None:
    op.execute(DDL("""
CREATE TABLE game.sns_posts (
    id uuid PRIMARY KEY,
    session_id uuid NOT NULL,
    author_actor_id uuid NOT NULL,
    published_at timestamp NOT NULL,
    text text NOT NULL CHECK (length(trim(text)) > 0),
    image_url text,
    category text NOT NULL CHECK (category IN ('daily','date')),
    proposal_id uuid,
    source_memory_seq bigint,
    UNIQUE (session_id, author_actor_id, source_memory_seq),
    CHECK ((category = 'date' AND proposal_id IS NOT NULL AND source_memory_seq IS NOT NULL)
        OR (category = 'daily' AND proposal_id IS NULL)),
    FOREIGN KEY (session_id, author_actor_id) REFERENCES game.npc_states(session_id, npc_actor_id),
    FOREIGN KEY (session_id, proposal_id) REFERENCES game.appointment_proposals(session_id, id),
    FOREIGN KEY (session_id, author_actor_id, source_memory_seq)
        REFERENCES game.npc_memories(session_id, npc_actor_id, seq)
);
CREATE INDEX sns_posts_latest ON game.sns_posts (session_id, published_at DESC, id DESC);
    """))


def downgrade() -> None:
    op.execute(DDL("""
DROP TABLE game.sns_posts;
    """))

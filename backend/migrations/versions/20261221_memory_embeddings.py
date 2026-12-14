"""Cache per-model embeddings for session-owned character memories."""

import sqlalchemy as sa
from pgvector.sqlalchemy import VECTOR

from alembic import op

revision = "20261221_memory_embeddings"
down_revision = "20261220_generated_work"
branch_labels = None
depends_on = None


def upgrade() -> None:
    postgres = op.get_context().dialect.name == "postgresql"
    schema = "game" if postgres else None
    prefix = "game." if postgres else ""
    if postgres:
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "memory_embeddings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "memory_id", sa.Uuid(), sa.ForeignKey(f"{prefix}character_memories.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("dimensions", sa.Integer(), nullable=False),
        sa.Column("embedding", VECTOR() if postgres else sa.JSON(), nullable=False),
        sa.UniqueConstraint("memory_id", "model", name="uq_memory_embeddings_model"),
        schema=schema,
    )


def downgrade() -> None:
    schema = "game" if op.get_context().dialect.name == "postgresql" else None
    op.drop_table("memory_embeddings", schema=schema)

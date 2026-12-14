"""Add manual snapshots and timestamps for resuming the latest committed game."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "20261219_snapshots"
down_revision = "20261218_story_history"
branch_labels = None
depends_on = None


def upgrade() -> None:
    schema = "game" if op.get_context().dialect.name == "postgresql" else None
    prefix = f"{schema}." if schema else ""
    timestamp = sa.DateTime(timezone=True) if schema else sa.Text()
    op.add_column("visual_novel_sessions", sa.Column("updated_at", timestamp), schema=schema)
    op.create_index(
        "ix_sessions_account_updated",
        "visual_novel_sessions",
        ["account_id", "updated_at"],
        schema=schema,
    )
    op.create_table(
        "save_snapshots",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "session_id",
            sa.Uuid(),
            sa.ForeignKey(f"{prefix}visual_novel_sessions.id"),
            nullable=False,
        ),
        sa.Column(
            "scenario_id", sa.Uuid(), sa.ForeignKey(f"{prefix}scenario_metadata.id"), nullable=False
        ),
        sa.Column("source_revision", sa.Integer(), nullable=False),
        sa.Column("saved_at", timestamp, nullable=False),
        sa.Column("payload", JSONB() if schema else sa.JSON(), nullable=False),
        sa.CheckConstraint("source_revision >= 0", name="ck_save_snapshots_revision"),
        schema=schema,
    )
    op.create_index("ix_save_snapshots_session", "save_snapshots", ["session_id"], schema=schema)


def downgrade() -> None:
    schema = "game" if op.get_context().dialect.name == "postgresql" else None
    op.drop_table("save_snapshots", schema=schema)
    op.drop_index("ix_sessions_account_updated", table_name="visual_novel_sessions", schema=schema)
    op.drop_column("visual_novel_sessions", "updated_at", schema=schema)

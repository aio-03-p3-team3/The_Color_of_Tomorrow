"""Record AutoHealing incidents for the recovery success rate."""

import sqlalchemy as sa

from alembic import op

revision = "20270110_recovery_events"
down_revision = "20270109_quiet_misses"
branch_labels = None
depends_on = None


def upgrade() -> None:
    schema = "game" if op.get_context().dialect.name == "postgresql" else None
    op.create_table(
        "recovery_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=True),
        sa.Column("scope", sa.String(16), nullable=False),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("detail", sa.String(500), nullable=False),
        schema=schema,
    )
    op.create_index(
        "ix_recovery_events_occurred_at", "recovery_events", ["occurred_at"], schema=schema
    )


def downgrade() -> None:
    schema = "game" if op.get_context().dialect.name == "postgresql" else None
    op.drop_index("ix_recovery_events_occurred_at", table_name="recovery_events", schema=schema)
    op.drop_table("recovery_events", schema=schema)

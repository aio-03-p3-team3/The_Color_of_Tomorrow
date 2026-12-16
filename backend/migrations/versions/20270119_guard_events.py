"""Record chat lines the input guard blocked as prompt attacks (operations log)."""

import sqlalchemy as sa

from alembic import op

revision = "20270119_guard_events"
down_revision = "20270118_repair_context"
branch_labels = None
depends_on = None


def upgrade() -> None:
    schema = "game" if op.get_context().dialect.name == "postgresql" else None
    op.create_table(
        "guard_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=True),
        sa.Column("rule", sa.String(32), nullable=False),
        sa.Column("excerpt", sa.String(80), nullable=False),
        schema=schema,
    )
    op.create_index("ix_guard_events_occurred_at", "guard_events", ["occurred_at"], schema=schema)


def downgrade() -> None:
    schema = "game" if op.get_context().dialect.name == "postgresql" else None
    op.drop_index("ix_guard_events_occurred_at", table_name="guard_events", schema=schema)
    op.drop_table("guard_events", schema=schema)

"""Create persistent visual novel sessions."""

import sqlalchemy as sa

from alembic import op

revision = "20261214_game_sessions"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create the session table in the PostgreSQL game schema or local SQLite."""
    schema = "game" if op.get_context().dialect.name == "postgresql" else None
    op.create_table(
        "visual_novel_sessions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("client_request_id", sa.Uuid(), nullable=False, unique=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("state", sa.JSON(), nullable=False),
        schema=schema,
    )


def downgrade() -> None:
    """Drop the session table."""
    schema = "game" if op.get_context().dialect.name == "postgresql" else None
    op.drop_table("visual_novel_sessions", schema=schema)

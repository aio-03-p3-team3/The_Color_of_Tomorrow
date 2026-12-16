"""Store the display name the player chose in the prologue."""

import sqlalchemy as sa

from alembic import op

revision = "20261224_player_name"
down_revision = "20261223_palace_prologue"
branch_labels = None
depends_on = None


def upgrade() -> None:
    schema = "game" if op.get_context().dialect.name == "postgresql" else None
    op.add_column(
        "visual_novel_sessions", sa.Column("player_name", sa.String(12)), schema=schema
    )


def downgrade() -> None:
    schema = "game" if op.get_context().dialect.name == "postgresql" else None
    op.drop_column("visual_novel_sessions", "player_name", schema=schema)

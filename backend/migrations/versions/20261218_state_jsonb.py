"""Convert PostgreSQL session state to JSONB without changing legacy values."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "20261218_state_jsonb"
down_revision = "20261217_prologue_v1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_context().dialect.name == "postgresql":
        op.alter_column(
            "visual_novel_sessions", "state", schema="game", existing_type=sa.JSON(),
            type_=JSONB(), postgresql_using="state::jsonb",
        )


def downgrade() -> None:
    if op.get_context().dialect.name == "postgresql":
        op.alter_column(
            "visual_novel_sessions", "state", schema="game", existing_type=JSONB(),
            type_=sa.JSON(), postgresql_using="state::json",
        )

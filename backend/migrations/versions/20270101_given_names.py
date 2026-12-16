"""Store the names the player gives things in the story (the app name, ...)."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "20270101_given_names"
down_revision = "20261231_december"
branch_labels = None
depends_on = None


def upgrade() -> None:
    schema = "game" if op.get_context().dialect.name == "postgresql" else None
    column = sa.JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql")
    op.add_column("visual_novel_sessions", sa.Column("given_names", column), schema=schema)


def downgrade() -> None:
    schema = "game" if op.get_context().dialect.name == "postgresql" else None
    op.drop_column("visual_novel_sessions", "given_names", schema=schema)

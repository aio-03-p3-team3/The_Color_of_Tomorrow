"""Store published assets and prepared generated-scene checkpoints."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "20261220_generated_work"
down_revision = "20261219_snapshots"
branch_labels = None
depends_on = None


def upgrade() -> None:
    schema = "game" if op.get_context().dialect.name == "postgresql" else None
    document = JSONB(none_as_null=True) if schema else sa.JSON(none_as_null=True)
    prefix = "game." if schema else ""
    op.create_table(
        "scenario_asset_catalogs",
        sa.Column("scenario_id", sa.Uuid(), sa.ForeignKey(f"{prefix}scenario_metadata.id"), primary_key=True),
        sa.Column("catalog", document, nullable=False),
        schema=schema,
    )
    op.create_table(
        "generated_scene_work",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("payload", document, nullable=False),
        schema=schema,
    )


def downgrade() -> None:
    schema = "game" if op.get_context().dialect.name == "postgresql" else None
    op.drop_table("generated_scene_work", schema=schema)
    op.drop_table("scenario_asset_catalogs", schema=schema)

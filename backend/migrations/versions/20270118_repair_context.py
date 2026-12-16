"""Restate the background of the 24th repair scenes and end the 23rd cleanly."""

from sqlalchemy import delete, select

from alembic import op

from app.scenarios import prologue_v26, register_and_publish
from app.schema import scenario_asset_catalogs, scenario_events, scenario_metadata

revision = "20270118_repair_context"
down_revision = "20270117_smooth_story"
branch_labels = None
depends_on = None


def _connection():
    connection = op.get_bind()
    if connection.dialect.name == "sqlite":
        return connection.execution_options(schema_translate_map={"game": None})
    return connection


def upgrade() -> None:
    register_and_publish(_connection(), prologue_v26())


def downgrade() -> None:
    connection = _connection()
    version = select(scenario_metadata.c.id).where(
        scenario_metadata.c.name == "winter_confession", scenario_metadata.c.version == 26
    )
    connection.execute(
        delete(scenario_asset_catalogs).where(scenario_asset_catalogs.c.scenario_id.in_(version))
    )
    connection.execute(delete(scenario_events).where(scenario_events.c.scenario_id.in_(version)))
    connection.execute(delete(scenario_metadata).where(scenario_metadata.c.id.in_(version)))

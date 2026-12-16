"""Publish the prologue that opens at the palace and classroom on 12/1."""

from sqlalchemy import delete, select

from alembic import op

from app.scenarios import prologue_v3, register_and_publish
from app.schema import scenario_events, scenario_metadata

revision = "20261223_palace_prologue"
down_revision = "20261222_affection_prologue"
branch_labels = None
depends_on = None


def _connection():
    connection = op.get_bind()
    if connection.dialect.name == "sqlite":
        return connection.execution_options(schema_translate_map={"game": None})
    return connection


def upgrade() -> None:
    register_and_publish(_connection(), prologue_v3())


def downgrade() -> None:
    connection = _connection()
    version = select(scenario_metadata.c.id).where(
        scenario_metadata.c.name == "winter_confession", scenario_metadata.c.version == 3
    )
    connection.execute(delete(scenario_events).where(scenario_events.c.scenario_id.in_(version)))
    connection.execute(delete(scenario_metadata).where(scenario_metadata.c.id.in_(version)))

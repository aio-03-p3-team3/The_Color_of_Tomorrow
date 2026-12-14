"""Register the validated development version of the Christmas scenario."""

import sqlalchemy as sa

from alembic import op

from app.scenarios import prologue_v1, register_and_publish
from app.schema import scenario_events, scenario_metadata

revision = "20261217_prologue_v1"
down_revision = "20261216_session_owners"
branch_labels = None
depends_on = None


def _connection():
    connection = op.get_bind()
    if connection.dialect.name == "sqlite":
        connection = connection.execution_options(schema_translate_map={"game": None})
    return connection


def upgrade() -> None:
    register_and_publish(_connection(), prologue_v1())


def downgrade() -> None:
    connection = _connection()
    version = sa.select(scenario_metadata.c.id).where(
        scenario_metadata.c.name == "winter_confession",
        scenario_metadata.c.version == 1,
    )
    connection.execute(sa.delete(scenario_events).where(scenario_events.c.scenario_id.in_(version)))
    connection.execute(sa.delete(scenario_metadata).where(scenario_metadata.c.id.in_(version)))

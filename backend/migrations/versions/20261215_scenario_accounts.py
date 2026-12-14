"""Add scenario versions, events and accounts while retaining demo sessions."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "20261215_scenario_accounts"
down_revision = "20261214_game_sessions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    schema = "game" if op.get_context().dialect.name == "postgresql" else None
    prefix = f"{schema}." if schema else ""
    op.create_table(
        "accounts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("email", sa.Text(), nullable=False, unique=True),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True) if schema else sa.Text(), nullable=False),
        sa.CheckConstraint("email = lower(trim(email)) AND email <> ''", name="ck_accounts_email"),
        schema=schema,
    )
    op.create_table(
        "scenario_metadata",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="draft"),
        sa.UniqueConstraint("name", "version", name="uq_scenario_metadata_name_version"),
        sa.CheckConstraint("version > 0", name="ck_scenario_metadata_version"),
        sa.CheckConstraint("start_date <= end_date", name="ck_scenario_metadata_dates"),
        sa.CheckConstraint("status IN ('draft', 'published')", name="ck_scenario_metadata_status"),
        schema=schema,
    )
    op.create_table(
        "scenario_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "scenario_id", sa.Uuid(), sa.ForeignKey(f"{prefix}scenario_metadata.id"), nullable=False
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("game_date", sa.Date(), nullable=False),
        sa.Column("event_order", sa.Integer(), nullable=False),
        sa.Column("required_event_id", sa.Uuid(), sa.ForeignKey(f"{prefix}scenario_events.id")),
        sa.Column("required_choice_name", sa.Text()),
        sa.Column("content", JSONB() if schema else sa.JSON(), nullable=False),
        sa.UniqueConstraint("scenario_id", "name", name="uq_scenario_events_name"),
        sa.UniqueConstraint(
            "scenario_id", "game_date", "event_order", name="uq_scenario_events_order"
        ),
        sa.CheckConstraint("event_order > 0", name="ck_scenario_events_order"),
        sa.CheckConstraint(
            "(required_event_id IS NULL) = (required_choice_name IS NULL)",
            name="ck_scenario_events_condition",
        ),
        schema=schema,
    )
    with op.batch_alter_table("visual_novel_sessions", schema=schema) as batch:
        batch.add_column(sa.Column("account_id", sa.Uuid()))
        batch.add_column(sa.Column("scenario_id", sa.Uuid()))
        batch.create_foreign_key("fk_sessions_account", "accounts", ["account_id"], ["id"], referent_schema=schema)
        batch.create_foreign_key("fk_sessions_scenario", "scenario_metadata", ["scenario_id"], ["id"], referent_schema=schema)


def downgrade() -> None:
    schema = "game" if op.get_context().dialect.name == "postgresql" else None
    with op.batch_alter_table("visual_novel_sessions", schema=schema) as batch:
        batch.drop_constraint("fk_sessions_scenario", type_="foreignkey")
        batch.drop_constraint("fk_sessions_account", type_="foreignkey")
        batch.drop_column("scenario_id")
        batch.drop_column("account_id")
    op.drop_table("scenario_events", schema=schema)
    op.drop_table("scenario_metadata", schema=schema)
    op.drop_table("accounts", schema=schema)

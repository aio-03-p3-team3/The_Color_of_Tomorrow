"""Relational schema shared by the session services and Alembic metadata."""

from datetime import UTC, datetime

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Dialect


class UTCDateTime(sa.TypeDecorator[datetime]):
    """Use TIMESTAMPTZ on PostgreSQL and offset-aware ISO timestamps on SQLite."""

    impl = sa.DateTime(timezone=True)
    cache_ok = True

    def load_dialect_impl(self, dialect: Dialect) -> sa.types.TypeEngine:
        """Select the database representation."""
        return dialect.type_descriptor(sa.Text() if dialect.name == "sqlite" else self.impl)

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | str | None:
        """Serialize timestamps in UTC."""
        if value is None:
            return None
        utc = value.astimezone(UTC)
        return utc.isoformat() if dialect.name == "sqlite" else utc

    def process_result_value(
        self, value: datetime | str | None, _dialect: Dialect
    ) -> datetime | None:
        """Read both representations as UTC datetimes."""
        return datetime.fromisoformat(value) if isinstance(value, str) else value


metadata = sa.MetaData(schema="game")
json_document = sa.JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql")

accounts = sa.Table(
    "accounts",
    metadata,
    sa.Column("id", sa.Uuid, primary_key=True),
    sa.Column("email", sa.Text, nullable=False, unique=True),
    sa.Column("password_hash", sa.Text, nullable=False),
    sa.Column("created_at", UTCDateTime(), nullable=False),
    sa.CheckConstraint("email = lower(trim(email)) AND email <> ''", name="ck_accounts_email"),
)
scenario_metadata = sa.Table(
    "scenario_metadata",
    metadata,
    sa.Column("id", sa.Uuid, primary_key=True),
    sa.Column("name", sa.Text, nullable=False),
    sa.Column("version", sa.Integer, nullable=False),
    sa.Column("title", sa.Text, nullable=False),
    sa.Column("start_date", sa.Date, nullable=False),
    sa.Column("end_date", sa.Date, nullable=False),
    sa.Column("status", sa.Text, nullable=False, server_default="draft"),
    sa.UniqueConstraint("name", "version", name="uq_scenario_metadata_name_version"),
    sa.CheckConstraint("version > 0", name="ck_scenario_metadata_version"),
    sa.CheckConstraint("start_date <= end_date", name="ck_scenario_metadata_dates"),
    sa.CheckConstraint("status IN ('draft', 'published')", name="ck_scenario_metadata_status"),
)
scenario_events = sa.Table(
    "scenario_events",
    metadata,
    sa.Column("id", sa.Uuid, primary_key=True),
    sa.Column("scenario_id", sa.Uuid, sa.ForeignKey("scenario_metadata.id"), nullable=False),
    sa.Column("name", sa.Text, nullable=False),
    sa.Column("game_date", sa.Date, nullable=False),
    sa.Column("event_order", sa.Integer, nullable=False),
    sa.Column("required_event_id", sa.Uuid, sa.ForeignKey("scenario_events.id")),
    sa.Column("required_choice_name", sa.Text),
    sa.Column("content", json_document, nullable=False),
    sa.UniqueConstraint("scenario_id", "name", name="uq_scenario_events_name"),
    sa.UniqueConstraint("scenario_id", "game_date", "event_order", name="uq_scenario_events_order"),
    sa.CheckConstraint("event_order > 0", name="ck_scenario_events_order"),
    sa.CheckConstraint(
        "(required_event_id IS NULL) = (required_choice_name IS NULL)",
        name="ck_scenario_events_condition",
    ),
)
game_sessions = sa.Table(
    "visual_novel_sessions",
    metadata,
    sa.Column("id", sa.Uuid, primary_key=True),
    sa.Column("client_request_id", sa.Uuid, nullable=False),
    sa.Column("revision", sa.Integer, nullable=False),
    sa.Column("state", sa.JSON, nullable=False),
    sa.Column("account_id", sa.Uuid, sa.ForeignKey("accounts.id", name="fk_sessions_account")),
    sa.Column(
        "scenario_id", sa.Uuid, sa.ForeignKey("scenario_metadata.id", name="fk_sessions_scenario")
    ),
    sa.UniqueConstraint("account_id", "client_request_id", name="uq_sessions_account_request"),
)
sa.Index(
    "uq_sessions_demo_request",
    game_sessions.c.client_request_id,
    unique=True,
    postgresql_where=game_sessions.c.account_id.is_(None),
    sqlite_where=game_sessions.c.account_id.is_(None),
)

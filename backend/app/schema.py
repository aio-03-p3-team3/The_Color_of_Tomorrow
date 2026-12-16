"""Relational schema shared by the session services and Alembic metadata."""

from datetime import UTC, datetime

import sqlalchemy as sa
from pgvector.sqlalchemy import VECTOR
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
scenario_asset_catalogs = sa.Table(
    "scenario_asset_catalogs",
    metadata,
    sa.Column("scenario_id", sa.Uuid, sa.ForeignKey("scenario_metadata.id"), primary_key=True),
    sa.Column("catalog", json_document, nullable=False),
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
    sa.Column("state", json_document, nullable=False),
    sa.Column("account_id", sa.Uuid, sa.ForeignKey("accounts.id", name="fk_sessions_account")),
    sa.Column(
        "scenario_id", sa.Uuid, sa.ForeignKey("scenario_metadata.id", name="fk_sessions_scenario")
    ),
    sa.Column("updated_at", UTCDateTime()),
    sa.Column("player_name", sa.String(12)),
    # Names the player gave things in the story, such as the app (key → name).
    sa.Column("given_names", json_document),
    sa.Index("ix_sessions_account_updated", "account_id", "updated_at"),
    sa.UniqueConstraint("account_id", "client_request_id", name="uq_sessions_account_request"),
)
generated_scene_work = sa.Table(
    "generated_scene_work",
    metadata,
    sa.Column("id", sa.Uuid, primary_key=True),
    sa.Column("payload", json_document, nullable=False),
)
# AutoHealing incidents (app/recovery.py): one row per retry, recovery, interlude or escalation.
recovery_events = sa.Table(
    "recovery_events",
    metadata,
    sa.Column("id", sa.Uuid, primary_key=True),
    sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("session_id", sa.Uuid, nullable=True),
    sa.Column("scope", sa.String(16), nullable=False),
    sa.Column("category", sa.String(32), nullable=False),
    sa.Column("outcome", sa.String(16), nullable=False),
    sa.Column("attempts", sa.Integer, nullable=False),
    sa.Column("detail", sa.String(500), nullable=False),
)
sa.Index("ix_recovery_events_occurred_at", recovery_events.c.occurred_at)
guard_events = sa.Table(
    "guard_events",
    metadata,
    sa.Column("id", sa.Uuid, primary_key=True),
    sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("session_id", sa.Uuid, nullable=True),
    sa.Column("rule", sa.String(32), nullable=False),
    sa.Column("excerpt", sa.String(80), nullable=False),
)
sa.Index("ix_guard_events_occurred_at", guard_events.c.occurred_at)
sa.Index(
    "uq_sessions_demo_request",
    game_sessions.c.client_request_id,
    unique=True,
    postgresql_where=game_sessions.c.account_id.is_(None),
    sqlite_where=game_sessions.c.account_id.is_(None),
)

scene_runs = sa.Table(
    "scene_runs",
    metadata,
    sa.Column("id", sa.Uuid, primary_key=True),
    sa.Column("session_id", sa.Uuid, sa.ForeignKey("visual_novel_sessions.id"), nullable=False),
    sa.Column("scenario_event_id", sa.Uuid, sa.ForeignKey("scenario_events.id"), nullable=False),
    sa.Column("background_name", sa.Text),
    sa.Column("bgm_name", sa.Text),
    sa.UniqueConstraint("session_id", "id", name="uq_scene_runs_session_id"),
    sa.UniqueConstraint("session_id", "scenario_event_id", name="uq_scene_runs_event"),
)

game_events = sa.Table(
    "game_events",
    metadata,
    sa.Column("id", sa.Uuid, primary_key=True),
    sa.Column("session_id", sa.Uuid, sa.ForeignKey("visual_novel_sessions.id"), nullable=False),
    sa.Column("scene_run_id", sa.Uuid, nullable=False),
    sa.Column("sequence", sa.Integer, nullable=False),
    sa.Column("type", sa.Text, nullable=False),
    sa.Column("payload", json_document, nullable=False),
    sa.Column("decision_event_id", sa.Uuid),
    sa.Column("reported_event_id", sa.Uuid),
    sa.UniqueConstraint("session_id", "id", name="uq_game_events_session_id"),
    sa.UniqueConstraint("session_id", "sequence", name="uq_game_events_sequence"),
    sa.UniqueConstraint("decision_event_id", name="uq_game_events_decision"),
    sa.ForeignKeyConstraint(
        ["session_id", "scene_run_id"],
        ["scene_runs.session_id", "scene_runs.id"],
        name="fk_game_events_scene_run",
    ),
    sa.ForeignKeyConstraint(
        ["session_id", "decision_event_id"],
        ["game_events.session_id", "game_events.id"],
        name="fk_game_events_decision",
    ),
    sa.ForeignKeyConstraint(
        ["session_id", "reported_event_id"],
        ["game_events.session_id", "game_events.id"],
        name="fk_game_events_report",
    ),
    sa.CheckConstraint("sequence > 0", name="ck_game_events_sequence"),
    sa.CheckConstraint(
        "(type = 'choice_confirmed') = (decision_event_id IS NOT NULL)",
        name="ck_game_events_decision",
    ),
    sa.CheckConstraint(
        "reported_event_id IS NULL OR type = 'story_event'", name="ck_game_events_report"
    ),
)

character_states = sa.Table(
    "character_states",
    metadata,
    sa.Column("id", sa.Uuid, primary_key=True),
    sa.Column("session_id", sa.Uuid, sa.ForeignKey("visual_novel_sessions.id"), nullable=False),
    sa.Column("name", sa.Text, nullable=False),
    sa.Column("emotion_kind", sa.Text, nullable=False, server_default="neutral"),
    sa.Column("emotion_intensity", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("trigger_event_id", sa.Uuid),
    sa.Column("hidden_affection", sa.Numeric),
    sa.UniqueConstraint("session_id", "id", name="uq_character_states_session_id"),
    sa.UniqueConstraint("session_id", "name", name="uq_character_states_name"),
    sa.ForeignKeyConstraint(
        ["session_id", "trigger_event_id"],
        ["game_events.session_id", "game_events.id"],
        name="fk_character_states_trigger",
    ),
    sa.CheckConstraint(
        "(emotion_kind = 'neutral' AND emotion_intensity = 0) OR "
        "(emotion_kind <> 'neutral' AND emotion_intensity BETWEEN 1 AND 3)",
        name="ck_character_states_emotion",
    ),
)

event_observers = sa.Table(
    "event_observers",
    metadata,
    sa.Column("id", sa.Uuid, primary_key=True),
    sa.Column("session_id", sa.Uuid, sa.ForeignKey("visual_novel_sessions.id"), nullable=False),
    sa.Column("event_id", sa.Uuid, nullable=False),
    sa.Column("character_state_id", sa.Uuid, nullable=False),
    sa.Column("observation_type", sa.Text, nullable=False),
    sa.UniqueConstraint(
        "session_id", "event_id", "character_state_id", name="uq_event_observers_observation"
    ),
    sa.ForeignKeyConstraint(
        ["session_id", "event_id"],
        ["game_events.session_id", "game_events.id"],
        name="fk_event_observers_event",
    ),
    sa.ForeignKeyConstraint(
        ["session_id", "character_state_id"],
        ["character_states.session_id", "character_states.id"],
        name="fk_event_observers_character",
    ),
    sa.CheckConstraint(
        "observation_type IN ('experienced', 'witnessed', 'told')",
        name="ck_event_observers_type",
    ),
)

character_memories = sa.Table(
    "character_memories",
    metadata,
    sa.Column("id", sa.Uuid, primary_key=True),
    sa.Column(
        "observer_id", sa.Uuid, sa.ForeignKey("event_observers.id"), nullable=False, unique=True
    ),
    sa.Column("known_fact", sa.Text, nullable=False),
    sa.Column("interpretation", sa.Text),
    sa.Column("emotion_at_event", json_document),
    sa.Column("importance", sa.Numeric),
    sa.CheckConstraint("importance BETWEEN 0 AND 1", name="ck_character_memories_importance"),
)

memory_embeddings = sa.Table(
    "memory_embeddings",
    metadata,
    sa.Column("id", sa.Uuid, primary_key=True),
    sa.Column(
        "memory_id",
        sa.Uuid,
        sa.ForeignKey("character_memories.id", ondelete="CASCADE"),
        nullable=False,
    ),
    sa.Column("model", sa.Text, nullable=False),
    sa.Column("dimensions", sa.Integer, nullable=False),
    sa.Column("embedding", VECTOR().with_variant(sa.JSON(), "sqlite"), nullable=False),
    sa.UniqueConstraint("memory_id", "model", name="uq_memory_embeddings_model"),
)

save_snapshots = sa.Table(
    "save_snapshots",
    metadata,
    sa.Column("id", sa.Uuid, primary_key=True),
    sa.Column("session_id", sa.Uuid, sa.ForeignKey("visual_novel_sessions.id"), nullable=False),
    sa.Column("scenario_id", sa.Uuid, sa.ForeignKey("scenario_metadata.id"), nullable=False),
    sa.Column("source_revision", sa.Integer, nullable=False),
    sa.Column("saved_at", UTCDateTime(), nullable=False),
    sa.Column("payload", json_document, nullable=False),
    sa.CheckConstraint("source_revision >= 0", name="ck_save_snapshots_revision"),
    sa.Index("ix_save_snapshots_session", "session_id"),
)

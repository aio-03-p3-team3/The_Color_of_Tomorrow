"""Add durable scene execution, event history, character state and memory."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "20261218_story_history"
down_revision = "20261218_state_jsonb"
branch_labels = None
depends_on = None


def upgrade() -> None:
    schema = "game" if op.get_context().dialect.name == "postgresql" else None
    prefix = f"{schema}." if schema else ""
    json_document = JSONB() if schema else sa.JSON()
    op.create_table(
        "scene_runs",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("session_id", sa.Uuid, sa.ForeignKey(f"{prefix}visual_novel_sessions.id"), nullable=False),
        sa.Column("scenario_event_id", sa.Uuid, sa.ForeignKey(f"{prefix}scenario_events.id"), nullable=False),
        sa.Column("background_name", sa.Text),
        sa.Column("bgm_name", sa.Text),
        sa.UniqueConstraint("session_id", "id", name="uq_scene_runs_session_id"),
        sa.UniqueConstraint("session_id", "scenario_event_id", name="uq_scene_runs_event"),
        schema=schema,
    )

    op.create_table(
        "game_events",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("session_id", sa.Uuid, sa.ForeignKey(f"{prefix}visual_novel_sessions.id"), nullable=False),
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
            ["session_id", "scene_run_id"], [f"{prefix}scene_runs.session_id", f"{prefix}scene_runs.id"],
            name="fk_game_events_scene_run",
        ),
        sa.ForeignKeyConstraint(
            ["session_id", "decision_event_id"], [f"{prefix}game_events.session_id", f"{prefix}game_events.id"],
            name="fk_game_events_decision",
        ),
        sa.ForeignKeyConstraint(
            ["session_id", "reported_event_id"], [f"{prefix}game_events.session_id", f"{prefix}game_events.id"],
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
        schema=schema,
    )

    op.create_table(
        "character_states",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("session_id", sa.Uuid, sa.ForeignKey(f"{prefix}visual_novel_sessions.id"), nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("emotion_kind", sa.Text, nullable=False, server_default="neutral"),
        sa.Column("emotion_intensity", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("trigger_event_id", sa.Uuid),
        sa.Column("hidden_affection", sa.Numeric),
        sa.UniqueConstraint("session_id", "id", name="uq_character_states_session_id"),
        sa.UniqueConstraint("session_id", "name", name="uq_character_states_name"),
        sa.ForeignKeyConstraint(
            ["session_id", "trigger_event_id"], [f"{prefix}game_events.session_id", f"{prefix}game_events.id"],
            name="fk_character_states_trigger",
        ),
        sa.CheckConstraint(
            "(emotion_kind = 'neutral' AND emotion_intensity = 0) OR "
            "(emotion_kind <> 'neutral' AND emotion_intensity BETWEEN 1 AND 3)",
            name="ck_character_states_emotion",
        ),
        schema=schema,
    )

    op.create_table(
        "event_observers",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("session_id", sa.Uuid, sa.ForeignKey(f"{prefix}visual_novel_sessions.id"), nullable=False),
        sa.Column("event_id", sa.Uuid, nullable=False),
        sa.Column("character_state_id", sa.Uuid, nullable=False),
        sa.Column("observation_type", sa.Text, nullable=False),
        sa.UniqueConstraint("session_id", "event_id", "character_state_id", name="uq_event_observers_observation"),
        sa.ForeignKeyConstraint(
            ["session_id", "event_id"], [f"{prefix}game_events.session_id", f"{prefix}game_events.id"],
            name="fk_event_observers_event",
        ),
        sa.ForeignKeyConstraint(
            ["session_id", "character_state_id"], [f"{prefix}character_states.session_id", f"{prefix}character_states.id"],
            name="fk_event_observers_character",
        ),
        sa.CheckConstraint(
            "observation_type IN ('experienced', 'witnessed', 'told')",
            name="ck_event_observers_type",
        ),
        schema=schema,
    )

    op.create_table(
        "character_memories",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("observer_id", sa.Uuid, sa.ForeignKey(f"{prefix}event_observers.id"), nullable=False, unique=True),
        sa.Column("known_fact", sa.Text, nullable=False),
        sa.Column("interpretation", sa.Text),
        sa.Column("emotion_at_event", json_document),
        sa.Column("importance", sa.Numeric),
        sa.CheckConstraint("importance BETWEEN 0 AND 1", name="ck_character_memories_importance"),
        schema=schema,
    )


def downgrade() -> None:
    schema = "game" if op.get_context().dialect.name == "postgresql" else None
    if schema:
        op.execute(
            "UPDATE game.visual_novel_sessions "
            "SET state = state - 'scene_run_id' - 'current_event_id' WHERE scenario_id IS NOT NULL"
        )
    else:
        op.execute(
            "UPDATE visual_novel_sessions "
            "SET state = json_remove(state, '$.scene_run_id', '$.current_event_id') "
            "WHERE scenario_id IS NOT NULL"
        )
    for table in ("character_memories", "event_observers", "character_states", "game_events", "scene_runs"):
        op.drop_table(table, schema=schema)

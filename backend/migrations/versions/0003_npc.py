"""NPC state, chronological memory, reflection, and daily plans."""

from alembic import op
from sqlalchemy import DDL

revision = "0003"
down_revision = "0002"


def upgrade() -> None:
    op.execute(DDL("""
CREATE TABLE game.npc_states (
    session_id uuid NOT NULL,
    npc_actor_id uuid NOT NULL,
    emotion jsonb NOT NULL DEFAULT '{}',
    version bigint NOT NULL DEFAULT 1 CHECK (version > 0),
    PRIMARY KEY (session_id, npc_actor_id),
    FOREIGN KEY (session_id, npc_actor_id) REFERENCES game.session_actors(session_id, id)
);
CREATE TABLE game.npc_memories (
    session_id uuid NOT NULL,
    npc_actor_id uuid NOT NULL,
    seq bigint NOT NULL CHECK (seq > 0),
    kind text NOT NULL CHECK (kind IN ('observation','reflection','plan')),
    statement_kind text NOT NULL CHECK (statement_kind IN ('fact','reported_claim','interpretation','intention')),
    content text NOT NULL CHECK (length(trim(content)) > 0),
    importance smallint NOT NULL CHECK (importance >= 0),
    observed_at timestamp NOT NULL,
    source_item_id uuid,
    from_seq bigint,
    through_seq bigint,
    dedupe_key text NOT NULL,
    PRIMARY KEY (session_id, npc_actor_id, seq),
    UNIQUE (session_id, npc_actor_id, dedupe_key),
    FOREIGN KEY (session_id, npc_actor_id) REFERENCES game.npc_states(session_id, npc_actor_id),
    FOREIGN KEY (session_id, source_item_id) REFERENCES game.conversation_items(session_id, id),
    CONSTRAINT memory_range CHECK (
        (kind = 'reflection' AND from_seq IS NOT NULL AND through_seq IS NOT NULL
            AND from_seq >= 0 AND from_seq < through_seq AND through_seq < seq)
        OR (kind <> 'reflection' AND from_seq IS NULL AND through_seq IS NULL))
);
CREATE INDEX npc_reflections_latest ON game.npc_memories (session_id, npc_actor_id, seq DESC)
    WHERE kind = 'reflection';
CREATE TABLE game.npc_memory_sources (
    session_id uuid NOT NULL,
    npc_actor_id uuid NOT NULL,
    memory_seq bigint NOT NULL,
    source_seq bigint NOT NULL CHECK (source_seq < memory_seq),
    PRIMARY KEY (session_id, npc_actor_id, memory_seq, source_seq),
    FOREIGN KEY (session_id, npc_actor_id, memory_seq)
        REFERENCES game.npc_memories(session_id, npc_actor_id, seq),
    FOREIGN KEY (session_id, npc_actor_id, source_seq)
        REFERENCES game.npc_memories(session_id, npc_actor_id, seq)
);
CREATE TABLE game.npc_relationships (
    session_id uuid NOT NULL,
    npc_actor_id uuid NOT NULL,
    target_actor_id uuid NOT NULL CHECK (target_actor_id <> npc_actor_id),
    trust text NOT NULL,
    closeness text NOT NULL,
    intent text NOT NULL,
    unresolved_issues jsonb NOT NULL DEFAULT '[]',
    basis_memory_seq bigint,
    PRIMARY KEY (session_id, npc_actor_id, target_actor_id),
    FOREIGN KEY (session_id, npc_actor_id) REFERENCES game.npc_states(session_id, npc_actor_id),
    FOREIGN KEY (session_id, target_actor_id) REFERENCES game.session_actors(session_id, id),
    FOREIGN KEY (session_id, npc_actor_id, basis_memory_seq)
        REFERENCES game.npc_memories(session_id, npc_actor_id, seq)
);
CREATE TABLE game.npc_goals (
    id uuid PRIMARY KEY,
    session_id uuid NOT NULL,
    npc_actor_id uuid NOT NULL,
    kind text NOT NULL CHECK (kind IN ('personal','relationship')),
    target_actor_id uuid,
    description text NOT NULL,
    status text NOT NULL CHECK (status IN ('active','on_hold','completed','abandoned')),
    basis_memory_seq bigint,
    CHECK ((kind = 'relationship') = (target_actor_id IS NOT NULL)),
    CHECK (target_actor_id <> npc_actor_id),
    FOREIGN KEY (session_id, npc_actor_id) REFERENCES game.npc_states(session_id, npc_actor_id),
    FOREIGN KEY (session_id, target_actor_id) REFERENCES game.session_actors(session_id, id),
    FOREIGN KEY (session_id, npc_actor_id, basis_memory_seq)
        REFERENCES game.npc_memories(session_id, npc_actor_id, seq)
);
CREATE TABLE game.npc_daily_scenarios (
    id uuid PRIMARY KEY,
    session_id uuid NOT NULL,
    npc_actor_id uuid NOT NULL,
    game_date date NOT NULL,
    scenario jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (session_id, npc_actor_id, game_date),
    UNIQUE (session_id, npc_actor_id, game_date, id),
    FOREIGN KEY (session_id, npc_actor_id) REFERENCES game.npc_states(session_id, npc_actor_id),
    FOREIGN KEY (session_id, game_date) REFERENCES game.game_days(session_id, game_date)
);
CREATE TABLE game.npc_day_plans (
    id uuid PRIMARY KEY,
    session_id uuid NOT NULL,
    npc_actor_id uuid NOT NULL,
    game_date date NOT NULL,
    scenario_id uuid,
    version integer NOT NULL CHECK (version > 0),
    basis_state_version bigint NOT NULL CHECK (basis_state_version > 0),
    effective_from_game timestamp NOT NULL,
    is_current boolean NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (session_id, id),
    UNIQUE (session_id, npc_actor_id, game_date, version),
    FOREIGN KEY (session_id, npc_actor_id) REFERENCES game.npc_states(session_id, npc_actor_id),
    FOREIGN KEY (session_id, game_date) REFERENCES game.game_days(session_id, game_date),
    FOREIGN KEY (session_id, npc_actor_id, game_date, scenario_id)
        REFERENCES game.npc_daily_scenarios(session_id, npc_actor_id, game_date, id)
);
CREATE UNIQUE INDEX npc_day_plans_current ON game.npc_day_plans (session_id, npc_actor_id, game_date)
    WHERE is_current;
CREATE TABLE game.npc_plan_slots (
    session_id uuid NOT NULL,
    plan_id uuid NOT NULL,
    hour smallint NOT NULL CHECK (hour BETWEEN 0 AND 23),
    activity text NOT NULL,
    contact_mode text NOT NULL CHECK (contact_mode IN ('normal','brief','defer')),
    can_meet boolean NOT NULL,
    intent jsonb,
    PRIMARY KEY (session_id, plan_id, hour),
    FOREIGN KEY (session_id, plan_id) REFERENCES game.npc_day_plans(session_id, id)
);
    """))


def downgrade() -> None:
    op.execute(DDL("""
DROP TABLE game.npc_plan_slots, game.npc_day_plans, game.npc_daily_scenarios;
DROP TABLE game.npc_goals, game.npc_relationships, game.npc_memory_sources, game.npc_memories, game.npc_states;
    """))

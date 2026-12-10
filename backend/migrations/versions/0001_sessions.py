"""Sessions, characters, time, conversations, and durable integration jobs."""

from alembic import op
from sqlalchemy import DDL

revision = "0001"
down_revision = None


def upgrade() -> None:
    op.execute(DDL("""
CREATE TABLE game.character_definitions (
    id uuid PRIMARY KEY,
    code text NOT NULL UNIQUE,
    display_name text NOT NULL,
    avatar_url text,
    profile_background_url text,
    profile_music_title text,
    profile_music_artist text,
    profile_music_url text,
    public_preferences text[] NOT NULL DEFAULT '{}',
    identity jsonb NOT NULL,
    base_routine jsonb NOT NULL,
    CONSTRAINT character_music_pair CHECK (
        (profile_music_title IS NULL) = (profile_music_artist IS NULL)
        AND (profile_music_url IS NULL OR profile_music_title IS NOT NULL))
);
INSERT INTO game.character_definitions (id, code, display_name, public_preferences, identity, base_routine)
VALUES (
    '346be788-8af4-4d4e-8bf1-fecd143f69c9', 'romance', '서윤', ARRAY['산책', '조용한 곳'],
    '{"role":"romance","share_date":true,"traits":["차분함","관찰력이 좋음"]}',
    '{"busy_hours":[9,10,11,13,14,15,16,17],"sleep_from":23,"wake_at":7}'
), (
    '5e8da149-e7fb-4a36-9ff3-8a18ce7f1cc5', 'friend', '지우', ARRAY['카페', '귤'],
    '{"role":"friend","traits":["솔직함","다정함"]}',
    '{"busy_hours":[10,11,12,14,15,16],"sleep_from":23,"wake_at":8}'
);
CREATE TABLE game.game_sessions (
    id uuid PRIMARY KEY,
    client_request_id uuid NOT NULL UNIQUE,
    current_game_date date NOT NULL,
    game_time timestamp NOT NULL,
    phase text NOT NULL,
    active_event_id uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT session_phase CHECK (
        phase IN ('preparing','playing','event','ending_day','day_ready','ending','finished'))
);
CREATE TABLE game.game_days (
    session_id uuid NOT NULL REFERENCES game.game_sessions(id),
    game_date date NOT NULL,
    status text NOT NULL CHECK (status IN ('preparing','ready','playing','closed')),
    end_status text CHECK (end_status IN ('processing','waiting_for_event','next_day_ready','ending_ready')),
    blocking_event_id uuid,
    next_date date,
    PRIMARY KEY (session_id, game_date),
    FOREIGN KEY (session_id, next_date) REFERENCES game.game_days(session_id, game_date),
    CONSTRAINT day_end_shape CHECK (
        (blocking_event_id IS NOT NULL) = coalesce(end_status = 'waiting_for_event', false)
        AND (next_date IS NOT NULL) = coalesce(end_status = 'next_day_ready', false))
);
ALTER TABLE game.game_sessions ADD CONSTRAINT session_current_day_fk
    FOREIGN KEY (id, current_game_date) REFERENCES game.game_days(session_id, game_date)
    DEFERRABLE INITIALLY DEFERRED;

CREATE TABLE game.session_actors (
    id uuid PRIMARY KEY,
    session_id uuid NOT NULL REFERENCES game.game_sessions(id),
    kind text NOT NULL,
    definition_id uuid REFERENCES game.character_definitions(id),
    display_name text NOT NULL,
    avatar_url text,
    profile_background_url text,
    profile_music_title text,
    profile_music_artist text,
    profile_music_url text,
    public_preferences text[] NOT NULL DEFAULT '{}',
    identity jsonb,
    base_routine jsonb,
    UNIQUE (session_id, id),
    UNIQUE (session_id, definition_id),
    CONSTRAINT actor_kind CHECK (
        (kind = 'npc' AND definition_id IS NOT NULL AND identity IS NOT NULL AND base_routine IS NOT NULL)
        OR (kind = 'player' AND definition_id IS NULL AND identity IS NULL AND base_routine IS NULL)),
    CONSTRAINT actor_music_pair CHECK (
        (profile_music_title IS NULL) = (profile_music_artist IS NULL)
        AND (profile_music_url IS NULL OR profile_music_title IS NOT NULL))
);
CREATE UNIQUE INDEX actors_one_player ON game.session_actors (session_id) WHERE kind = 'player';

CREATE TABLE game.chat_windows (
    id uuid PRIMARY KEY,
    session_id uuid NOT NULL,
    game_date date NOT NULL,
    start_hour smallint NOT NULL CHECK (start_hour BETWEEN 0 AND 23),
    opened_at timestamptz,
    closes_at timestamptz,
    status text NOT NULL,
    UNIQUE (session_id, id),
    UNIQUE (session_id, game_date, start_hour),
    FOREIGN KEY (session_id, game_date) REFERENCES game.game_days(session_id, game_date),
    CONSTRAINT chat_window_status CHECK (
        (status = 'scheduled' AND opened_at IS NULL AND closes_at IS NULL)
        OR (status IN ('open','closed') AND opened_at IS NOT NULL AND closes_at IS NOT NULL
            AND closes_at = opened_at + interval '1 hour'))
);
CREATE UNIQUE INDEX chat_windows_one_open ON game.chat_windows (session_id) WHERE status = 'open';

CREATE TABLE game.conversations (
    id uuid PRIMARY KEY,
    session_id uuid NOT NULL,
    npc_actor_id uuid NOT NULL,
    last_read_seq bigint,
    UNIQUE (session_id, id),
    UNIQUE (session_id, npc_actor_id),
    FOREIGN KEY (session_id, npc_actor_id) REFERENCES game.session_actors(session_id, id)
);

CREATE TABLE integration.game_jobs (
    id uuid PRIMARY KEY,
    session_id uuid NOT NULL REFERENCES game.game_sessions(id),
    kind text NOT NULL,
    dedupe_key text NOT NULL,
    payload jsonb NOT NULL,
    status text NOT NULL DEFAULT 'queued',
    attempt_count integer NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    run_after timestamptz,
    lease_until timestamptz,
    lease_token uuid,
    last_error_code text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (session_id, kind, dedupe_key),
    CONSTRAINT job_status CHECK (status IN ('queued','waiting','running','succeeded','failed')
        AND (status <> 'queued' OR run_after IS NOT NULL)
        AND (status = 'running') = (lease_until IS NOT NULL AND lease_token IS NOT NULL)
        AND (lease_until IS NULL) = (lease_token IS NULL))
);
CREATE INDEX game_jobs_queued ON integration.game_jobs (run_after, id) WHERE status = 'queued';
CREATE INDEX game_jobs_leases ON integration.game_jobs (lease_until, id) WHERE status = 'running';
    """))


def downgrade() -> None:
    op.execute(DDL("""
DROP TABLE integration.game_jobs;
DROP TABLE game.conversations;
DROP TABLE game.chat_windows;
DROP TABLE game.session_actors;
ALTER TABLE game.game_sessions DROP CONSTRAINT session_current_day_fk;
DROP TABLE game.game_days;
DROP TABLE game.game_sessions;
DROP TABLE game.character_definitions;
    """))

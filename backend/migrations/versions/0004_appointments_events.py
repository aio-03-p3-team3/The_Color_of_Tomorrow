"""Appointment reservations, event progression, and timeline links."""

from alembic import op
from sqlalchemy import DDL

revision = "0004"
down_revision = "0003"


def upgrade() -> None:
    op.execute(DDL("""
CREATE TABLE game.date_venues (
    id uuid PRIMARY KEY,
    code text NOT NULL UNIQUE,
    name text NOT NULL,
    activities text[] NOT NULL DEFAULT '{}',
    is_active boolean NOT NULL DEFAULT true
);
INSERT INTO game.date_venues (id, code, name, activities) VALUES
    ('891e2723-a0e6-4fc0-aa10-2b8b6d457bdf','last_bus_terminal','막차 종점 앞',ARRAY['산책하기']),
    ('e0ce9f1d-668b-4d03-ab87-0c24d415e064','corner_cafe','골목 카페',ARRAY['차 마시기']);
CREATE TABLE game.date_candidates (
    id uuid PRIMARY KEY,
    session_id uuid NOT NULL,
    conversation_id uuid NOT NULL,
    starts_at timestamp NOT NULL CHECK (date_trunc('hour', starts_at) = starts_at),
    place text NOT NULL CHECK (length(trim(place)) BETWEEN 1 AND 200),
    activity text CHECK (length(trim(activity)) BETWEEN 1 AND 200),
    expires_at_game timestamp NOT NULL CHECK (expires_at_game <= starts_at),
    UNIQUE (session_id, conversation_id, id),
    FOREIGN KEY (session_id, conversation_id) REFERENCES game.conversations(session_id, id)
);
CREATE TABLE game.appointment_proposals (
    id uuid PRIMARY KEY,
    session_id uuid NOT NULL,
    conversation_id uuid NOT NULL,
    candidate_id uuid,
    starts_at timestamp NOT NULL CHECK (date_trunc('hour', starts_at) = starts_at),
    place text NOT NULL CHECK (length(trim(place)) BETWEEN 1 AND 200),
    activity text CHECK (length(trim(activity)) BETWEEN 1 AND 200),
    proposed_by text NOT NULL CHECK (proposed_by IN ('player','npc')),
    status text NOT NULL CHECK (status IN ('pending','confirmed','declined','expired','in_progress','completed')),
    expiration_reason text CHECK (expiration_reason IN ('start_time_passed','schedule_conflict')),
    decision text CHECK (decision IN ('accept','decline')),
    decided_at timestamptz,
    client_request_id uuid,
    request_hash bytea,
    UNIQUE (session_id, id),
    UNIQUE (session_id, conversation_id, id),
    UNIQUE (session_id, id, starts_at),
    CHECK ((status = 'expired') = (expiration_reason IS NOT NULL)),
    CHECK ((decision IS NULL) = (decided_at IS NULL)),
    CHECK ((client_request_id IS NULL) = (request_hash IS NULL)),
    FOREIGN KEY (session_id, conversation_id) REFERENCES game.conversations(session_id, id),
    FOREIGN KEY (session_id, conversation_id, candidate_id)
        REFERENCES game.date_candidates(session_id, conversation_id, id)
);
CREATE UNIQUE INDEX proposals_one_pending ON game.appointment_proposals (session_id, conversation_id)
    WHERE status = 'pending';
CREATE UNIQUE INDEX proposals_request_id ON game.appointment_proposals (session_id, client_request_id)
    WHERE client_request_id IS NOT NULL;
CREATE INDEX proposals_calendar ON game.appointment_proposals (session_id, starts_at, id);
CREATE TABLE game.appointment_reservations (
    session_id uuid NOT NULL,
    actor_id uuid NOT NULL,
    starts_at timestamp NOT NULL,
    proposal_id uuid NOT NULL,
    PRIMARY KEY (session_id, actor_id, starts_at),
    FOREIGN KEY (session_id, actor_id) REFERENCES game.session_actors(session_id, id),
    FOREIGN KEY (session_id, proposal_id, starts_at)
        REFERENCES game.appointment_proposals(session_id, id, starts_at)
);
CREATE INDEX reservations_proposal ON game.appointment_reservations (session_id, proposal_id);

CREATE TABLE game.story_events (
    id uuid PRIMARY KEY,
    session_id uuid NOT NULL REFERENCES game.game_sessions(id),
    kind text NOT NULL CHECK (kind IN ('appointment','story','ending')),
    title text NOT NULL,
    occurs_at timestamp NOT NULL,
    place text,
    event_order bigint NOT NULL CHECK (event_order > 0),
    status text NOT NULL CHECK (status IN ('scheduled','awaiting_choice','resolved','completed')),
    presentation text NOT NULL CHECK (presentation IN ('messenger','scene')),
    requires_player_interaction boolean NOT NULL,
    conversation_id uuid,
    proposal_id uuid,
    current_scene_no integer,
    result_scene_no integer,
    outcome_code text,
    UNIQUE (session_id, id),
    UNIQUE (session_id, conversation_id, id),
    UNIQUE (session_id, event_order),
    UNIQUE (session_id, proposal_id),
    CHECK (presentation <> 'messenger' OR conversation_id IS NOT NULL),
    CHECK ((kind = 'appointment') = (proposal_id IS NOT NULL)),
    CHECK (proposal_id IS NULL OR conversation_id IS NOT NULL),
    CHECK (status <> 'awaiting_choice' OR current_scene_no IS NOT NULL),
    CHECK (status NOT IN ('resolved','completed') OR result_scene_no IS NOT NULL),
    FOREIGN KEY (session_id, conversation_id) REFERENCES game.conversations(session_id, id),
    FOREIGN KEY (session_id, conversation_id, proposal_id)
        REFERENCES game.appointment_proposals(session_id, conversation_id, id)
);
CREATE UNIQUE INDEX one_ending ON game.story_events (session_id) WHERE kind = 'ending';
CREATE INDEX story_events_due ON game.story_events (session_id, status, occurs_at, event_order);
CREATE TABLE game.event_participants (
    session_id uuid NOT NULL,
    event_id uuid NOT NULL,
    actor_id uuid NOT NULL,
    attendance text NOT NULL CHECK (attendance IN ('expected','attended','absent')),
    PRIMARY KEY (session_id, event_id, actor_id),
    FOREIGN KEY (session_id, event_id) REFERENCES game.story_events(session_id, id),
    FOREIGN KEY (session_id, actor_id) REFERENCES game.session_actors(session_id, id)
);
CREATE TABLE game.event_scenes (
    session_id uuid NOT NULL,
    event_id uuid NOT NULL,
    scene_no integer NOT NULL CHECK (scene_no > 0),
    title text NOT NULL,
    narration text NOT NULL,
    dialogue jsonb NOT NULL CHECK (jsonb_typeof(dialogue) = 'array'),
    PRIMARY KEY (session_id, event_id, scene_no),
    FOREIGN KEY (session_id, event_id) REFERENCES game.story_events(session_id, id)
);
CREATE TABLE game.event_choices (
    id uuid PRIMARY KEY,
    session_id uuid NOT NULL,
    event_id uuid NOT NULL,
    scene_no integer NOT NULL,
    display_order smallint NOT NULL CHECK (display_order > 0),
    label text NOT NULL,
    UNIQUE (session_id, event_id, scene_no, id),
    UNIQUE (session_id, event_id, scene_no, display_order),
    FOREIGN KEY (session_id, event_id, scene_no) REFERENCES game.event_scenes(session_id, event_id, scene_no)
);
CREATE TABLE game.event_decisions (
    session_id uuid NOT NULL,
    event_id uuid NOT NULL,
    scene_no integer NOT NULL,
    choice_id uuid NOT NULL,
    submitted_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (session_id, event_id, scene_no),
    FOREIGN KEY (session_id, event_id, scene_no, choice_id)
        REFERENCES game.event_choices(session_id, event_id, scene_no, id)
);

ALTER TABLE game.story_events
    ADD CONSTRAINT story_current_scene_fk FOREIGN KEY (session_id, id, current_scene_no)
        REFERENCES game.event_scenes(session_id, event_id, scene_no),
    ADD CONSTRAINT story_result_scene_fk FOREIGN KEY (session_id, id, result_scene_no)
        REFERENCES game.event_scenes(session_id, event_id, scene_no);
ALTER TABLE game.game_sessions ADD CONSTRAINT session_active_event_fk
    FOREIGN KEY (id, active_event_id) REFERENCES game.story_events(session_id, id);
ALTER TABLE game.game_days ADD CONSTRAINT day_blocking_event_fk
    FOREIGN KEY (session_id, blocking_event_id) REFERENCES game.story_events(session_id, id);
ALTER TABLE game.conversation_items
    ADD COLUMN proposal_id uuid,
    ADD COLUMN event_id uuid,
    ADD CONSTRAINT timeline_proposal_fk FOREIGN KEY (session_id, conversation_id, proposal_id)
        REFERENCES game.appointment_proposals(session_id, conversation_id, id),
    ADD CONSTRAINT timeline_event_fk FOREIGN KEY (session_id, conversation_id, event_id)
        REFERENCES game.story_events(session_id, conversation_id, id),
    DROP CONSTRAINT timeline_shape,
    ADD CONSTRAINT timeline_shape CHECK (
        (
            (kind = 'text' AND sender_actor_id IS NOT NULL AND text IS NOT NULL
                AND proposal_id IS NULL AND event_id IS NULL)
            OR (kind = 'proposal' AND proposal_id IS NOT NULL AND event_id IS NULL
                AND sender_actor_id IS NULL AND text IS NULL)
            OR (kind = 'event' AND event_id IS NOT NULL AND proposal_id IS NULL
                AND sender_actor_id IS NULL AND text IS NULL)
        )
        AND (client_request_id IS NULL) = (request_hash IS NULL)
        AND (received_at IS NULL) = (chat_window_id IS NULL)
        AND (received_at IS NULL) = (client_request_id IS NULL)
        AND (kind = 'text' OR (reply_to_item_id IS NULL AND client_request_id IS NULL)));
ALTER TABLE game.notifications
    ALTER COLUMN conversation_id DROP NOT NULL,
    ADD COLUMN event_id uuid,
    ADD CONSTRAINT notification_event_fk FOREIGN KEY (session_id, event_id)
        REFERENCES game.story_events(session_id, id),
    ADD CONSTRAINT notification_target CHECK ((event_id IS NULL) <> (conversation_id IS NULL));
ALTER TABLE game.npc_memories
    ADD COLUMN source_event_id uuid,
    ADD COLUMN source_proposal_id uuid,
    ADD CONSTRAINT memory_event_fk FOREIGN KEY (session_id, source_event_id)
        REFERENCES game.story_events(session_id, id),
    ADD CONSTRAINT memory_proposal_fk FOREIGN KEY (session_id, source_proposal_id)
        REFERENCES game.appointment_proposals(session_id, id);
    """))


def downgrade() -> None:
    op.execute(DDL("""
ALTER TABLE game.npc_memories DROP COLUMN source_event_id, DROP COLUMN source_proposal_id;
DELETE FROM game.notifications WHERE event_id IS NOT NULL;
ALTER TABLE game.notifications DROP COLUMN event_id, ALTER COLUMN conversation_id SET NOT NULL;
UPDATE game.conversations SET last_read_seq = NULL WHERE EXISTS (
    SELECT 1 FROM game.conversation_items i WHERE i.conversation_id = conversations.id
        AND i.seq = conversations.last_read_seq AND i.kind <> 'text');
DELETE FROM game.conversation_items WHERE kind <> 'text';
ALTER TABLE game.conversation_items DROP CONSTRAINT timeline_shape, DROP COLUMN proposal_id, DROP COLUMN event_id,
    ADD CONSTRAINT timeline_shape CHECK (
        kind = 'text' AND sender_actor_id IS NOT NULL AND text IS NOT NULL
        AND (client_request_id IS NULL) = (request_hash IS NULL)
        AND (received_at IS NULL) = (chat_window_id IS NULL)
        AND (received_at IS NULL) = (client_request_id IS NULL));
ALTER TABLE game.game_days DROP CONSTRAINT day_blocking_event_fk;
ALTER TABLE game.game_sessions DROP CONSTRAINT session_active_event_fk;
DROP TABLE game.event_decisions, game.event_choices, game.event_participants, game.event_scenes, game.story_events;
DROP TABLE game.appointment_reservations, game.appointment_proposals, game.date_candidates, game.date_venues;
    """))

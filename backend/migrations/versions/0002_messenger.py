"""Conversation timeline and home notifications."""

from alembic import op
from sqlalchemy import DDL

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    op.execute(DDL("""
CREATE TABLE game.conversation_items (
    id uuid PRIMARY KEY,
    session_id uuid NOT NULL,
    conversation_id uuid NOT NULL,
    seq bigint NOT NULL CHECK (seq > 0),
    kind text NOT NULL,
    sent_at timestamp NOT NULL,
    sender_actor_id uuid,
    text text,
    chat_window_id uuid,
    received_at timestamptz,
    reply_to_item_id uuid,
    client_request_id uuid,
    request_hash bytea,
    UNIQUE (session_id, id),
    UNIQUE (session_id, conversation_id, seq),
    UNIQUE (session_id, conversation_id, id),
    FOREIGN KEY (session_id, conversation_id) REFERENCES game.conversations(session_id, id),
    FOREIGN KEY (session_id, sender_actor_id) REFERENCES game.session_actors(session_id, id),
    FOREIGN KEY (session_id, chat_window_id) REFERENCES game.chat_windows(session_id, id),
    FOREIGN KEY (session_id, conversation_id, reply_to_item_id)
        REFERENCES game.conversation_items(session_id, conversation_id, id),
    CONSTRAINT timeline_shape CHECK (
        kind = 'text' AND sender_actor_id IS NOT NULL AND text IS NOT NULL
        AND (client_request_id IS NULL) = (request_hash IS NULL)
        AND (received_at IS NULL) = (chat_window_id IS NULL)
        AND (received_at IS NULL) = (client_request_id IS NULL))
);
ALTER TABLE game.conversations ADD CONSTRAINT conversation_read_fk
    FOREIGN KEY (session_id, id, last_read_seq)
        REFERENCES game.conversation_items(session_id, conversation_id, seq);
CREATE UNIQUE INDEX timeline_request_id ON game.conversation_items(session_id, client_request_id)
    WHERE client_request_id IS NOT NULL;
CREATE UNIQUE INDEX timeline_reply ON game.conversation_items(session_id, reply_to_item_id)
    WHERE reply_to_item_id IS NOT NULL;
CREATE INDEX timeline_activity ON game.conversation_items (session_id, conversation_id, sent_at DESC, seq DESC);

CREATE TABLE game.notifications (
    id uuid PRIMARY KEY,
    session_id uuid NOT NULL,
    occurred_at timestamp NOT NULL,
    summary text NOT NULL,
    conversation_id uuid NOT NULL,
    read_at timestamptz,
    dedupe_key text NOT NULL,
    UNIQUE (session_id, dedupe_key),
    FOREIGN KEY (session_id, conversation_id) REFERENCES game.conversations(session_id, id)
);
CREATE INDEX notifications_latest ON game.notifications (session_id, occurred_at DESC, id DESC);
CREATE INDEX notifications_unread ON game.notifications (session_id) WHERE read_at IS NULL;
    """))


def downgrade() -> None:
    op.execute(DDL("""
DROP TABLE game.notifications;
ALTER TABLE game.conversations DROP CONSTRAINT conversation_read_fk;
DROP TABLE game.conversation_items;
    """))

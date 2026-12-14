"""Upgrade SQLite demo saves created before the API used Alembic."""

# ruff: noqa: S101

from pathlib import Path
from uuid import uuid4

from sqlalchemy import make_url

from app.database import game_engine
from app.sessions import SessionStore


def test_unversioned_demo_save_survives_upgrade(tmp_path: Path) -> None:
    """Migrate a pre-Alembic table with an inline request key and resume its old cursor."""
    engine = game_engine(make_url(f"sqlite:///{tmp_path / 'demo.db'}"))
    session_id, request_id = uuid4(), uuid4()
    revision = 9
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE visual_novel_sessions (id CHAR(32) PRIMARY KEY, "
                "client_request_id CHAR(32) NOT NULL UNIQUE, revision INTEGER NOT NULL, "
                "state JSON NOT NULL)"
            )
            connection.exec_driver_sql(
                "INSERT INTO visual_novel_sessions VALUES (?, ?, ?, ?)",
                (
                    session_id.hex,
                    request_id.hex,
                    revision,
                    '{"step":"cafe_reaction","invited_character_id":"heroine_b"}',
                ),
            )
        store = SessionStore(engine)
        saved = store.create(request_id, None, None)
        assert saved.id == session_id
        assert saved.revision == revision
        assert saved.scenario_id is None
        assert saved.scene.id == "cafe_reaction"
        assert saved.scene.lines[0].speaker_id == "heroine_b"
        with engine.connect() as connection:
            assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
            assert not connection.exec_driver_sql("PRAGMA foreign_key_check").all()
    finally:
        engine.dispose()

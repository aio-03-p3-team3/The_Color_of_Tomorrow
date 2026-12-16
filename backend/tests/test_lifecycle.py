"""A clean stop, an unexpected stop and a game continued across a restart are all recorded."""

# ruff: noqa: S101

from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine

from app.database import upgrade_sqlite
from app.lifecycle import ServerLifecycle
from app.recovery import RecoveryLog


def _engine(tmp_path: Path):  # noqa: ANN202
    engine = create_engine(f"sqlite:///{tmp_path / 'game.db'}").execution_options(
        schema_translate_map={"game": None}
    )
    upgrade_sqlite(engine)
    return engine


def test_a_start_without_a_stop_is_an_unexpected_stop(tmp_path: Path) -> None:
    """start, stop, start is clean; start, start (killed in between) is not."""
    engine = _engine(tmp_path)
    first = ServerLifecycle(engine)
    first.start()
    first.stop()
    second = ServerLifecycle(engine)
    second.start()
    assert second.summary().unclean_stops == 0
    third = ServerLifecycle(engine)  # the second process was killed: no stop record
    third.start()
    summary = third.summary()
    assert (summary.starts, summary.clean_stops, summary.unclean_stops) == (3, 1, 1)
    # Server records are not AutoHealing incidents.
    assert RecoveryLog(engine).summary().incidents == 0


def test_a_game_saved_before_the_restart_is_resumed_once(tmp_path: Path) -> None:
    """Only a game last saved before this start counts, and only once."""
    lifecycle = ServerLifecycle(_engine(tmp_path))
    lifecycle.start()
    old, new = uuid4(), uuid4()
    before = datetime.now(UTC) - timedelta(minutes=5)
    lifecycle.resumed(old, before)
    lifecycle.resumed(old, before)
    lifecycle.resumed(new, datetime.now(UTC) + timedelta(seconds=1))
    assert lifecycle.summary().resumed_after_restart == 1

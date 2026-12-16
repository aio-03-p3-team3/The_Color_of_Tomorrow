"""
Server lifecycle for the operations log: starts, clean stops and unexpected stops.

Every player step is committed to the database in one transaction (sessions.move), so a
container that is stopped or killed between steps loses nothing. At most the step being
written at that moment is lost, and the player sends it again. What this module adds is
evidence: a clean stop (SIGTERM through the app's shutdown) is recorded, a start whose last
record is a start reveals an unexpected stop, and a game continued from before the restart is
recorded as resumed.
"""

import logging
from datetime import UTC, datetime
from threading import Lock
from uuid import UUID, uuid4

from pydantic import BaseModel
from sqlalchemy import func, insert, select
from sqlalchemy.engine import Engine

from app.schema import game_sessions, recovery_events

logger = logging.getLogger(__name__)

SCOPE = "server"
START, STOP, UNCLEAN, RESUMED = "server_start", "server_stop", "unclean_stop", "restart_resume"


class LifecycleEvent(BaseModel):
    """One start, stop or resumed game."""

    occurred_at: datetime
    category: str
    detail: str


class LifecycleSummary(BaseModel):
    """How the server stopped and whether saved games came back."""

    started_at: datetime | None
    starts: int
    clean_stops: int
    unclean_stops: int
    resumed_after_restart: int
    saved_sessions: int
    last_saved_at: datetime | None
    recent: list[LifecycleEvent]


class ServerLifecycle:
    """Record this process's start and stop; a failure to write never breaks play."""

    def __init__(self, engine: Engine) -> None:
        """Use the game database."""
        self.engine = engine
        self.started_at: datetime | None = None
        self._resumed: set[UUID] = set()
        self._lock = Lock()

    def _write(
        self, category: str, outcome: str, detail: str, session_id: UUID | None = None
    ) -> None:
        logger.warning("lifecycle %s session=%s %s", category, session_id, detail)
        try:
            with self.engine.begin() as connection:
                connection.execute(
                    insert(recovery_events).values(
                        id=uuid4(),
                        occurred_at=datetime.now(UTC),
                        session_id=session_id,
                        scope=SCOPE,
                        category=category,
                        outcome=outcome,
                        attempts=1,
                        detail=detail[:500],
                    )
                )
        except Exception:
            logger.exception("lifecycle record failed")

    def _saved(self) -> tuple[int, datetime | None]:
        with self.engine.connect() as connection:
            count, last = connection.execute(
                select(func.count(game_sessions.c.id), func.max(game_sessions.c.updated_at))
            ).one()
        return int(count or 0), last

    def start(self) -> None:
        """Record a start; if the last record is also a start, the server stopped unexpectedly."""
        try:
            with self.engine.connect() as connection:
                last = connection.execute(
                    select(recovery_events.c.category, recovery_events.c.occurred_at)
                    .where(
                        recovery_events.c.scope == SCOPE,
                        recovery_events.c.category.in_((START, STOP)),
                    )
                    .order_by(recovery_events.c.occurred_at.desc())
                    .limit(1)
                ).one_or_none()
            count, saved_at = self._saved()
        except Exception:
            logger.exception("lifecycle check failed")
            return
        if last is not None and last.category == START:
            self._write(
                UNCLEAN,
                "unclean",
                f"종료 기록 없이 다시 시작됨. 저장된 게임 {count}개, 마지막 저장 {saved_at}",
            )
        self.started_at = datetime.now(UTC)
        self._write(START, "started", f"저장된 게임 {count}개")

    def stop(self) -> None:
        """Record a clean stop (the app's shutdown ran: SIGTERM, docker stop)."""
        try:
            count, _ = self._saved()
        except Exception:
            logger.exception("lifecycle check failed")
            count = 0
        self._write(STOP, "stopped", f"정상 종료. 저장된 게임 {count}개")

    def resumed(self, session_id: UUID, updated_at: datetime | None) -> None:
        """Record a game saved before this start and continued after it."""
        if self.started_at is None or updated_at is None:
            return
        if updated_at.tzinfo is None:
            updated_at = updated_at.replace(tzinfo=UTC)
        if updated_at >= self.started_at:
            return
        with self._lock:
            if session_id in self._resumed:
                return
            self._resumed.add(session_id)
        self._write(
            RESUMED,
            "resumed",
            f"재시작 전 마지막 저장({updated_at:%m-%d %H:%M:%S})에서 이어함",
            session_id,
        )

    def summary(self, recent: int = 10) -> LifecycleSummary:
        """Count starts, stops and resumed games."""
        with self.engine.connect() as connection:
            rows = connection.execute(
                select(recovery_events)
                .where(recovery_events.c.scope == SCOPE)
                .order_by(recovery_events.c.occurred_at.desc())
            ).all()
        count, saved_at = self._saved()

        def total(category: str) -> int:
            return sum(row.category == category for row in rows)

        return LifecycleSummary(
            started_at=self.started_at,
            starts=total(START),
            clean_stops=total(STOP),
            unclean_stops=total(UNCLEAN),
            resumed_after_restart=total(RESUMED),
            saved_sessions=count,
            last_saved_at=saved_at,
            recent=[
                LifecycleEvent(
                    occurred_at=row.occurred_at, category=row.category, detail=row.detail
                )
                for row in rows[:recent]
            ],
        )

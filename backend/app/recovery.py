"""
Record AutoHealing incidents and count how many healed themselves.

Three lines of defence, each recorded here:
1. call: an LLM call that timed out or failed is retried (OPENAI_RETRIES times).
2. scene: when the retries run out, a prepared interlude is shown (an urgent call from the
   palace) while the story moves on and the next scene is written again in the background.
3. escalated: when that next scene still cannot be written, the player is told to try again
   later and a person is needed.
"""

import logging
from collections import Counter
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid4

import openai
from pydantic import BaseModel
from sqlalchemy import insert, select
from sqlalchemy.engine import Engine

from app.schema import recovery_events

logger = logging.getLogger(__name__)

Scope = Literal["call", "scene"]
Outcome = Literal["retried", "recovered", "exhausted", "interlude", "escalated"]
Category = Literal[
    "llm_timeout", "llm_rate_limit", "llm_server", "llm_connection", "llm_other", "scene_timeout"
]
# Errors worth another try: the provider was slow, busy or briefly unreachable.
TRANSIENT_ERRORS = (
    openai.APITimeoutError,
    openai.APIConnectionError,
    openai.RateLimitError,
    openai.InternalServerError,
)
# The session whose work is running on this thread, for the incident record.
current_session: ContextVar[UUID | None] = ContextVar("current_session", default=None)


def category_of(error: BaseException) -> Category:
    """Name the kind of failure for the report."""
    if isinstance(error, openai.APITimeoutError):
        return "llm_timeout"
    if isinstance(error, openai.RateLimitError):
        return "llm_rate_limit"
    if isinstance(error, openai.InternalServerError):
        return "llm_server"
    if isinstance(error, openai.APIConnectionError):
        return "llm_connection"
    return "llm_other"


class RecoveryEvent(BaseModel):
    """One recorded step of an incident."""

    occurred_at: datetime
    scope: Scope
    category: str
    outcome: Outcome
    attempts: int
    detail: str


class RecoverySummary(BaseModel):
    """How many incidents healed without a person, for the operations report."""

    incidents: int
    recovered_by_retry: int
    recovered_by_interlude: int
    escalated: int
    # Healed incidents over all incidents; None before the first incident.
    success_rate: float | None
    # Only incidents the work itself recovered from (a retry passed its checks); the
    # interlude is a fallback that keeps the game going, counted apart.
    retry_rate: float | None = None
    by_category: dict[str, int]
    recent: list[RecoveryEvent]


class RecoveryLog:
    """Write incidents to the game database; a failure to write never breaks play."""

    def __init__(self, engine: Engine) -> None:
        """Use the game database."""
        self.engine = engine

    def record(  # noqa: PLR0913 - one flat record per incident step.
        self,
        *,
        scope: Scope,
        category: str,
        outcome: Outcome,
        attempts: int = 1,
        detail: str = "",
        session_id: UUID | None = None,
    ) -> None:
        """Store one incident step and log it for CloudWatch."""
        session_id = session_id or current_session.get()
        logger.warning(
            "autoheal scope=%s category=%s outcome=%s attempts=%d session=%s %s",
            scope,
            category,
            outcome,
            attempts,
            session_id,
            detail,
        )
        try:
            with self.engine.begin() as connection:
                connection.execute(
                    insert(recovery_events).values(
                        id=uuid4(),
                        occurred_at=datetime.now(UTC),
                        session_id=session_id,
                        scope=scope,
                        category=category,
                        outcome=outcome,
                        attempts=attempts,
                        detail=detail[:500],
                    )
                )
        except Exception:
            logger.exception("autoheal record failed")

    def summary(self, recent: int = 20) -> RecoverySummary:
        """Count incidents: a call healed by a retry, a scene healed by an interlude, or not."""
        with self.engine.connect() as connection:
            rows = connection.execute(
                select(recovery_events)
                # Server starts and stops are counted by app.lifecycle, not as incidents.
                .where(recovery_events.c.scope != "server")
                .order_by(recovery_events.c.occurred_at.desc())
            ).all()
        outcomes = Counter(row.outcome for row in rows)
        retry = outcomes["recovered"]
        interlude = outcomes["interlude"]
        # A player may press again several times while stuck: count each stuck point once.
        escalated = len(
            {(row.session_id, row.detail) for row in rows if row.outcome == "escalated"}
        )
        incidents = retry + interlude + escalated
        return RecoverySummary(
            incidents=incidents,
            recovered_by_retry=retry,
            recovered_by_interlude=interlude,
            escalated=escalated,
            success_rate=round((retry + interlude) / incidents, 3) if incidents else None,
            retry_rate=round(retry / incidents, 3) if incidents else None,
            # Failed calls by kind: each ends healed by a retry or out of retries.
            by_category=dict(
                Counter(row.category for row in rows if row.outcome in {"recovered", "exhausted"})
            ),
            recent=[
                RecoveryEvent(
                    occurred_at=row.occurred_at,
                    scope=row.scope,
                    category=row.category,
                    outcome=row.outcome,
                    attempts=row.attempts,
                    detail=row.detail,
                )
                for row in rows[:recent]
            ],
        )


_log: RecoveryLog | None = None


def install(log: RecoveryLog | None) -> None:
    """Use this log for the process (the session store installs it)."""
    global _log  # noqa: PLW0603 - one log per server process.
    _log = log


def report(  # noqa: PLR0913 - mirrors RecoveryLog.record.
    *,
    scope: Scope,
    category: str,
    outcome: Outcome,
    attempts: int = 1,
    detail: str = "",
    session_id: UUID | None = None,
) -> None:
    """Record an incident step if a log is installed."""
    if _log is None:
        logger.warning("autoheal scope=%s category=%s outcome=%s", scope, category, outcome)
        return
    _log.record(
        scope=scope,
        category=category,
        outcome=outcome,
        attempts=attempts,
        detail=detail,
        session_id=session_id,
    )

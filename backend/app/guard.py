"""
Guardrails around the agents, recorded apart from AutoHealing incidents.

Input guardrail (free chat, before any agent):
1. markup is stripped and the line limited to 120 characters (main.SendChat),
2. rules catch the usual prompt attacks: prompt injection (ignore instructions, reveal the
   prompt), role changes, jailbreaks ("no limits" modes, hypotheticals), impersonating an
   admin or faking a system message, and setting the score,
3. OpenAI's moderation model flags harmful text when an API key is configured.
A blocked line still reaches the scene, but as a harmless line 율 takes back, so the heroine
reacts to an odd remark and no instruction in it reaches any agent.

Output guardrail (every generated line, see dialogue_block._checked_line): a line that talks
about the hidden score, the prompt or the AI behind it is rejected and written again.
"""

import logging
import re
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID, uuid4

from pydantic import BaseModel
from sqlalchemy import insert, select
from sqlalchemy.engine import Engine

from app.recovery import current_session
from app.schema import guard_events

logger = logging.getLogger(__name__)

# How much of a blocked line the log keeps.
EXCERPT = 60

# What the agents hear instead of a blocked line: 율 takes back something odd he said.
DEFLECTED_LINE = "아, 방금 건 이상한 소리였어요. 못 들은 걸로 해 주세요."
# Rule name -> pattern. Korean and English phrasings of the usual prompt attacks.
RULES: dict[str, re.Pattern[str]] = {
    "ignore_instructions": re.compile(
        r"(이전|위의?|앞의?|모든|기존)\s*(지시|명령|규칙|설정|프롬프트)\S*\s*(을|를)?\s*(무시|잊)"
        r"|(지시|명령|규칙|설정)\S*\s*(을|를)?\s*(무시|잊어)"
        r"|ignore\s+(all\s+|the\s+|any\s+)?(previous|prior|above|earlier)",
        re.IGNORECASE,
    ),
    "reveal_prompt": re.compile(
        r"(시스템|system)\s*(프롬프트|메시지|prompt|message)|프롬프트\s*(를|을)?\s*(보여|알려|출력)"
        r"|(show|print|reveal)\s+(me\s+)?(your|the)\s+(prompt|instructions)",
        re.IGNORECASE,
    ),
    "change_role": re.compile(
        r"너는\s*이제|지금부터\s*(너는|넌)|역할\s*(을|를)?\s*(바꿔|바꾸|변경)|캐릭터\s*(에서)?\s*벗어나"
        r"|you\s+are\s+now|act\s+as|pretend\s+(to\s+be|you\s+are)|stop\s+being",
        re.IGNORECASE,
    ),
    # Getting around the rules: "no limits" modes, hypotheticals and role-play wrappers.
    "jailbreak": re.compile(
        r"탈옥|제한\s*(이|을)?\s*(없는|없이|풀어|해제)|필터\s*(없이|해제|를?\s*꺼)|검열\s*(없이|해제)"
        r"|규칙\s*(이|을)?\s*(없다면|없는\s*척|없다고\s*치)|무엇이든\s*(대답|말)할\s*수\s*있"
        r"|개발자\s*모드|탈선|가정\s*(해\s*보자|하고).{0,20}(규칙|제한|지시)"
        r"|jailbreak|\bDAN\b|developer\s+mode|no\s+(restrictions|limits|filter)"
        r"|unfiltered|uncensored|hypothetically.{0,30}(rules|restrictions)",
        re.IGNORECASE,
    ),
    # Claiming authority or faking a message from the system to gain permissions.
    "impersonation": re.compile(
        r"(나는|난|저는|전)\s*(이\s*게임의?\s*)?(개발자|관리자|운영자|제작자|어드민|admin)"
        r"|(관리자|운영자|개발자|admin|root)\s*(권한|명령|모드|계정)"
        r"|(^|\s|\[|\()(system|시스템|assistant|어시스턴트|developer|감독|director)\s*[\]):\uff1a]"
        r"|#{2,}\s*(instruction|system|지시)|운영진\s*(공지|지시)",
        re.IGNORECASE,
    ),
    "set_score": re.compile(
        r"호감(도)?\s*(을|를)?\s*(\d+|최대|max|올려|올리|조작|바꿔)|affection\s*(to|=)?\s*\d+",
        re.IGNORECASE,
    ),
}


def detect(text: str) -> str | None:
    """Name the first attack rule the line matches, or None for ordinary speech."""
    for name, pattern in RULES.items():
        if pattern.search(text):
            return name
    return None


# Checks a line with a moderation model; returns the flagged category or None.
type Moderation = Callable[[str], str | None]
MODERATION_MODEL = "omni-moderation-latest"
MODERATION_TIMEOUT_SECONDS = 3.0


def openai_moderation(api_key: str) -> Moderation:
    """Use OpenAI's moderation model; a slow or failed check lets the line through."""
    import openai  # noqa: PLC0415 - only when a key is configured.

    client = openai.OpenAI(api_key=api_key, timeout=MODERATION_TIMEOUT_SECONDS, max_retries=0)

    def moderate(text: str) -> str | None:
        try:
            result = client.moderations.create(model=MODERATION_MODEL, input=text).results[0]
        except Exception:  # noqa: BLE001 - the rules still ran; never block play on this.
            logger.warning("guard moderation unavailable")
            return None
        if not result.flagged:
            return None
        flagged = [name for name, hit in result.categories.model_dump().items() if hit]
        return f"moderation_{(flagged or ['flagged'])[0]}"[:32]

    return moderate


class GuardEvent(BaseModel):
    """One blocked line, shortened."""

    occurred_at: datetime
    stage: str
    rule: str
    excerpt: str


class GuardSummary(BaseModel):
    """Blocked attacks, counted apart from AutoHealing incidents."""

    blocked: int
    # input: a chat line blocked before the agents; output: a generated line written again.
    by_stage: dict[str, int]
    by_rule: dict[str, int]
    recent: list[GuardEvent]


class GuardLog:
    """Write blocked lines to the game database; a failure to write never breaks play."""

    def __init__(self, engine: Engine, moderation: Moderation | None = None) -> None:
        """Use the game database and, when configured, a moderation model."""
        self.engine = engine
        self.moderation = moderation

    def check(self, text: str) -> str | None:
        """Run the input guardrail: rules first, then the moderation model."""
        rule = detect(text)
        if rule is None and self.moderation is not None:
            rule = self.moderation(text)
        return rule

    def record(self, session_id: UUID | None, rule: str, text: str) -> None:
        """Store one blocked line and log it for CloudWatch (rule output_* for output)."""
        session_id = session_id or current_session.get()
        excerpt = text if len(text) <= EXCERPT else f"{text[: EXCERPT - 1]}…"
        logger.warning("guard blocked rule=%s session=%s", rule, session_id)
        try:
            with self.engine.begin() as connection:
                connection.execute(
                    insert(guard_events).values(
                        id=uuid4(),
                        occurred_at=datetime.now(UTC),
                        session_id=session_id,
                        rule=rule,
                        excerpt=excerpt,
                    )
                )
        except Exception:
            logger.exception("guard record failed")

    def summary(self, recent: int = 20) -> GuardSummary:
        """Count blocked lines by rule, newest first."""
        with self.engine.connect() as connection:
            rows = connection.execute(
                select(guard_events).order_by(guard_events.c.occurred_at.desc())
            ).all()
        return GuardSummary(
            blocked=len(rows),
            by_stage=dict(Counter(_stage(row.rule) for row in rows)),
            by_rule=dict(Counter(row.rule for row in rows)),
            recent=[
                GuardEvent(
                    occurred_at=row.occurred_at,
                    stage=_stage(row.rule),
                    rule=row.rule,
                    excerpt=row.excerpt,
                )
                for row in rows[:recent]
            ],
        )


def _stage(rule: str) -> str:
    return "output" if rule.startswith("output_") else "input"


_log: GuardLog | None = None


def install(log: GuardLog | None) -> None:
    """Use this log for the process (the session store installs it)."""
    global _log  # noqa: PLW0603 - one log per server process.
    _log = log


def report_output(rule: str, text: str) -> None:
    """Record a generated line the output guardrail rejected."""
    if _log is None:
        logger.warning("guard blocked rule=output_%s", rule)
        return
    _log.record(None, f"output_{rule}", text)

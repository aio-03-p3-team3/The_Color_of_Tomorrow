"""Evaluate fixed scenario steps against a saved cursor and confirmed choices."""

from dataclasses import dataclass
from datetime import date
from enum import Enum
from typing import Self
from uuid import UUID, uuid5

from pydantic import BaseModel, Field
from sqlalchemy import Connection, select

from app.affection import STARTING_AFFECTION, qualifies_for_couple
from app.agents.scene_state import GeneratedPosition, GeneratedSceneProgress
from app.outfits import Wardrobe, dress
from app.scenario_content import (
    ChoiceRequest,
    Condition,
    Dialogue,
    EndingStep,
    EndingText,
    EventContent,
    Expression,
    GenerateDialogue,
    Narration,
    StoryEvent,
)
from app.schema import scenario_events
from app.story import Choice, Line, Scene, SessionView


class MoveError(Enum):
    """A command refused by the story cursor."""

    CANNOT_ADVANCE = "현재 장면은 다음 장면으로 넘길 수 없습니다."
    CHOICE_NOT_PENDING = "현재 선택을 기다리는 장면이 아닙니다."
    INVALID_CHOICE = "현재 장면의 선택지가 아닙니다."
    GENERATED_DIALOGUE_UNAVAILABLE = "현재 생성 대화 구간을 진행할 수 없습니다."


class InvalidMoveError(Exception):
    """The current cursor cannot apply the requested command."""

    def __init__(self, error: MoveError) -> None:
        """Record the public error for the rejected move."""
        super().__init__(error.value)
        self.error = error


class Interlude(BaseModel):
    """
    Lines shown while the AI cannot write the scene (AutoHealing, app/recovery.py).

    An urgent call takes 율 away; the story resumes at `resume_event_id`/`resume_step`, the
    next day unless a decision the story needs comes first.
    """

    lines: list[str]
    index: int = 0
    resume_event_id: UUID
    resume_step: int
    next_day: bool
    # True once the scene after the interlude also failed: a person is needed.
    escalated: bool = False

    @property
    def last(self) -> bool:
        """Whether the player is reading the final line."""
        return self.index >= len(self.lines) - 1


class Cursor(BaseModel):
    """The current visible step and the facts needed to evaluate later branches."""

    event_id: UUID
    step_index: int = 0
    decisions: dict[str, list[str]] = Field(default_factory=dict)
    pending_jump: str | None = None
    ended: bool = False
    scene_run_id: UUID | None = None
    current_event_id: UUID | None = None
    restored_from_snapshot_id: UUID | None = None
    generated: GeneratedPosition | None = None
    # Outfits worn so far today per location group (outfits.py).
    wardrobe: Wardrobe = Field(default_factory=Wardrobe)
    interlude: Interlude | None = None
    # How many times a generated scene was started again after an interlude, by marker.
    marker_retries: dict[str, int] = Field(default_factory=dict)
    # The place the screenwriter chose for a venue scene, by date (places.py).
    venues: dict[str, str] = Field(default_factory=dict)


# The heroine's answer to a confession option (Option.verdict), kept with the decisions.
ACCEPTED = "accepted"
DECLINED = "declined"


def marker_key(cursor: Cursor) -> str:
    """Name a generated scene's position in the event."""
    return f"{cursor.event_id}:{cursor.step_index}"


def scene_thread(session_id: UUID, cursor: Cursor) -> UUID:
    """Identify one run of a generated scene; a retry after an interlude is a new run."""
    retries = cursor.marker_retries.get(marker_key(cursor), 0)
    suffix = f":retry{retries}" if retries else ""
    return uuid5(session_id, f"{marker_key(cursor)}{suffix}")


@dataclass(frozen=True, slots=True)
class ScenarioEvent:
    """An event read from a single published version."""

    id: UUID
    name: str
    date: date
    required: Condition | None
    content: EventContent


@dataclass(frozen=True, slots=True)
class Position:
    """An authored step traversed during one transition."""

    event: ScenarioEvent
    index: int


@dataclass(frozen=True, slots=True)
class Transition:
    """The new cursor and the steps reached to arrive there."""

    cursor: Cursor
    reached: tuple[Position, ...]
    choice_affection: dict[str, int] | None = None


class Timeline:
    """Walk forward through the fixed event schedule of one pinned version."""

    def __init__(self, events: tuple[ScenarioEvent, ...]) -> None:
        """Index events for playback and forward jumps."""
        self.events = events
        self.by_id = {event.id: event for event in events}
        self.by_name = {event.name: event for event in events}
        self.indices = {event.id: index for index, event in enumerate(events)}

    @classmethod
    def load(cls, connection: Connection, scenario_id: UUID) -> Self:
        """Load the version's events in the approved calendar order."""
        rows = connection.execute(
            select(scenario_events)
            .where(scenario_events.c.scenario_id == scenario_id)
            .order_by(scenario_events.c.game_date, scenario_events.c.event_order)
        ).all()
        names = {row.id: row.name for row in rows}
        return cls(
            tuple(
                ScenarioEvent(
                    id=row.id,
                    name=row.name,
                    date=row.game_date,
                    required=(
                        Condition(
                            event_name=names[row.required_event_id],
                            choice_name=row.required_choice_name,
                        )
                        if row.required_event_id is not None
                        else None
                    ),
                    content=EventContent.model_validate(row.content),
                )
                for row in rows
            )
        )

    def start(self) -> Transition:
        """Enter the first scene and locate its first visible step."""
        initial = Cursor(event_id=self.events[0].id)
        return self._seek(initial, initial.event_id, 0)

    def dress(self, cursor: Cursor) -> Cursor:
        """Dress everyone for the scene the player is looking at and keep it in the cursor."""
        event = self.by_id[cursor.event_id]
        background = self.background(cursor)
        staged = {}
        day = event.date.isoformat()
        if cursor.generated is not None:
            background = cursor.generated.progress.draft.background_id or background
            if event.content.venue is not None and background and day not in cursor.venues:
                cursor = cursor.model_copy(update={"venues": {**cursor.venues, day: background}})
            directive = cursor.generated.progress.directive
            if directive is not None:
                staged = {
                    name: cue.outfit
                    for name, cue in directive.staging.character_cues.items()
                    if cue.outfit is not None
                }
        if event.content.venue is not None:
            # Wherever the date goes, the scene's own place decides the clothes (christmas).
            background = event.content.background_id
        wardrobe = dress(
            cursor.wardrobe,
            event.date.isoformat(),
            background,
            event.content.character_ids,
            staged,
        )
        return cursor.model_copy(update={"wardrobe": wardrobe})

    def background(self, cursor: Cursor) -> str | None:
        """Return the authored background, or the place chosen today for a venue scene."""
        event = self.by_id[cursor.event_id]
        if event.content.venue is not None:
            chosen = cursor.venues.get(event.date.isoformat())
            if chosen is not None:
                return chosen
        return event.content.background_id

    def skip_closed(self, cursor: Cursor) -> Cursor:
        """
        Skip the event's remaining generated beats after a character ended the meeting.

        Stops before a beat whose choice a later scene depends on, and before fixed choices
        and endings, so the story's branches still get their decision.
        """
        event = self.by_id[cursor.event_id]
        needed = any(
            candidate.required is not None and candidate.required.event_name == event.name
            for candidate in self.events
        )
        steps = event.content.steps
        last = cursor.step_index
        for index in range(cursor.step_index + 1, len(steps)):
            step = steps[index]
            if isinstance(step, (ChoiceRequest, EndingStep)):
                break
            if isinstance(step, GenerateDialogue):
                if needed and step.decision is not None:
                    break
                last = index
        return cursor.model_copy(update={"step_index": last})

    def recovery_target(self, cursor: Cursor) -> tuple[UUID, int, bool]:
        """
        Where the story resumes after the AI failed here: the next day's first scene.

        It stops earlier at a fixed choice or ending, and at a generated choice a later scene
        or ending depends on, so no branch loses its decision. Returns event, step, next day.
        """
        needed = self._needed_choices()
        event = self.by_id[cursor.event_id]
        today = event.date
        index = cursor.step_index
        destination = cursor.pending_jump
        first = True
        while event is not None:
            if not first and event.date > today:
                return event.id, 0, True
            for offset in range(index, len(event.content.steps)):
                step = event.content.steps[offset]
                if isinstance(step, (ChoiceRequest, EndingStep)) or (
                    isinstance(step, GenerateDialogue)
                    and _undecided(step, event.name, needed, cursor.decisions)
                ):
                    return event.id, offset if first else 0, False
            event = self._following(event, cursor.decisions, destination or event.content.jump_to)
            index, destination, first = 0, None, False
        last = self.events[-1]
        return last.id, len(last.content.steps) - 1, True

    def enter(self, cursor: Cursor, event_id: UUID, index: int) -> Transition:
        """Resume the story at an authored position (after an interlude)."""
        resumed = cursor.model_copy(update={"generated": None, "interlude": None})
        if event_id != cursor.event_id:
            resumed = resumed.model_copy(update={"pending_jump": None})
        key = f"{event_id}:{index}"
        # Starting the same generated scene again: give it a new run so nothing collides.
        retries = {**cursor.marker_retries, key: cursor.marker_retries.get(key, 0) + 1}
        return self._seek(resumed.model_copy(update={"marker_retries": retries}), event_id, index)

    def _needed_choices(self) -> dict[str, set[str]]:
        needed: dict[str, set[str]] = {}
        conditions = [event.required for event in self.events if event.required is not None]
        conditions += [
            step.when
            for event in self.events
            for step in event.content.steps
            if isinstance(step, EndingStep) and step.when is not None
        ]
        for condition in conditions:
            needed.setdefault(condition.event_name, set()).add(condition.choice_name)
        return needed

    def marker(self, cursor: Cursor) -> GenerateDialogue | None:
        """Read the generation marker at this authored position, if any."""
        step = self.by_id[cursor.event_id].content.steps[cursor.step_index]
        return step if isinstance(step, GenerateDialogue) else None

    def next_marker(self, cursor: Cursor) -> Cursor | None:
        """Find the next generated scene ahead of the player, for the Director to write early."""
        if cursor.ended:
            return None
        event = self.by_id[cursor.event_id]
        index = cursor.step_index + 1
        destination = cursor.pending_jump
        for _ in self.events:
            if event is None:
                break
            for offset in range(index, len(event.content.steps)):
                if isinstance(event.content.steps[offset], GenerateDialogue):
                    return Cursor(
                        event_id=event.id,
                        step_index=offset,
                        decisions=cursor.decisions,
                        marker_retries=cursor.marker_retries,
                    )
            event = self._following(event, cursor.decisions, destination or event.content.jump_to)
            index, destination = 0, None
        return None

    def affection_target(self, cursor: Cursor) -> str | None:
        """Read the character whose score an authored ending compares."""
        step = self.by_id[cursor.event_id].content.steps[cursor.step_index]
        return step.affection_target if isinstance(step, EndingStep) else None

    def verdict_target(self, cursor: Cursor) -> str | None:
        """Read the heroine whose answer a pending confession choice asks for."""
        step = self.by_id[cursor.event_id].content.steps[cursor.step_index]
        if cursor.ended or not isinstance(step, ChoiceRequest):
            return None
        return next((option.verdict for option in step.choices if option.verdict), None)

    def move(
        self,
        cursor: Cursor,
        choice_name: str | None,
        affection: dict[str, float] | None = None,
    ) -> Transition:
        """
        Advance one step or apply a choice before moving to the next step.

        A confession option (``Option.verdict``) also records the heroine's answer, read from
        ``affection``: accepted at the couple threshold, declined below it.
        """
        current = self.by_id[cursor.event_id]
        step = current.content.steps[cursor.step_index]
        choice_affection = None
        if cursor.ended or not isinstance(step, ChoiceRequest):
            if choice_name is not None:
                raise InvalidMoveError(MoveError.CHOICE_NOT_PENDING)
            if cursor.ended:
                raise InvalidMoveError(MoveError.CANNOT_ADVANCE)
        else:
            if choice_name is None:
                raise InvalidMoveError(MoveError.CANNOT_ADVANCE)
            choice = next((option for option in step.choices if option.name == choice_name), None)
            if choice is None:
                raise InvalidMoveError(MoveError.INVALID_CHOICE)
            choice_affection = choice.affection_delta
            current_choices = cursor.decisions.get(current.name, [])
            answers = [choice.name]
            if choice.verdict is not None:
                score = (affection or {}).get(choice.verdict, STARTING_AFFECTION)
                answers.append(ACCEPTED if qualifies_for_couple(score) else DECLINED)
            cursor = cursor.model_copy(
                update={
                    "decisions": {
                        **cursor.decisions,
                        current.name: [*current_choices, *answers],
                    },
                    "pending_jump": choice.jump_to or cursor.pending_jump,
                }
            )
        return self._seek(
            cursor, current.id, cursor.step_index + 1, choice_affection=choice_affection
        )

    def _seek(
        self,
        cursor: Cursor,
        event_id: UUID,
        index: int,
        *,
        choice_affection: dict[str, int] | None = None,
    ) -> Transition:
        reached = []
        event = self.by_id[event_id]
        while True:
            for offset in range(index, len(event.content.steps)):
                step = event.content.steps[offset]
                if not isinstance(step, GenerateDialogue):
                    reached.append(Position(event, offset))
                if not isinstance(step, (Expression, StoryEvent)):
                    return Transition(
                        cursor.model_copy(
                            update={
                                "event_id": event.id,
                                "step_index": offset,
                                "ended": isinstance(step, EndingStep),
                                "generated": None,
                            }
                        ),
                        tuple(reached),
                        choice_affection,
                    )
            destination = cursor.pending_jump or event.content.jump_to
            following = self._following(event, cursor.decisions, destination)
            if following is None:
                return Transition(
                    cursor.model_copy(update={"ended": True}), tuple(reached), choice_affection
                )
            event, index = following, 0
            cursor = cursor.model_copy(update={"pending_jump": None})

    def _following(
        self, event: ScenarioEvent, decisions: dict[str, list[str]], destination: str | None
    ) -> ScenarioEvent | None:
        if destination is not None:
            return self.by_name[destination]
        return next(
            (
                candidate
                for candidate in self.events[self.indices[event.id] + 1 :]
                if candidate.required is None or candidate.required.matches(decisions)
            ),
            None,
        )

    def present(
        self,
        session_id: UUID,
        scenario_id: UUID,
        revision: int,
        cursor: Cursor,
        *,
        affection: float = STARTING_AFFECTION,
    ) -> SessionView:
        """Read the current committed step while keeping story state private."""
        event = self.by_id[cursor.event_id]
        content = event.content
        step = content.steps[cursor.step_index]
        expressions = _authored_expressions(content, cursor.step_index)
        choices = []
        ending = None
        background, bgm = self.background(cursor), content.bgm_id
        if cursor.interlude is not None:
            line = Line(text=cursor.interlude.lines[cursor.interlude.index])
            if cursor.generated is not None:
                draft = cursor.generated.progress.draft
                background, bgm = draft.background_id, draft.bgm_id
        elif cursor.generated is not None:
            line, choices = _generated_line(cursor.generated, expressions, ended=cursor.ended)
            draft = cursor.generated.progress.draft
            background, bgm = draft.background_id, draft.bgm_id
            ending = cursor.generated.progress.ending if cursor.ended else None
        elif isinstance(step, Dialogue):
            if step.expression is not None:
                expressions[step.speaker_id] = step.expression
            line = Line(
                text=step.text,
                speaker_id=step.speaker_id,
                expression=expressions.get(step.speaker_id),
            )
        elif isinstance(step, ChoiceRequest):
            line = Line(text=step.prompt)
            if not cursor.ended:
                choices = [
                    Choice(id=option.name, label=option.label, line=option.line)
                    for option in step.choices
                ]
        elif isinstance(step, EndingStep):
            result = _ending_text(step, cursor, affection)
            line = _ending_line(result)
            ending = result.result
        else:
            line = Line(text=step.text, input=step.input) if isinstance(step, Narration) else None
        worn = self.dress(cursor).wardrobe.outfits()
        outfits = {
            name: worn[name]
            for name in dict.fromkeys(["player", *content.character_ids])
            if name in worn
        }
        return SessionView(
            id=session_id,
            scenario_id=scenario_id,
            revision=revision,
            status="ended"
            if cursor.ended
            else "awaiting_choice"
            if choices or (line is not None and line.input == "chat")
            else "reading",
            scene=Scene(
                id=event.name,
                date=event.date.strftime("%m-%d"),
                title=content.title,
                lines=[line] if line is not None else [],
                choices=choices,
                background_id=background,
                bgm_id=bgm,
                character_expressions=expressions,
                character_outfits=outfits,
                cast=content.character_ids,
            ),
            ending=ending,
        )


def _undecided(
    step: GenerateDialogue,
    event_name: str,
    needed: dict[str, set[str]],
    decisions: dict[str, list[str]],
) -> bool:
    """Check for a generated choice a later scene needs that the player has not made yet."""
    if step.decision is None:
        return False
    names = {option.name for option in step.decision.choices}
    return bool(names & needed.get(event_name, set())) and not names & set(
        decisions.get(event_name, [])
    )


def _ending_line(result: EndingText) -> Line:
    """Show a quoted closing line as the heroine's words and anything else as narration."""
    text = result.text.strip()
    if len(text) > 1 and text[0] == "“" and text[-1] == "”" and "“" not in text[1:-1]:
        return Line(text=text[1:-1], speaker_id=result.result.target_id)
    return Line(text=text)


def _ending_text(step: EndingStep, cursor: Cursor, affection: float) -> EndingText:
    if step.matched is None:
        return step.default
    if step.affection_target is not None and qualifies_for_couple(affection):
        return step.matched
    if step.when is not None and step.when.matches(cursor.decisions):
        return step.matched
    return step.default


def _authored_expressions(content: EventContent, end: int) -> dict[str, str]:
    expressions = {}
    for cue in content.steps[:end]:
        if isinstance(cue, Expression):
            expressions[cue.character_id] = cue.expression
        elif isinstance(cue, Dialogue) and cue.expression is not None:
            expressions[cue.speaker_id] = cue.expression
    return expressions


def _staged_expressions(progress: GeneratedSceneProgress, expressions: dict[str, str]) -> None:
    """Start each character with the staging agent's first expression."""
    staging = progress.directive.staging if progress.directive is not None else None
    if staging is None:
        return
    for name, cue in staging.character_cues.items():
        if cue.expression is not None:
            expressions.setdefault(name, cue.expression)


def _generated_line(
    generated: GeneratedPosition, expressions: dict[str, str], *, ended: bool
) -> tuple[Line, list[Choice]]:
    progress = generated.progress
    draft = progress.draft
    _staged_expressions(progress, expressions)
    last = None
    for block in (progress.opening, progress.reaction):
        if block is not None:
            for turn in block.turns:
                last = turn.line
                if last.expression is not None:
                    expressions[last.speaker_id] = last.expression
    if generated.beat == "choice":
        decision = draft.decision
        if draft.player_input == "chat":
            return Line(
                text=decision.prompt, speaker_id="player", input=None if ended else "chat"
            ), []
        choices = (
            []
            if ended
            else [
                Choice(id=item.name, label=item.label, line=item.line) for item in decision.choices
            ]
        )
        return Line(text=decision.prompt), choices
    if generated.beat == "turn" and last is not None:
        return Line(
            text=last.text, speaker_id=last.speaker_id, expression=expressions.get(last.speaker_id)
        ), []
    return Line(text=draft.narration), []

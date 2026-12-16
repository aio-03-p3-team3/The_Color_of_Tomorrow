"""Persistent sessions and atomic changes to their story revision."""

from concurrent.futures import Executor
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from http import HTTPStatus
from uuid import UUID, uuid5

from fastapi import HTTPException
from sqlalchemy import Connection, Row, delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine

from app.affection import STARTING_AFFECTION
from app.affection_view import AffectionView, affection_view
from app.agent_monitor import AgentCallMonitor
from app.agents.scene_graph import GeneratedSceneGraph
from app.database import upgrade_sqlite
from app.generation import (
    GeneratedWork,
    GenerationRequest,
    GenerationService,
    GenerationUnavailableError,
)
from app.guard import GuardLog, Moderation
from app.guard import install as install_guard
from app.history import HistoryWriter, ensure_history
from app.interlude import interlude_lines
from app.lifecycle import ServerLifecycle
from app.memory import EmbeddingModel, MemorySearch
from app.recovery import RecoveryLog, install, report
from app.scenario_runtime import (
    Cursor,
    Interlude,
    InvalidMoveError,
    MoveError,
    Timeline,
    Transition,
)
from app.scenarios import DEFAULT_SCENARIO
from app.schema import character_states, game_sessions, generated_scene_work, scenario_metadata
from app.story import NEXT_STEP, GameState, SessionView, Step, apply_choice, present


@dataclass(frozen=True, slots=True)
class SavedSession:
    """The stored game state at a particular revision."""

    id: UUID
    revision: int
    scenario_id: UUID | None
    state: GameState | Cursor

    @classmethod
    def from_row(cls, row: Row) -> "SavedSession":
        """Read legacy saves and published scenario cursors using their original format."""
        state_type = GameState if row.scenario_id is None else Cursor
        return cls(row.id, row.revision, row.scenario_id, state_type.model_validate(row.state))


def session_error(status: HTTPStatus, code: str, message: str) -> HTTPException:
    """Build the game API error envelope."""
    return HTTPException(status, detail={"code": code, "message": message})


def _not_found() -> HTTPException:
    return session_error(HTTPStatus.NOT_FOUND, "SESSION_NOT_FOUND", "게임 세션을 찾을 수 없습니다.")


def _stale_revision() -> HTTPException:
    return session_error(
        HTTPStatus.CONFLICT, "STALE_REVISION", "게임 상태가 바뀌었습니다. 다시 조회해 주세요."
    )


def _move_error(error: MoveError) -> HTTPException:
    status = {
        MoveError.INVALID_CHOICE: HTTPStatus.UNPROCESSABLE_ENTITY,
        MoveError.GENERATED_DIALOGUE_UNAVAILABLE: HTTPStatus.SERVICE_UNAVAILABLE,
    }.get(error, HTTPStatus.CONFLICT)
    return session_error(status, error.name, error.value)


def _move_legacy(state: GameState, choice: str | None) -> GameState:
    if choice is None:
        next_step = NEXT_STEP.get(state.step)
        if next_step is None:
            raise InvalidMoveError(MoveError.CANNOT_ADVANCE)
        return state.model_copy(update={"step": next_step})
    if state.step not in (Step.INVITATION, Step.CONFESSION):
        raise InvalidMoveError(MoveError.CHOICE_NOT_PENDING)
    next_state = apply_choice(state, choice)
    if next_state is None:
        raise InvalidMoveError(MoveError.INVALID_CHOICE)
    return next_state


def session_view(connection: Connection, saved: SavedSession) -> SessionView:
    """Render a saved legacy or published session at its committed cursor."""
    if isinstance(saved.state, GameState):
        return present(saved.id, saved.revision, saved.state)
    timeline = Timeline.load(connection, saved.scenario_id)
    return _present_published(connection, saved, timeline, saved.state)


def _present_published(
    connection: Connection, saved: SavedSession, timeline: Timeline, cursor: Cursor
) -> SessionView:
    score = STARTING_AFFECTION
    target = timeline.affection_target(cursor)
    if target is not None:
        stored = connection.execute(
            select(character_states.c.hidden_affection).where(
                character_states.c.session_id == saved.id, character_states.c.name == target
            )
        ).scalar_one_or_none()
        if stored is not None:
            score = float(stored)
    return timeline.present(saved.id, saved.scenario_id, saved.revision, cursor, affection=score)


def session_request(connection: Connection, request_id: UUID, owner: UUID | None) -> Row | None:
    """Look up the session associated with an owner's creation request."""
    return connection.execute(
        select(game_sessions).where(
            game_sessions.c.account_id == owner, game_sessions.c.client_request_id == request_id
        )
    ).one_or_none()


def insert_session(
    connection: Connection, saved: SavedSession, request_id: UUID, owner: UUID
) -> bool:
    """Reserve a session ID unless the owner already used this creation key."""
    insert = sqlite_insert if connection.dialect.name == "sqlite" else pg_insert
    statement = (
        insert(game_sessions)
        .values(
            id=saved.id,
            account_id=owner,
            client_request_id=request_id,
            scenario_id=saved.scenario_id,
            revision=saved.revision,
            state=saved.state.model_dump(mode="json"),
            updated_at=datetime.now(UTC),
        )
        .on_conflict_do_nothing(index_elements=["account_id", "client_request_id"])
        .returning(game_sessions.c.id)
    )
    return connection.execute(statement).scalar_one_or_none() is not None


def lock_session(
    connection: Connection,
    session_id: UUID,
    owner: UUID | None,
    expected: int,
    *,
    advance_revision: bool = False,
) -> SavedSession:
    """Acquire the writer lock while verifying ownership and the expected revision."""
    scope = (game_sessions.c.id == session_id) & (game_sessions.c.account_id == owner)
    row = connection.execute(
        update(game_sessions)
        .where(scope, game_sessions.c.revision == expected)
        .values(revision=expected + int(advance_revision))
        .returning(game_sessions)
    ).one_or_none()
    if row is not None:
        return SavedSession.from_row(row)
    if connection.execute(select(game_sessions.c.id).where(scope)).scalar_one_or_none() is None:
        raise _not_found()
    raise _stale_revision()


@dataclass(frozen=True, slots=True)
class PreparedMove:
    """Prepared work before and after following the authored timeline."""

    transition: Transition | None
    before: GeneratedWork | None = None
    after: GeneratedWork | None = None
    # Set while the urgent-call interlude is shown (AutoHealing); None clears it.
    interlude: Interlude | None = None

    def record(
        self,
        writer: HistoryWriter,
        timeline: Timeline,
        previous: Cursor | None,
        choice: str | None = None,
    ) -> Cursor:
        """Apply prepared effects under the session revision lock."""
        if self.before is not None:
            previous = writer.record_generated(
                previous, timeline.by_id[previous.event_id], self.before.position
            )
            previous = _record_decision(previous, timeline)
        if self.transition is not None:
            previous = writer.record(
                self.transition, previous, choice if self.before is None else None
            )
        if self.after is not None:
            previous = writer.record_generated(
                previous, timeline.by_id[previous.event_id], self.after.position
            )
        ids = [work.id for work in (self.before, self.after) if work is not None]
        if ids:
            writer.connection.execute(
                delete(generated_scene_work).where(generated_scene_work.c.id.in_(ids))
            )
        return previous.model_copy(update={"interlude": self.interlude})


def _record_decision(cursor: Cursor, timeline: Timeline) -> Cursor:
    selected = cursor.generated.progress.choice
    if selected is None:
        return cursor
    scene = timeline.by_id[cursor.event_id].name
    choices = cursor.decisions.get(scene, [])
    if selected.option.name in choices:
        return cursor
    return cursor.model_copy(
        update={"decisions": {**cursor.decisions, scene: [*choices, selected.option.name]}}
    )


class SessionStore:
    """Persist sessions with scoped creation keys and compare-and-swap updates."""

    def __init__(  # noqa: PLR0913 - store wiring stays keyword-only.
        self,
        engine: Engine,
        graph: GeneratedSceneGraph | None = None,
        *,
        monitor: AgentCallMonitor | None = None,
        embeddings: EmbeddingModel | None = None,
        embedding_name: str = "text-embedding-3-small",
        prefetch: Executor | None = None,
        foreground: Executor | None = None,
        scene_wait_seconds: float | None = None,
        moderation: Moderation | None = None,
    ) -> None:
        """Migrate local SQLite or use the remotely migrated PostgreSQL schema."""
        self.engine = engine
        if engine.dialect.name == "sqlite":
            self.engine = engine.execution_options(schema_translate_map={"game": None})
            upgrade_sqlite(self.engine)
        memory = (
            MemorySearch(self.engine, embeddings, embedding_name)
            if embeddings is not None
            else None
        )
        self.generation = GenerationService(
            self.engine,
            graph,
            monitor=monitor,
            memory=memory,
            prefetch=prefetch,
            foreground=foreground,
            scene_wait_seconds=scene_wait_seconds,
        )
        self.recovery = RecoveryLog(self.engine)
        self.guard = GuardLog(self.engine, moderation)
        self.lifecycle = ServerLifecycle(self.engine)
        install_guard(self.guard)
        install(self.recovery)

    def create(self, request_id: UUID, owner: UUID | None, scenario_id: UUID | None) -> SessionView:
        """Create a game pinned to a published version or recover an existing request."""
        with self.engine.connect() as connection:
            existing = session_request(connection, request_id, owner)
            if existing is not None:
                return session_view(connection, SavedSession.from_row(existing))
            if owner is None:
                raise session_error(
                    HTTPStatus.FORBIDDEN,
                    "ACCOUNT_REQUIRED",
                    "새 게임을 시작하려면 로그인해 주세요.",
                )
            published = select(scenario_metadata.c.id).where(
                scenario_metadata.c.status == "published"
            )
            if scenario_id is None:
                published = (
                    published.where(scenario_metadata.c.name == DEFAULT_SCENARIO)
                    .order_by(scenario_metadata.c.version.desc())
                    .limit(1)
                )
            else:
                published = published.where(scenario_metadata.c.id == scenario_id)
            pinned_id = connection.execute(published).scalar_one_or_none()
            if pinned_id is None:
                raise session_error(
                    HTTPStatus.NOT_FOUND,
                    "SCENARIO_NOT_FOUND",
                    "게시된 시나리오를 찾을 수 없습니다.",
                )
            timeline = Timeline.load(connection, pinned_id)
        opening = timeline.start()
        session_id = uuid5(owner, f"session:{request_id}")
        saved = SavedSession(session_id, 0, pinned_id, opening.cursor)
        try:
            prepared = self._prepare_entry(saved, timeline, opening)
        except InvalidMoveError as exc:
            raise _move_error(exc.error) from exc
        with self.engine.begin() as connection:
            if not insert_session(connection, saved, request_id, owner):
                existing = session_request(connection, request_id, owner)
                return session_view(connection, SavedSession.from_row(existing))
            cursor = timeline.dress(
                prepared.record(HistoryWriter(connection, saved.id), timeline, None)
            )
            connection.execute(
                update(game_sessions)
                .where(game_sessions.c.id == saved.id)
                .values(state=cursor.model_dump(mode="json"))
            )
            view = _present_published(connection, saved, timeline, cursor)
        self.generation.write_ahead(saved.id, pinned_id, timeline, cursor)
        return view

    def latest(self, owner: UUID) -> SessionView:
        """Resume the account's most recently committed session."""
        with self.engine.connect() as connection:
            row = connection.execute(
                select(game_sessions)
                .where(game_sessions.c.account_id == owner)
                .order_by(game_sessions.c.updated_at.desc().nulls_last(), game_sessions.c.id)
                .limit(1)
            ).one_or_none()
            if row is None:
                raise _not_found()
            self.lifecycle.resumed(row.id, row.updated_at)
            return session_view(connection, SavedSession.from_row(row))

    def latest_affection(self, owner: UUID) -> AffectionView:
        """Read the hidden scores of the account's latest session (operations screen)."""
        with self.engine.connect() as connection:
            session_id = connection.execute(
                select(game_sessions.c.id)
                .where(game_sessions.c.account_id == owner)
                .order_by(game_sessions.c.updated_at.desc().nulls_last(), game_sessions.c.id)
                .limit(1)
            ).scalar_one_or_none()
            if session_id is None:
                raise _not_found()
            self.generation.wait_for_analysis(session_id)
            return affection_view(connection, session_id)

    def set_player_name(self, session_id: UUID, owner: UUID | None, name: str) -> str:
        """Save the display name chosen in the prologue for an owned session."""
        with self.engine.begin() as connection:
            changed = connection.execute(
                update(game_sessions)
                .where(game_sessions.c.id == session_id, game_sessions.c.account_id == owner)
                .values(player_name=name)
            ).rowcount
        if not changed:
            raise _not_found()
        return name

    def set_given_name(
        self, session_id: UUID, owner: UUID | None, key: str, name: str
    ) -> dict[str, str]:
        """Save a name the player gave something in the story, keeping the others."""
        with self.engine.begin() as connection:
            row = connection.execute(
                select(game_sessions.c.given_names).where(
                    game_sessions.c.id == session_id, game_sessions.c.account_id == owner
                )
            ).one_or_none()
            if row is None:
                raise _not_found()
            names = {**(row.given_names or {}), key: name}
            connection.execute(
                update(game_sessions)
                .where(game_sessions.c.id == session_id)
                .values(given_names=names)
            )
        return names

    def given_names(self, session_id: UUID, owner: UUID | None) -> dict[str, str]:
        """Return the names the player gave things so far."""
        with self.engine.connect() as connection:
            row = connection.execute(
                select(game_sessions.c.given_names).where(
                    game_sessions.c.id == session_id, game_sessions.c.account_id == owner
                )
            ).one_or_none()
        if row is None:
            raise _not_found()
        return row.given_names or {}

    def player_name(self, session_id: UUID, owner: UUID | None) -> str | None:
        """Return the saved display name, or None before the prologue sets it."""
        with self.engine.connect() as connection:
            row = connection.execute(
                select(game_sessions.c.player_name).where(
                    game_sessions.c.id == session_id, game_sessions.c.account_id == owner
                )
            ).one_or_none()
        if row is None:
            raise _not_found()
        return row.player_name

    def read(self, session_id: UUID, owner: UUID | None) -> SessionView:
        """Resume a session at its current committed point."""
        with self.engine.connect() as connection:
            row = connection.execute(
                select(game_sessions).where(
                    game_sessions.c.id == session_id, game_sessions.c.account_id == owner
                )
            ).one_or_none()
            if row is None:
                raise _not_found()
            return session_view(connection, SavedSession.from_row(row))

    def move(
        self,
        session_id: UUID,
        owner: UUID | None,
        revision: int,
        choice: str | None = None,
        chat: str | None = None,
    ) -> SessionView:
        """Advance or submit a choice once, with an atomic revision check."""
        try:
            with self.engine.connect() as connection:
                row = connection.execute(
                    select(game_sessions).where(
                        game_sessions.c.id == session_id, game_sessions.c.account_id == owner
                    )
                ).one_or_none()
                if row is None:
                    raise _not_found()
                current = SavedSession.from_row(row)
                if revision != current.revision:
                    raise _stale_revision()
                timeline = (
                    Timeline.load(connection, current.scenario_id) if current.scenario_id else None
                )
            prepared = (
                self._prepare_move(current, timeline, choice, chat, foreground=True)
                if timeline is not None
                else None
            )
            with self.engine.begin() as connection:
                saved = lock_session(connection, session_id, owner, revision, advance_revision=True)
                if isinstance(saved.state, GameState):
                    state = _move_legacy(saved.state, choice)
                    view = present(session_id, saved.revision, state)
                else:
                    writer = HistoryWriter(connection, session_id)
                    previous = ensure_history(saved.state, timeline, writer)
                    state = timeline.dress(prepared.record(writer, timeline, previous, choice))
                    view = _present_published(connection, saved, timeline, state)
                connection.execute(
                    update(game_sessions)
                    .where(game_sessions.c.id == saved.id)
                    .values(state=state.model_dump(mode="json"), updated_at=datetime.now(UTC))
                )
        except InvalidMoveError as exc:
            raise _move_error(exc.error) from exc
        if timeline is not None:
            finished = prepared.before if prepared is not None else None
            if finished is not None and finished.position.progress.completed:
                self.generation.analyze_later(session_id, finished.position.progress)
            self.generation.write_ahead(session_id, current.scenario_id, timeline, state)
            if view.status == "reading":
                self._write_next_turn(session_id, owner, view.revision, timeline)
            elif view.scene.choices and not isinstance(state, GameState) and state.generated:
                self._write_choice_replies(
                    session_id, owner, view.revision, timeline, [c.id for c in view.scene.choices]
                )
        return view

    def _write_choice_replies(
        self,
        session_id: UUID,
        owner: UUID | None,
        revision: int,
        timeline: Timeline,
        choice_ids: list[str],
    ) -> None:
        """
        Write the heroine's reply to every option while the player is still choosing.

        Each reply is stored under the work key that choosing that option asks for, so the
        chosen one shows at once; the others are never read. Only the reply inside the current
        scene is written ahead: entering the next scene depends on the choice and waits for it.
        Chat turns are not written ahead because their text is unknown.
        """

        def job(choice: str) -> None:
            with self.engine.connect() as connection:
                row = connection.execute(
                    select(game_sessions).where(
                        game_sessions.c.id == session_id, game_sessions.c.account_id == owner
                    )
                ).one_or_none()
            if row is None:
                return
            saved = SavedSession.from_row(row)
            if (
                saved.revision != revision
                or isinstance(saved.state, GameState)
                or saved.state.generated is None
            ):
                return
            self.generation.prepare(
                GenerationRequest(
                    saved.id,
                    saved.scenario_id,
                    saved.revision,
                    timeline,
                    saved.state,
                    choice,
                )
            )

        for choice in choice_ids:
            self.generation.write_next_turn(
                partial(job, choice), uuid5(session_id, f"choice:{revision}:{choice}")
            )

    def _write_next_turn(
        self, session_id: UUID, owner: UUID | None, revision: int, timeline: Timeline
    ) -> None:
        """
        Prepare the player's next plain advance while they read the current line.

        Not for a choice or chat turn: those wait for the player's input. The result is stored
        under the same work key the next advance asks for, so that advance finds it ready.
        """

        def job() -> None:
            with self.engine.connect() as connection:
                row = connection.execute(
                    select(game_sessions).where(
                        game_sessions.c.id == session_id, game_sessions.c.account_id == owner
                    )
                ).one_or_none()
            if row is None:
                return
            saved = SavedSession.from_row(row)
            if saved.revision != revision or isinstance(saved.state, GameState):
                return
            self._prepare_move(saved, timeline, None, None)

        self.generation.write_next_turn(job, uuid5(session_id, f"next-turn:{revision}"))

    def _prepare_entry(
        self,
        saved: SavedSession,
        timeline: Timeline,
        transition: Transition,
        before: GeneratedWork | None = None,
        *,
        foreground: bool = False,
    ) -> PreparedMove:
        after = None
        if not transition.cursor.ended and timeline.marker(transition.cursor) is not None:
            scores = (
                {
                    name: character.hidden_affection
                    for name, character in before.position.progress.characters.items()
                }
                if before is not None
                else {}
            )
            request = GenerationRequest(
                saved.id,
                saved.scenario_id,
                saved.revision,
                timeline,
                transition.cursor,
                scores=scores,
                deltas=transition.choice_affection or {},
            )
            after = (
                self.generation.prepare_now(request)
                if foreground
                else self.generation.prepare(request)
            )
        return PreparedMove(transition, before, after)

    def _verdict_scores(self, saved: SavedSession, timeline: Timeline) -> dict[str, float]:
        """Read the confessed-to heroine's affection when a confession choice is pending."""
        target = timeline.verdict_target(saved.state)
        if target is None:
            return {}
        # The last scene's choice may still be scored in the background.
        self.generation.wait_for_analysis(saved.id)
        with self.engine.connect() as connection:
            stored = connection.execute(
                select(character_states.c.hidden_affection).where(
                    character_states.c.session_id == saved.id, character_states.c.name == target
                )
            ).scalar_one_or_none()
        return {} if stored is None else {target: float(stored)}

    def _prepare_move(
        self,
        saved: SavedSession,
        timeline: Timeline,
        choice: str | None,
        chat: str | None = None,
        *,
        foreground: bool = False,
    ) -> PreparedMove:
        """
        Prepare the player's next step.

        For the player's own step (foreground), a step the AI cannot write in time turns into
        the urgent-call interlude instead of an error. Background write-ahead just fails.
        """
        cursor = saved.state
        if cursor.interlude is not None:
            if choice is not None or chat is not None:
                raise InvalidMoveError(MoveError.CHOICE_NOT_PENDING)
            return self._continue_interlude(
                saved, timeline, cursor.interlude, foreground=foreground
            )
        if cursor.generated is None:
            if chat is not None:
                raise InvalidMoveError(MoveError.CHOICE_NOT_PENDING)
            return self._entry_or_interlude(
                saved,
                timeline,
                timeline.move(cursor, choice, self._verdict_scores(saved, timeline)),
                foreground=foreground,
            )
        request = GenerationRequest(
            saved.id,
            saved.scenario_id,
            saved.revision,
            timeline,
            cursor,
            choice,
            chat=chat,
        )
        try:
            before = (
                self.generation.prepare_now(request)
                if foreground
                else self.generation.prepare(request)
            )
        except GenerationUnavailableError as error:
            return PreparedMove(None, interlude=self._interlude(saved, timeline, cursor, error))
        if not before.position.progress.completed:
            return PreparedMove(None, before)
        completed = _record_decision(
            cursor.model_copy(update={"generated": before.position}), timeline
        )
        if before.position.progress.closed:
            completed = timeline.skip_closed(completed)
        return self._entry_or_interlude(
            saved, timeline, timeline.move(completed, None), before, foreground=foreground
        )

    def _entry_or_interlude(
        self,
        saved: SavedSession,
        timeline: Timeline,
        transition: Transition,
        before: GeneratedWork | None = None,
        *,
        foreground: bool,
    ) -> PreparedMove:
        try:
            return self._prepare_entry(saved, timeline, transition, before, foreground=foreground)
        except GenerationUnavailableError as error:
            interlude = self._interlude(saved, timeline, transition.cursor, error)
            return PreparedMove(transition, before, interlude=interlude)

    def _interlude(
        self,
        saved: SavedSession,
        timeline: Timeline,
        cursor: Cursor,
        error: GenerationUnavailableError,
    ) -> Interlude:
        """Second line of defence: show the urgent call and resume the story further on."""
        event_id, step, next_day = timeline.recovery_target(cursor)
        here = timeline.by_id[cursor.event_id]
        report(
            scope="scene",
            category=error.category,
            outcome="interlude",
            session_id=saved.id,
            detail=f"{here.name} -> {timeline.by_id[event_id].name}:{step}",
        )
        return Interlude(
            lines=interlude_lines(here, next_day=next_day),
            resume_event_id=event_id,
            resume_step=step,
            next_day=next_day,
        )

    def _continue_interlude(
        self,
        saved: SavedSession,
        timeline: Timeline,
        interlude: Interlude,
        *,
        foreground: bool,
    ) -> PreparedMove:
        if not interlude.last:
            return PreparedMove(
                None, interlude=interlude.model_copy(update={"index": interlude.index + 1})
            )
        transition = timeline.enter(saved.state, interlude.resume_event_id, interlude.resume_step)
        try:
            return self._prepare_entry(saved, timeline, transition, foreground=foreground)
        except GenerationUnavailableError as error:
            # Third line: the scene after the interlude failed too. A person is needed.
            target = timeline.by_id[interlude.resume_event_id].name
            report(
                scope="scene",
                category=error.category,
                outcome="escalated",
                session_id=saved.id,
                detail=f"resume {target}:{interlude.resume_step}",
            )
            raise session_error(
                HTTPStatus.SERVICE_UNAVAILABLE,
                "SCENE_DELAYED",
                "AI 응답이 늦어 다음 장면을 아직 준비하지 못했습니다. 잠시 후 다시 눌러 주세요.",
            ) from error

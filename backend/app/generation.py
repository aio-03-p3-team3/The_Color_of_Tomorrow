"""Prepare one generated scene step without holding a session transaction."""

import logging
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import Executor, Future
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from uuid import UUID, uuid4, uuid5

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from sqlalchemy import URL, Row, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine

from app.affection import (
    STARTING_AFFECTION,
    apply_affection,
    generated_relationship,
    qualifies_for_couple,
)
from app.agent_monitor import AgentCallMonitor
from app.agents.dialogue_block import DialogueCharacter
from app.agents.model import ModelUnavailableError, OpenAIProposalModel
from app.agents.runtime import SceneRuntime
from app.agents.scene_graph import CHAT_CHOICE, GeneratedSceneGraph
from app.agents.scene_state import GeneratedPosition, GeneratedSceneInput, GeneratedSceneProgress
from app.agents.schemas import (
    DecisionProposal,
    Emotion,
    HeroineReport,
    KnownEvent,
    RecordReport,
    SceneDraftProposal,
    ScenePlanInput,
)
from app.given_names import given_name_notes
from app.history import HistoryWriter
from app.memory import MemorySearch
from app.outfits import described, options
from app.places import venue_backgrounds
from app.recovery import current_session
from app.scenario_content import AssetCatalog, Dialogue, GenerateDialogue, Narration, Option
from app.scenario_runtime import (
    Cursor,
    InvalidMoveError,
    MoveError,
    ScenarioEvent,
    Timeline,
    scene_thread,
)
from app.schema import (
    character_memories,
    character_states,
    event_observers,
    game_events,
    game_sessions,
    generated_scene_work,
    scenario_asset_catalogs,
)
from app.settings import Settings

logger = logging.getLogger(__name__)
PREFETCH_WAIT_SECONDS = 120
# A confession verdict waits at most this long for the last scene's choice analysis.
ANALYSIS_WAIT_SECONDS = 30


@contextmanager
def configured_graph(settings: Settings, database: URL) -> Iterator[GeneratedSceneGraph | None]:
    """Own the model and native PostgreSQL checkpointer for the server lifetime."""
    if not settings.openai_api_key or not settings.openai_model:
        yield None
        return
    model = OpenAIProposalModel.from_settings(settings)
    if database.get_backend_name() != "postgresql":
        yield GeneratedSceneGraph(
            model, checkpointer=InMemorySaver(), relationship_policy=generated_relationship
        )
        return
    dsn = database.set(drivername="postgresql").render_as_string(hide_password=False)
    # A pool, not one long-lived connection: each checkpoint call borrows a connection that is
    # checked first, so a connection the database dropped (restart, idle cut) is replaced
    # instead of failing every scene with "the connection is closed".
    with ConnectionPool(
        dsn,
        min_size=1,
        max_size=4,
        open=True,
        check=ConnectionPool.check_connection,
        max_idle=300,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
            "options": "-c search_path=game",
        },
    ) as pool:
        with pool.connection() as connection:
            connection.execute("SELECT pg_advisory_lock(581237442911)")
            try:
                PostgresSaver(connection).setup()
            finally:
                connection.execute("SELECT pg_advisory_unlock(581237442911)")
        yield GeneratedSceneGraph(
            model, checkpointer=PostgresSaver(pool), relationship_policy=generated_relationship
        )


class GenerationUnavailableError(RuntimeError):
    """The AI could not write this step in time, even after retrying its calls."""

    def __init__(self, category: str) -> None:
        """Keep the kind of failure for the incident record."""
        super().__init__(f"Generation unavailable: {category}")
        self.category = category


@dataclass(frozen=True, slots=True)
class GeneratedWork:
    """A ready graph checkpoint for an expected game revision."""

    id: UUID
    position: GeneratedPosition


@dataclass(frozen=True, slots=True)
class GenerationRequest:
    """The command scope and pinned scenario for a generated step."""

    session_id: UUID
    scenario_id: UUID
    revision: int
    timeline: Timeline
    cursor: Cursor
    choice: str | None = None
    scores: dict[str, float] = field(default_factory=dict)
    deltas: dict[str, int] = field(default_factory=dict)
    chat: str | None = None


class GenerationService:
    """Share ready work across retries while isolating concurrent graph attempts."""

    def __init__(  # noqa: PLR0913 - service wiring stays keyword-only.
        self,
        engine: Engine,
        graph: GeneratedSceneGraph | None,
        *,
        monitor: AgentCallMonitor | None = None,
        memory: MemorySearch | None = None,
        prefetch: Executor | None = None,
        foreground: Executor | None = None,
        scene_wait_seconds: float | None = None,
    ) -> None:
        """Use the game database for atomic checkpoint receipts on both dialects."""
        self.engine = engine
        self.graph = graph
        self.monitor = monitor
        self.memory = memory
        self.prefetch = prefetch
        # The player's own steps run here so a stuck step can be abandoned after the wait.
        self.foreground = foreground
        self.scene_wait_seconds = scene_wait_seconds
        self._pending: dict[UUID, Future[None]] = {}
        # Re-entrant: an inline executor (tests) runs a write-ahead job while the lock is held.
        self._lock = threading.RLock()
        # Work being computed right now (a player's request or the next turn written ahead).
        self._inflight: dict[UUID, threading.Event] = {}
        # Choice analyses still running in the background, by session.
        self._analyses: dict[UUID, Future[None]] = {}

    def write_next_turn(self, job: Callable[[], object], key: UUID) -> None:
        """Run the player's next plain advance in the background so its line is ready."""
        if self.graph is None or self.prefetch is None:
            return
        with self._lock:
            running = self._pending.get(key)
            if running is not None and not running.done():
                return
            self._pending[key] = self.prefetch.submit(_quietly, job, key)

    def analyze_later(self, session_id: UUID, progress: GeneratedSceneProgress) -> None:
        """Score a committed scene's queued choice without making the next scene wait."""
        if self.graph is None or progress.analysis_status != "queued":
            return
        if self.prefetch is None:
            self._record_analysis(session_id, progress)
            return
        with self._lock:
            self._analyses[session_id] = self.prefetch.submit(
                self._record_analysis_quietly, session_id, progress
            )

    def wait_for_analysis(self, session_id: UUID) -> None:
        """Wait for the session's background analysis before a step that reads its score."""
        with self._lock:
            running = self._analyses.get(session_id)
        if running is None:
            return
        try:
            running.result(timeout=ANALYSIS_WAIT_SECONDS)
        except TimeoutError:
            logger.warning("choice analysis not ready session=%s", session_id)

    def _record_analysis_quietly(self, session_id: UUID, progress: GeneratedSceneProgress) -> None:
        try:
            self._record_analysis(session_id, progress)
        except Exception:
            # Losing one analysis only means this choice moves no score.
            logger.exception("choice analysis failed session=%s", session_id)

    def _record_analysis(self, session_id: UUID, progress: GeneratedSceneProgress) -> None:
        current_session.set(session_id)
        services = SceneRuntime(
            session_id=session_id,
            scene_id=progress.scene.authored.scene_id,
            monitor=self.monitor,
        )
        scored = self.graph.analyze(progress, services)
        with self.engine.begin() as connection:
            # Take the session's row lock so event numbering never races a player's step.
            connection.execute(
                update(game_sessions)
                .where(game_sessions.c.id == session_id)
                .values(revision=game_sessions.c.revision)
            )
            HistoryWriter(connection, session_id).record_analysis(scored, progress)
        logger.info(
            "choice analysis recorded session=%s scene=%s status=%s",
            session_id,
            progress.scene.authored.scene_id,
            scored.analysis_status,
        )

    def write_ahead(
        self, session_id: UUID, scenario_id: UUID, timeline: Timeline, cursor: Cursor
    ) -> None:
        """Let the Director write the next generated scene while the player is still playing."""
        if self.graph is None or self.prefetch is None:
            return
        upcoming = None
        if cursor.interlude is not None:
            # Write the scene the story resumes at while the interlude is being read.
            interlude = cursor.interlude
            resumed = timeline.enter(cursor, interlude.resume_event_id, interlude.resume_step)
            cursor = resumed.cursor
            if timeline.marker(cursor) is not None and not cursor.ended:
                upcoming = cursor
        upcoming = upcoming or timeline.next_marker(cursor)
        if upcoming is None:
            return
        thread_id = scene_thread(session_id, upcoming)
        with self._lock:
            running = self._pending.get(thread_id)
            if (running is not None and not running.done()) or self._written(thread_id):
                return
            request = GenerationRequest(session_id, scenario_id, 0, timeline, upcoming)
            self._pending[thread_id] = self.prefetch.submit(self._write_scene, request, thread_id)

    def wait_for_prefetch(self) -> None:
        """Block until every background Director draft has finished (tests and shutdown)."""
        with self._lock:
            running = list(self._pending.values())
        for future in running:
            future.result(timeout=PREFETCH_WAIT_SECONDS)

    def _write_scene(self, request: GenerationRequest, thread_id: UUID) -> None:
        current_session.set(request.session_id)
        try:
            progress = self._initial_progress(request, thread_id)
            services = SceneRuntime(
                session_id=request.session_id,
                scene_id=progress.scene.authored.scene_id,
                monitor=self.monitor,
            )
            scratch = f"{thread_id}/prefetch/{uuid4()}"
            directed = self.graph.direct(progress, thread_id=scratch, services=services)
            self.graph.graph.checkpointer.delete_thread(scratch)
            if directed.directive is None:
                return
            basis = {name: item.hidden_affection for name, item in progress.characters.items()}
            payload = {"basis": basis, "progress": directed.model_dump(mode="json")}
            self._store(_prefetch_key(thread_id), payload)
            logger.info(
                "director prefetch ready request_id=%s scene=%s",
                thread_id,
                progress.scene.authored.scene_id,
            )
        except Exception:
            # A failed early draft only costs the normal on-entry generation.
            logger.exception("director prefetch failed request_id=%s", thread_id)

    def _written(self, thread_id: UUID) -> bool:
        with self.engine.connect() as connection:
            return (
                connection.execute(
                    select(generated_scene_work.c.id).where(
                        generated_scene_work.c.id == _prefetch_key(thread_id)
                    )
                ).scalar_one_or_none()
                is not None
            )

    def _prefetched(
        self, thread_id: UUID, progress: GeneratedSceneProgress
    ) -> GeneratedSceneProgress | None:
        """Use the early draft when the record report has not changed the scene's premise."""
        with self._lock:
            running = self._pending.pop(thread_id, None)
        if running is not None:
            running.result(timeout=PREFETCH_WAIT_SECONDS)
        with self.engine.connect() as connection:
            payload = connection.execute(
                select(generated_scene_work.c.payload).where(
                    generated_scene_work.c.id == _prefetch_key(thread_id)
                )
            ).scalar_one_or_none()
        if payload is None:
            return None
        early = GeneratedSceneProgress.model_validate(payload["progress"])
        if (early.scene.authored.objective, early.scene.authored.given_names) != (
            progress.scene.authored.objective,
            progress.scene.authored.given_names,
        ):
            # The player named something (the app, ...) after the early draft was written.
            logger.info("director prefetch stale request_id=%s objective changed", thread_id)
            return None
        logger.info("director prefetch reused request_id=%s", thread_id)
        # The Director wrote ahead; dialogue blocks still read the latest lines of play.
        # Scores moved since then (an evening choice is +2): keep the written scene, but its
        # lines are played with today's scores, record report and recap.
        fresh = progress.scene.authored
        scene = early.scene.model_copy(
            update={
                "authored": early.scene.authored.model_copy(
                    update={"recap": fresh.recap, "report": fresh.report}
                )
            }
        )
        return early.model_copy(
            update={"run_id": thread_id, "characters": progress.characters, "scene": scene}
        )

    def _store(self, work_id: UUID, payload: dict) -> dict:
        insert = sqlite_insert if self.engine.dialect.name == "sqlite" else pg_insert
        with self.engine.begin() as connection:
            statement = insert(generated_scene_work).values(id=work_id, payload=payload)
            connection.execute(statement.on_conflict_do_nothing(index_elements=["id"]))
            return connection.execute(
                select(generated_scene_work.c.payload).where(generated_scene_work.c.id == work_id)
            ).scalar_one()

    def prepare_now(self, request: GenerationRequest) -> GeneratedWork:
        """
        Prepare a step the player is waiting for, within the scene wait.

        Raises GenerationUnavailableError when the model is out of retries, fails in another
        way, or the step takes longer than the wait (the work keeps running and is kept).
        """
        if self.foreground is None or self.scene_wait_seconds is None:
            return self._unavailable_as_error(request)
        future = self.foreground.submit(self._unavailable_as_error, request)
        try:
            return future.result(timeout=self.scene_wait_seconds)
        except TimeoutError:
            category = "scene_timeout"
            raise GenerationUnavailableError(category) from None

    def _unavailable_as_error(self, request: GenerationRequest) -> GeneratedWork:
        try:
            return self.prepare(request)
        except InvalidMoveError:
            raise
        except ModelUnavailableError as error:
            raise GenerationUnavailableError(error.category) from error
        except Exception as error:
            logger.exception("generation failed session=%s", request.session_id)
            category = "llm_other"
            raise GenerationUnavailableError(category) from error

    def prepare(self, request: GenerationRequest) -> GeneratedWork:
        """Resolve a stable operation key and persist the first ready result."""
        token = current_session.set(request.session_id)
        try:
            return self._prepare(request)
        finally:
            current_session.reset(token)

    def _prepare(self, request: GenerationRequest) -> GeneratedWork:
        cursor = request.cursor
        previous = cursor.generated
        _validate_command(cursor, request.choice, request.chat)
        thread_id = previous.thread_id if previous else scene_thread(request.session_id, cursor)
        work_id = uuid5(
            thread_id, f"{request.revision}:{request.choice or ''}:{request.chat or ''}"
        )
        ready = self._ready(work_id)
        if ready is not None:
            return GeneratedWork(work_id, ready)
        if self.graph is None:
            raise InvalidMoveError(MoveError.GENERATED_DIALOGUE_UNAVAILABLE)
        # If the same work is already being written (ahead or by a retry), wait for it.
        with self._lock:
            running = self._inflight.get(work_id)
            if running is None:
                self._inflight[work_id] = threading.Event()
        if running is not None:
            running.wait(timeout=PREFETCH_WAIT_SECONDS)
            ready = self._ready(work_id)
            if ready is not None:
                return GeneratedWork(work_id, ready)
            return self._compute(request, work_id, thread_id, previous)
        try:
            return self._compute(request, work_id, thread_id, previous)
        finally:
            with self._lock:
                self._inflight.pop(work_id).set()

    def _compute(
        self,
        request: GenerationRequest,
        work_id: UUID,
        thread_id: UUID,
        previous: GeneratedPosition | None,
    ) -> GeneratedWork:
        progress = (
            self._resume_progress(request.session_id, previous.progress)
            if previous is not None
            else self._initial_progress(request, thread_id)
        )
        early = self._prefetched(thread_id, progress) if previous is None else None
        if early is not None:
            ready = GeneratedPosition(thread_id=thread_id, beat="intro", progress=early)
            payload = self._store(work_id, ready.model_dump(mode="json"))
            return GeneratedWork(work_id, GeneratedPosition.model_validate(payload))
        # Each contender gets isolated native checkpoints. The receipt selects one result.
        attempt = f"{thread_id}/{work_id}/{uuid4()}"
        services = SceneRuntime(
            session_id=request.session_id,
            scene_id=progress.scene.authored.scene_id,
            monitor=self.monitor,
            recall=self.memory.recall if self.memory is not None else None,
            defer_analysis=self.prefetch is not None,
        )
        step = self.graph.advance_visible(
            progress,
            thread_id=attempt,
            choice=request.choice,
            services=services,
            chat=request.chat,
        )
        if step.pending_choice is not None:
            beat = "choice"
        elif progress.draft is None:
            beat = "intro"
        elif step.progress.completed:
            beat = previous.beat
        else:
            beat = "turn"
        candidate = GeneratedPosition(thread_id=thread_id, beat=beat, progress=step.progress)
        payload = self._store(work_id, candidate.model_dump(mode="json"))
        self.graph.graph.checkpointer.delete_thread(attempt)
        return GeneratedWork(work_id, GeneratedPosition.model_validate(payload))

    def _ready(self, work_id: UUID) -> GeneratedPosition | None:
        with self.engine.connect() as connection:
            payload = connection.execute(
                select(generated_scene_work.c.payload).where(generated_scene_work.c.id == work_id)
            ).scalar_one_or_none()
        return GeneratedPosition.model_validate(payload) if payload is not None else None

    def _resume_progress(
        self, session_id: UUID, progress: GeneratedSceneProgress
    ) -> GeneratedSceneProgress:
        # Entering a generated scene prepares its intro before the previous authored step commits.
        # Refresh the authoritative score before the generated scene can perform a turn.
        if (
            progress.opening is not None
            or progress.reaction is not None
            or progress.phase != "opening"
        ):
            return progress
        with self.engine.connect() as connection:
            rows = connection.execute(
                select(character_states.c.name, character_states.c.hidden_affection).where(
                    character_states.c.session_id == session_id,
                )
            )
            scores = {row.name: float(row.hidden_affection or STARTING_AFFECTION) for row in rows}
        return progress.model_copy(
            update={
                "characters": {
                    name: character.model_copy(
                        update={"hidden_affection": scores.get(name, STARTING_AFFECTION)}
                    )
                    for name, character in progress.characters.items()
                }
            }
        )

    def _initial_progress(
        self, request: GenerationRequest, thread_id: UUID
    ) -> GeneratedSceneProgress:
        event = request.timeline.by_id[request.cursor.event_id]
        marker = request.timeline.marker(request.cursor)
        with self.engine.connect() as connection:
            catalog = AssetCatalog.model_validate(
                connection.execute(
                    select(scenario_asset_catalogs.c.catalog).where(
                        scenario_asset_catalogs.c.scenario_id == request.scenario_id
                    )
                ).scalar_one()
            )
            rows = connection.execute(
                select(character_states).where(character_states.c.session_id == request.session_id)
            ).all()
            observations = connection.execute(
                select(
                    character_states.c.name,
                    game_events.c.id,
                    game_events.c.payload,
                    game_events.c.scene_run_id,
                    character_memories.c.known_fact,
                )
                .select_from(
                    event_observers.join(
                        character_states,
                        event_observers.c.character_state_id == character_states.c.id,
                    )
                    .join(game_events, event_observers.c.event_id == game_events.c.id)
                    .outerjoin(character_memories)
                )
                .where(event_observers.c.session_id == request.session_id)
                .order_by(game_events.c.sequence.desc())
            ).all()
            shown = connection.execute(
                select(game_events.c.type, game_events.c.payload)
                .where(
                    game_events.c.session_id == request.session_id,
                    game_events.c.type.in_(("narration", "dialogue", "choice_confirmed")),
                )
                .order_by(game_events.c.sequence.desc())
                .limit(RECAP_LINES * 2)
            ).all()
            given_names = connection.execute(
                select(game_sessions.c.given_names).where(game_sessions.c.id == request.session_id)
            ).scalar_one_or_none()
            analyses = connection.execute(
                select(game_events.c.payload)
                .where(
                    game_events.c.session_id == request.session_id,
                    game_events.c.type == "choice_analysis",
                )
                .order_by(game_events.c.sequence.desc())
            ).all()
        by_name = {row.name: row for row in rows}
        recap = _with_preceding(_recap(shown), event, request.cursor.step_index)
        report = _record_report(request, event, by_name, observations, analyses)
        incidents = _incidents(analyses)
        characters = {}
        for name in event.content.character_ids:
            prior = by_name.get(name)
            hurt_ids = {event_id for event_id, _ in incidents.get(name, [])}
            recent = [
                KnownEvent(event_id=row.id, known_fact=text)
                for row in observations
                if row.name == name
                and row.id not in hurt_ids
                and (text := row.payload.get("text") or row.payload.get("label") or row.known_fact)
            ]
            characters[name] = DialogueCharacter(
                persona=marker.personas.get(name, name),
                emotion=Emotion(kind=prior.emotion_kind, intensity=prior.emotion_intensity)
                if prior
                else Emotion(kind="neutral", intensity=0),
                hidden_affection=_entry_score(request, name, prior),
                expressions=catalog.characters[name],
                recent_events=[
                    *(
                        KnownEvent(event_id=event_id, known_fact=f"지난 만남에서 있었던 일: {text}")
                        for event_id, text in incidents.get(name, [])
                    ),
                    *reversed(recent[:12]),
                ],
            )
        scene = _named(_scene_input(event, marker, catalog, characters), given_names)
        day = event.date.isoformat()
        scene = _with_venue(scene, event, request.cursor.venues.get(day), catalog)
        wardrobe = request.cursor.wardrobe
        outfits = {
            name: choices
            for name in event.content.character_ids
            if (choices := options(name, wardrobe, day, event.content.background_id))
        }
        scene = scene.model_copy(
            update={
                "authored": scene.authored.model_copy(update={"recap": recap, "report": report}),
                "outfits": outfits,
                "outfit_tags": {
                    name: described(name, choices) for name, choices in outfits.items()
                },
                "hide_identity": event.date < date(event.date.year, *REVEAL)
                and "minjae" not in event.content.character_ids,
                "last_beat": not any(
                    isinstance(step, GenerateDialogue)
                    for step in event.content.steps[request.cursor.step_index + 1 :]
                ),
                "follows_beat": any(
                    isinstance(step, GenerateDialogue)
                    for step in event.content.steps[: request.cursor.step_index]
                ),
                "next_line": _next_line(event, request.cursor.step_index),
            }
        )
        return GeneratedSceneProgress(run_id=thread_id, scene=scene, characters=characters)


def _next_line(event: ScenarioEvent, index: int) -> str | None:
    """Find the authored narration or line that follows a generated beat, if one comes next."""
    for step in event.content.steps[index + 1 :]:
        if isinstance(step, GenerateDialogue):
            return None
        if isinstance(step, (Narration, Dialogue)):
            return step.text
    return None


RECAP_LINES = 10
REPORT_INCIDENTS = 3
REPORT_MEMORIES = 3
REPORT_REASONS = 2
HEROINE_IDS = ("heroine_a", "heroine_b", "heroine_c")
CHRISTMAS = (12, 25)
# 율 tells the chosen heroine who he is on 12/23 (reveal_* scenes).
REVEAL = (12, 23)


def _stage(affection: float) -> str:
    """Name the relationship stage on the -2..10 scale (couple at 8)."""
    if affection < 0:
        return "서먹함(호감 음수)"
    if affection < 3:  # noqa: PLR2004 - stage bounds of the 설정집 scale.
        return "아는 사이"
    if affection < 6:  # noqa: PLR2004
        return "호감"
    if not qualifies_for_couple(affection):
        return "설렘(고백 직전 단계)"
    return "커플 가능(고백 수락 기준 이상)"


def _record_report(
    request: GenerationRequest,
    event: ScenarioEvent,
    states: dict[str, Row],
    observations: list[Row],
    analyses: list[Row],
) -> RecordReport:
    """
    Gather the record for the Director: affection stage, meetings, memories and reasons.

    Built from the game record in code, so planning gets no extra model call or delay.
    """
    heroines = []
    for name in HEROINE_IDS:
        state = states.get(name)
        affection = _entry_score(request, name, state)
        seen = [row for row in observations if row.name == name]
        meetings = len({row.scene_run_id for row in seen})
        memories = list(dict.fromkeys(row.known_fact for row in seen if row.known_fact))[
            :REPORT_MEMORIES
        ]
        hurt = [text for _, text in _incidents(analyses).get(name, [])]
        reasons = [
            proposal["reason"]
            for row in analyses
            if (proposal := (row.payload or {}).get("proposal"))
            and name in proposal.get("affection_delta_proposal", {})
            and proposal.get("reason")
        ][:REPORT_REASONS]
        heroines.append(
            HeroineReport(
                character_id=name,
                affection=affection,
                stage=_stage(affection),
                meetings=meetings,
                memories=memories,
                recent_reasons=reasons,
                incidents=hurt,
            )
        )
    christmas = date(event.date.year, *CHRISTMAS)
    return RecordReport(heroines=heroines, days_until_christmas=(christmas - event.date).days)


def _incidents(analyses: list[Row]) -> dict[str, list[tuple[UUID, str]]]:
    """
    Collect the choices that hurt a heroine (a negative analysed change), oldest first.

    Kept for the whole game so a later meeting still remembers rude words.
    """
    found: dict[str, list[tuple[UUID, str]]] = {}
    for row in analyses:  # newest first
        payload = row.payload or {}
        proposal = payload.get("proposal") or {}
        reason = proposal.get("reason")
        if not reason or not payload.get("choice_event_id"):
            continue
        said = payload.get("label")
        text = f"율이 '{said}'라고 했다. {reason}" if said else reason
        for name, delta in proposal.get("affection_delta_proposal", {}).items():
            if delta < 0 and len(found.setdefault(name, [])) < REPORT_INCIDENTS:
                found[name].append((UUID(payload["choice_event_id"]), text))
    return {name: list(reversed(items)) for name, items in found.items()}


def _recap_line(kind: str, payload: dict) -> str | None:
    text = payload.get("text")
    if kind == "dialogue" and payload.get("speaker_id") and text:
        return f"{payload['speaker_id']}: {text}"
    if kind == "narration" and text:
        return f"내레이션: {text}"
    if kind == "choice_confirmed" and payload.get("label"):
        return f"율의 선택: {payload['label']}"
    return None


def _recap(shown: list[Row]) -> list[str]:
    """
    Summarise the play so far from the game record for the Director, writer and block planner.

    Keeps the last narration, lines and choices the player saw, oldest first. Narration is
    included so no agent tells again what the narration already showed.
    """
    lines = []
    for row in shown:  # newest first
        line = _recap_line(row.type, row.payload)
        if line is not None:
            lines.append(line)
        if len(lines) == RECAP_LINES:
            break
    return list(reversed(lines))


def _with_preceding(recap: list[str], event: ScenarioEvent, index: int) -> list[str]:
    """
    Add the fixed lines just before this generated beat, even if not shown yet.

    The Director writes a scene ahead, before the player has read the authored lines in front
    of it; without them the writer told the same moment again.
    """
    start = max(
        (
            offset + 1
            for offset, step in enumerate(event.content.steps[:index])
            if isinstance(step, GenerateDialogue)
        ),
        default=0,
    )
    preceding = [
        line
        for step in event.content.steps[start:index]
        if (line := _recap_line(step.type, step.model_dump(mode="json"))) is not None
    ]
    missing = [line for line in preceding if line not in recap]
    return [*recap, *missing][-RECAP_LINES:]


def _entry_score(request: GenerationRequest, name: str, prior: Row | None) -> float:
    """Score the cast with results that commit together with this scene entry."""
    if name in request.scores:
        return request.scores[name]
    stored = float(prior.hidden_affection or STARTING_AFFECTION) if prior else STARTING_AFFECTION
    delta = request.deltas.get(name)
    return apply_affection(stored, delta) if delta else stored


def _quietly(job: Callable[[], object], key: UUID) -> None:
    """Run a write-ahead job; a failure only costs the normal on-demand generation."""
    try:
        job()
        logger.info("next turn ready key=%s", key)
    except Exception:
        logger.exception("next turn write-ahead failed key=%s", key)


def _prefetch_key(thread_id: UUID) -> UUID:
    return uuid5(thread_id, "director-prefetch")


def _with_venue(
    scene: GeneratedSceneInput,
    event: ScenarioEvent,
    chosen: str | None,
    catalog: AssetCatalog,
) -> GeneratedSceneInput:
    """Open a venue scene's place to the screenwriter, or keep the place chosen today."""
    venue = event.content.venue
    if venue is None:
        return scene
    if chosen is not None:
        return scene.model_copy(
            update={
                "background_id": chosen,
                "authored": scene.authored.model_copy(update={"background_id": chosen}),
            }
        )
    places = venue_backgrounds(venue, catalog.backgrounds)
    if not places:
        return scene
    return scene.model_copy(
        update={
            "background_id": None,
            "authored": scene.authored.model_copy(update={"background_id": None, "venues": places}),
            "fallback": scene.fallback.model_copy(
                update={"background_id": event.content.background_id}
            ),
        }
    )


def _named(scene: GeneratedSceneInput, names: dict[str, str] | None) -> GeneratedSceneInput:
    """
    Tell the agents the player's names (the app, ...) while they keep writing placeholders.

    The objective and lines keep ``{앱이름}``; the client shows the player's name with fitting
    particles. Writing the name out let the model shorten or "correct" it (오빠달려 -> 달리).
    An early draft written before the player named something is not reused (_prefetched).
    """
    notes = given_name_notes(names)
    used = {key: value for key, value in notes.items() if key in scene.authored.objective}
    if not used:
        return scene
    return scene.model_copy(
        update={
            "authored": scene.authored.model_copy(update={"given_names": used}),
        }
    )


def _scene_input(
    event: ScenarioEvent,
    marker: GenerateDialogue,
    catalog: AssetCatalog,
    characters: dict[str, DialogueCharacter],
) -> GeneratedSceneInput:
    decision = marker.decision
    if decision is not None:
        fallback_decision = DecisionProposal(
            name=decision.name, prompt=decision.prompt, choices=decision.choices
        )
    elif marker.player_input is not None:
        fallback_decision = _generic_decision(event.name)
    else:
        fallback_decision = None
    fallback = SceneDraftProposal(
        narration=marker.fallback_narration or marker.objective,
        decision=fallback_decision,
        player_input="chat" if marker.player_input == "chat" else "choice",
    )
    return GeneratedSceneInput(
        authored=ScenePlanInput(
            scene_id=event.name,
            game_date=event.date,
            objective=marker.objective,
            character_ids=event.content.character_ids,
            required_events=[fact.name for fact in marker.required_facts],
            turn_limit=marker.turn_limit,
            background_id=event.content.background_id,
            backgrounds=sorted(catalog.backgrounds),
        ),
        characters=characters,
        catalog=catalog,
        fallback=fallback,
        background_id=event.content.background_id,
        bgm_id=event.content.bgm_id,
        use_published_choices=decision is not None and marker.player_input != "director",
        required_facts=marker.required_facts,
        player_input=marker.player_input or "choice",
        opening_turns=marker.opening_turns,
        reaction_turns=marker.reaction_turns,
    )


def _generic_decision(scene: str) -> DecisionProposal:
    """Offer a safe player turn when the Director's own options are unusable."""
    return DecisionProposal(
        name=f"{scene}_turn",
        prompt="어떻게 할까?",
        choices=[
            Option(name="honest", label="솔직하게 마음을 말한다."),
            Option(name="joke", label="가볍게 농담으로 넘긴다."),
            Option(name="listen", label="상대의 이야기를 조용히 듣는다."),
        ],
    )


def _validate_command(cursor: Cursor, choice: str | None, chat: str | None = None) -> None:
    if cursor.ended:
        raise InvalidMoveError(MoveError.CHOICE_NOT_PENDING if choice else MoveError.CANNOT_ADVANCE)
    current = cursor.generated
    if current is not None and current.beat == "choice":
        if choice is None:
            raise InvalidMoveError(MoveError.CANNOT_ADVANCE)
        draft = current.progress.draft
        if draft.player_input == "chat":
            if choice != CHAT_CHOICE or not chat:
                raise InvalidMoveError(MoveError.INVALID_CHOICE)
        elif chat is not None or choice not in {option.name for option in draft.decision.choices}:
            raise InvalidMoveError(MoveError.INVALID_CHOICE)
    elif choice is not None:
        raise InvalidMoveError(MoveError.CHOICE_NOT_PENDING)

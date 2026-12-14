"""Prepare one generated scene step without holding a session transaction."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from uuid import UUID, uuid4, uuid5

import psycopg
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from sqlalchemy import URL, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine

from app.affection import STARTING_AFFECTION, generated_relationship
from app.agent_monitor import AgentCallMonitor
from app.agents.dialogue_block import DialogueCharacter
from app.agents.model import OpenAIProposalModel
from app.agents.runtime import SceneRuntime
from app.agents.scene_graph import GeneratedSceneGraph
from app.agents.scene_state import GeneratedPosition, GeneratedSceneInput, GeneratedSceneProgress
from app.agents.schemas import (
    DecisionProposal,
    Emotion,
    KnownEvent,
    SceneDraftProposal,
    ScenePlanInput,
)
from app.memory import MemorySearch
from app.scenario_content import AssetCatalog, GenerateDialogue
from app.scenario_runtime import Cursor, InvalidMoveError, MoveError, ScenarioEvent, Timeline
from app.schema import (
    character_memories,
    character_states,
    event_observers,
    game_events,
    generated_scene_work,
    scenario_asset_catalogs,
)
from app.settings import Settings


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
    with psycopg.connect(
        dsn,
        autocommit=True,
        prepare_threshold=0,
        row_factory=dict_row,
        options="-c search_path=game",
    ) as connection:
        saver = PostgresSaver(connection)
        connection.execute("SELECT pg_advisory_lock(581237442911)")
        try:
            saver.setup()
        finally:
            connection.execute("SELECT pg_advisory_unlock(581237442911)")
        yield GeneratedSceneGraph(
            model, checkpointer=saver, relationship_policy=generated_relationship
        )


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


class GenerationService:
    """Share ready work across retries while isolating concurrent graph attempts."""

    def __init__(
        self,
        engine: Engine,
        graph: GeneratedSceneGraph | None,
        *,
        monitor: AgentCallMonitor | None = None,
        memory: MemorySearch | None = None,
    ) -> None:
        """Use the game database for atomic checkpoint receipts on both dialects."""
        self.engine = engine
        self.graph = graph
        self.monitor = monitor
        self.memory = memory

    def prepare(self, request: GenerationRequest) -> GeneratedWork:
        """Resolve a stable operation key and persist the first ready result."""
        cursor = request.cursor
        previous = cursor.generated
        _validate_command(cursor, request.choice)
        thread_id = (
            previous.thread_id
            if previous
            else uuid5(request.session_id, f"{cursor.event_id}:{cursor.step_index}")
        )
        work_id = uuid5(thread_id, f"{request.revision}:{request.choice or ''}")
        ready = self._ready(work_id)
        if ready is not None:
            return GeneratedWork(work_id, ready)
        if self.graph is None:
            raise InvalidMoveError(MoveError.GENERATED_DIALOGUE_UNAVAILABLE)
        progress = (
            self._resume_progress(request.session_id, previous.progress)
            if previous is not None
            else self._initial_progress(request, thread_id)
        )
        # Each contender gets isolated native checkpoints. The receipt selects one result.
        attempt = f"{thread_id}/{work_id}/{uuid4()}"
        services = SceneRuntime(
            session_id=request.session_id,
            scene_id=progress.scene.authored.scene_id,
            monitor=self.monitor,
            recall=self.memory.recall if self.memory is not None else None,
        )
        step = self.graph.advance_visible(
            progress, thread_id=attempt, choice=request.choice, services=services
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
        insert = sqlite_insert if self.engine.dialect.name == "sqlite" else pg_insert
        with self.engine.begin() as connection:
            statement = insert(generated_scene_work).values(
                id=work_id, payload=candidate.model_dump(mode="json")
            )
            connection.execute(statement.on_conflict_do_nothing(index_elements=["id"]))
            payload = connection.execute(
                select(generated_scene_work.c.payload).where(generated_scene_work.c.id == work_id)
            ).scalar_one()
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
        by_name = {row.name: row for row in rows}
        characters = {}
        for name in event.content.character_ids:
            prior = by_name.get(name)
            recent = [
                KnownEvent(event_id=row.id, known_fact=text)
                for row in observations
                if row.name == name
                and (text := row.payload.get("text") or row.payload.get("label") or row.known_fact)
            ]
            characters[name] = DialogueCharacter(
                persona=marker.personas.get(name, name),
                emotion=Emotion(kind=prior.emotion_kind, intensity=prior.emotion_intensity)
                if prior
                else Emotion(kind="neutral", intensity=0),
                hidden_affection=float(prior.hidden_affection or STARTING_AFFECTION)
                if prior
                else STARTING_AFFECTION,
                expressions=catalog.characters[name],
                recent_events=list(reversed(recent[:12])),
            )
        scene = _scene_input(event, marker, catalog, characters)
        return GeneratedSceneProgress(run_id=thread_id, scene=scene, characters=characters)


def _scene_input(
    event: ScenarioEvent,
    marker: GenerateDialogue,
    catalog: AssetCatalog,
    characters: dict[str, DialogueCharacter],
) -> GeneratedSceneInput:
    decision = marker.decision
    fallback = SceneDraftProposal(
        narration=marker.fallback_narration or marker.objective,
        decision=DecisionProposal(
            name=decision.name, prompt=decision.prompt, choices=decision.choices
        )
        if decision is not None
        else None,
    )
    return GeneratedSceneInput(
        authored=ScenePlanInput(
            scene_id=event.name,
            game_date=event.date,
            objective=marker.objective,
            character_ids=event.content.character_ids,
            required_events=[fact.name for fact in marker.required_facts],
            turn_limit=marker.turn_limit,
        ),
        characters=characters,
        catalog=catalog,
        fallback=fallback,
        background_id=event.content.background_id,
        bgm_id=event.content.bgm_id,
        use_published_choices=True,
        required_facts=marker.required_facts,
    )


def _validate_command(cursor: Cursor, choice: str | None) -> None:
    if cursor.ended:
        raise InvalidMoveError(MoveError.CHOICE_NOT_PENDING if choice else MoveError.CANNOT_ADVANCE)
    current = cursor.generated
    if current is not None and current.beat == "choice":
        if choice is None:
            raise InvalidMoveError(MoveError.CANNOT_ADVANCE)
        if choice not in {option.name for option in current.progress.draft.decision.choices}:
            raise InvalidMoveError(MoveError.INVALID_CHOICE)
    elif choice is not None:
        raise InvalidMoveError(MoveError.CHOICE_NOT_PENDING)

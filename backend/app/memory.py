"""Retrieve one Actor's long-term memories using scoped vector search."""

import logging
from collections.abc import Sequence
from math import dist, isfinite, sqrt
from typing import Protocol
from uuid import UUID, uuid4

from langchain_openai import OpenAIEmbeddings
from sqlalchemy import and_, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Connection, Engine, Row

from app.agents.runtime import SceneRuntime
from app.agents.scene_state import GeneratedSceneProgress
from app.agents.schemas import KnownEvent
from app.schema import (
    character_memories,
    character_states,
    event_observers,
    game_events,
    memory_embeddings,
)
from app.settings import Settings

MEMORY_LIMIT = 3
INDEX_BATCH = 32
logger = logging.getLogger(__name__)
MINIMUM_IMPORTANCE = 0.7


def store_memories(connection: Connection, rows: list[dict]) -> None:
    """Write one memory per confirmed observation in the game transaction."""
    if rows:
        writer = sqlite_insert if connection.dialect.name == "sqlite" else pg_insert
        statement = writer(character_memories).values(rows)
        connection.execute(statement.on_conflict_do_nothing(index_elements=["observer_id"]))


def remember_choice(
    connection: Connection, session_id: UUID, progress: GeneratedSceneProgress
) -> None:
    """Save the confirmed choice and reaction evidence for their actual observers."""
    analysis = progress.analysis
    choice = progress.choice
    if analysis is None or choice is None or analysis.memory_importance < MINIMUM_IMPORTANCE:
        return
    turns = progress.reaction.turns if progress.reaction is not None else []
    emotions = {}
    for turn in turns:
        change = turn.emotion_change
        if change is not None:
            emotions[(change.trigger_event_id, turn.line.speaker_id)] = {
                "kind": change.kind,
                "intensity": change.intensity,
            }
    rows = connection.execute(
        select(
            event_observers.c.id,
            event_observers.c.event_id,
            event_observers.c.observation_type,
            character_states.c.name,
            game_events.c.type,
            game_events.c.payload,
        )
        .select_from(
            event_observers.join(game_events, event_observers.c.event_id == game_events.c.id).join(
                character_states, event_observers.c.character_state_id == character_states.c.id
            )
        )
        .where(
            event_observers.c.session_id == session_id,
            event_observers.c.event_id.in_({choice.event_id, analysis.event_id}),
        )
    )
    store_memories(
        connection,
        [
            {
                "id": uuid4(),
                "observer_id": row.id,
                "known_fact": _observed_fact(row),
                "interpretation": None,
                "importance": analysis.memory_importance,
                "emotion_at_event": emotions.get((row.event_id, row.name)),
            }
            for row in rows
        ],
    )


def _observed_fact(row: Row) -> str:
    if row.type == "choice_confirmed":
        return f"플레이어가 한 행동을 봤다. {row.payload['label']}"
    if row.observation_type == "experienced":
        return f"내가 한 말: {row.payload['text']}"
    return f"{row.payload['speaker_id']}의 말: {row.payload['text']}"


class EmbeddingModel(Protocol):
    """The embedding operations required for indexing and retrieval."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Encode memories for storage."""

    def embed_query(self, text: str) -> list[float]:
        """Encode the current scene and its recent observations."""


def configured_embeddings(settings: Settings) -> EmbeddingModel | None:
    """Use the same configured provider credentials as the chat model."""
    if settings.openai_api_key is None or not settings.openai_embedding_model.strip():
        return None
    return OpenAIEmbeddings(
        api_key=settings.openai_api_key, model=settings.openai_embedding_model, max_retries=0
    )


_scoped_memories = (
    character_memories.join(event_observers)
    .join(character_states, event_observers.c.character_state_id == character_states.c.id)
    .join(game_events, event_observers.c.event_id == game_events.c.id)
)


class MemorySearch:
    """Index confirmed memories lazily, then find the nearest ones for the current Actor."""

    def __init__(self, engine: Engine, embeddings: EmbeddingModel, model: str) -> None:
        """Keep the embedding model injectable for local and integration tests."""
        self.engine = engine
        self.embeddings = embeddings
        self.model = model

    def recall(self, runtime: SceneRuntime, character_id: str, query: str) -> list[KnownEvent]:
        """Return up to three memories, with recent observations available on failure."""
        try:
            return self._recall(runtime, character_id, query)
        except Exception as error:  # noqa: BLE001 - Optional retrieval must never block a turn.
            logger.warning("Memory lookup unavailable (%s)", type(error).__name__)
            return []

    def _recall(self, runtime: SceneRuntime, character_id: str, query: str) -> list[KnownEvent]:
        scope = and_(
            event_observers.c.session_id == runtime.session_id,
            character_states.c.name == character_id,
        )
        with self.engine.connect() as connection:
            has_memories = connection.execute(
                select(character_memories.c.id).select_from(_scoped_memories).where(scope).limit(1)
            ).scalar_one_or_none()
        if has_memories is None:
            return []
        with runtime.track("memory", "embed_query", character_id=character_id):
            query_vector = _normalized(self.embeddings.embed_query(query))
        dimensions = len(query_vector)
        matching_index = and_(
            memory_embeddings.c.memory_id == character_memories.c.id,
            memory_embeddings.c.model == self.model,
            memory_embeddings.c.dimensions == dimensions,
        )
        with self.engine.connect() as connection:
            missing = connection.execute(
                select(character_memories.c.id, character_memories.c.known_fact)
                .select_from(_scoped_memories.outerjoin(memory_embeddings, matching_index))
                .where(scope, memory_embeddings.c.id.is_(None))
                .order_by(game_events.c.sequence.desc(), character_memories.c.id)
                .limit(INDEX_BATCH)
            ).all()
        if missing:
            with runtime.track("memory", "embed_memories", character_id=character_id):
                vectors = self.embeddings.embed_documents([row.known_fact for row in missing])
            self._index([row.id for row in missing], vectors, dimensions)

        importance = func.coalesce(character_memories.c.importance, 0)
        statement = (
            select(
                event_observers.c.event_id,
                character_memories.c.known_fact,
                character_memories.c.interpretation,
                importance.label("importance"),
                game_events.c.sequence,
                memory_embeddings.c.embedding,
            )
            .select_from(_scoped_memories.join(memory_embeddings, matching_index))
            .where(scope)
        )
        with self.engine.connect() as connection:
            if self.engine.dialect.name == "postgresql":
                rows = connection.execute(
                    statement.order_by(
                        memory_embeddings.c.embedding.cosine_distance(query_vector),
                        importance.desc(),
                        game_events.c.sequence.desc(),
                    ).limit(MEMORY_LIMIT)
                ).all()
            else:
                rows = sorted(
                    connection.execute(statement),
                    key=lambda row: (
                        dist(query_vector, row.embedding),
                        -row.importance,
                        -row.sequence,
                    ),
                )[:MEMORY_LIMIT]
        return [
            KnownEvent(
                event_id=row.event_id, known_fact=row.known_fact, interpretation=row.interpretation
            )
            for row in rows
        ]

    def _index(self, ids: list[UUID], embeddings: list[list[float]], dimensions: int) -> None:
        vectors = [_normalized(vector) for vector in embeddings]
        if len(vectors) != len(ids) or any(len(vector) != dimensions for vector in vectors):
            message = "Embedding results must match the count and dimensions requested"
            raise ValueError(message)
        insert = sqlite_insert if self.engine.dialect.name == "sqlite" else pg_insert
        statement = insert(memory_embeddings).values(
            [
                {
                    "id": uuid4(),
                    "memory_id": identifier,
                    "model": self.model,
                    "dimensions": dimensions,
                    "embedding": vector,
                }
                for identifier, vector in zip(ids, vectors, strict=True)
            ]
        )
        with self.engine.begin() as connection:
            connection.execute(
                statement.on_conflict_do_update(
                    index_elements=["memory_id", "model"],
                    set_={
                        "dimensions": statement.excluded.dimensions,
                        "embedding": statement.excluded.embedding,
                    },
                    where=memory_embeddings.c.dimensions != statement.excluded.dimensions,
                )
            )


def _normalized(vector: Sequence[float]) -> list[float]:
    size = sqrt(sum(value * value for value in vector))
    if not size or not isfinite(size):
        message = "Expected a nonzero finite embedding"
        raise ValueError(message)
    return [value / size for value in vector]

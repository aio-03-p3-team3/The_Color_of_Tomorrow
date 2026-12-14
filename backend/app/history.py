"""Persist the steps and private observations confirmed by a story transition."""

from uuid import UUID, uuid4

from sqlalchemy import Connection, func, insert, select, update

from app.scenario_content import ChoiceRequest, Expression, Observation, StoryEvent
from app.scenario_runtime import Cursor, Position, ScenarioEvent, Timeline, Transition
from app.schema import (
    character_memories,
    character_states,
    event_observers,
    game_events,
    scene_runs,
)


class HistoryWriter:
    """Write to one session while its caller holds the session's write lock."""

    def __init__(self, connection: Connection, session_id: UUID) -> None:
        """Load the append position for the committed history."""
        self.connection = connection
        self.session_id = session_id
        self.sequence = (
            connection.execute(
                select(func.max(game_events.c.sequence)).where(
                    game_events.c.session_id == session_id
                )
            ).scalar_one()
            or 0
        )
        self.scene_ids: dict[UUID, UUID] = {}

    def record(
        self,
        transition: Transition,
        previous: Cursor | None = None,
        choice_name: str | None = None,
    ) -> Cursor:
        """Append confirmed events and return the cursor with its log references."""
        current_event = previous.current_event_id if previous is not None else None
        current_run = previous.scene_run_id if previous is not None else None
        if previous is not None and choice_name is not None:
            self._append(
                current_run,
                "choice_confirmed",
                {"choice_name": choice_name},
                decision_id=current_event,
            )
        if previous is not None and current_run is not None:
            self.scene_ids[previous.event_id] = current_run
        for position in transition.reached:
            run_id = self._scene(position.event)
            event_id = self._record_step(run_id, position)
            step = position.event.content.steps[position.index]
            if event_id is not None and not isinstance(step, StoryEvent):
                current_event, current_run = event_id, run_id
        return transition.cursor.model_copy(
            update={"current_event_id": current_event, "scene_run_id": current_run}
        )

    def _scene(self, event: ScenarioEvent) -> UUID:
        run_id = self.scene_ids.get(event.id)
        if run_id is not None:
            return run_id
        run_id = uuid4()
        self.connection.execute(
            insert(scene_runs).values(
                id=run_id,
                session_id=self.session_id,
                scenario_event_id=event.id,
                background_name=event.content.background_id,
                bgm_name=event.content.bgm_id,
            )
        )
        self.scene_ids[event.id] = run_id
        existing_cast = set(
            self.connection.execute(
                select(character_states.c.name).where(
                    character_states.c.session_id == self.session_id
                )
            ).scalars()
        )
        new_cast = set(event.content.character_ids) - existing_cast
        if new_cast:
            self.connection.execute(
                insert(character_states),
                [
                    {"id": uuid4(), "session_id": self.session_id, "name": name}
                    for name in sorted(new_cast)
                ],
            )
        return run_id

    def _append(
        self,
        run_id: UUID,
        event_type: str,
        payload: dict,
        *,
        decision_id: UUID | None = None,
        reported_id: UUID | None = None,
    ) -> UUID:
        event_id = uuid4()
        self.sequence += 1
        self.connection.execute(
            insert(game_events).values(
                id=event_id,
                session_id=self.session_id,
                scene_run_id=run_id,
                sequence=self.sequence,
                type=event_type,
                payload=payload,
                decision_event_id=decision_id,
                reported_event_id=reported_id,
            )
        )
        return event_id

    def _record_step(self, run_id: UUID, position: Position) -> UUID | None:
        step = position.event.content.steps[position.index]
        if isinstance(step, Expression):
            return None
        if not isinstance(step, StoryEvent):
            return self._append(
                run_id, step.type, {**step.model_dump(mode="json"), "step_index": position.index}
            )
        reported = None
        if step.reported_event is not None:
            reported = self.connection.execute(
                select(game_events.c.id).where(
                    game_events.c.session_id == self.session_id,
                    game_events.c.type == "story_event",
                    game_events.c.payload["name"].as_string() == step.reported_event,
                )
            ).scalar_one()
        event_id = self._append(
            run_id,
            step.type,
            {"name": step.name, "step_index": position.index},
            reported_id=reported,
        )
        for observation in step.observations:
            self._record_observation(event_id, observation)
        return event_id

    def _record_observation(self, event_id: UUID, observation: Observation) -> None:
        character = self.connection.execute(
            select(character_states).where(
                character_states.c.session_id == self.session_id,
                character_states.c.name == observation.character_id,
            )
        ).one()
        observer_id = uuid4()
        self.connection.execute(
            insert(event_observers).values(
                id=observer_id,
                session_id=self.session_id,
                event_id=event_id,
                character_state_id=character.id,
                observation_type=observation.observation_type,
            )
        )
        emotion, intensity = character.emotion_kind, character.emotion_intensity
        if observation.emotion is not None:
            emotion, intensity = observation.emotion, observation.intensity
            self.connection.execute(
                update(character_states)
                .where(
                    character_states.c.session_id == self.session_id,
                    character_states.c.id == character.id,
                )
                .values(
                    emotion_kind=emotion, emotion_intensity=intensity, trigger_event_id=event_id
                )
            )
        self.connection.execute(
            insert(character_memories).values(
                id=uuid4(),
                observer_id=observer_id,
                known_fact=observation.known_fact,
                interpretation=observation.interpretation,
                emotion_at_event={"kind": emotion, "intensity": intensity},
            )
        )


def ensure_history(cursor: Cursor, timeline: Timeline, writer: HistoryWriter) -> Cursor:
    """Reconstruct confirmed fixed steps for a cursor saved before history was introduced."""
    if cursor.current_event_id is not None:
        return cursor
    reconstructed = writer.record(timeline.start())
    target = cursor.event_id, cursor.step_index, cursor.ended
    while (reconstructed.event_id, reconstructed.step_index, reconstructed.ended) != target:
        scene = timeline.by_id[reconstructed.event_id]
        step = scene.content.steps[reconstructed.step_index]
        choice = None
        if isinstance(step, ChoiceRequest):
            choices = cursor.decisions.get(scene.name, [])
            choice = next(option.name for option in step.choices if option.name in choices)
        transition = timeline.move(reconstructed, choice)
        reconstructed = writer.record(transition, reconstructed, choice)
    return cursor.model_copy(
        update={
            "scene_run_id": reconstructed.scene_run_id,
            "current_event_id": reconstructed.current_event_id,
        }
    )

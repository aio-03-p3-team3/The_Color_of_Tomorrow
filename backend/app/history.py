"""Persist the steps and private observations confirmed by a story transition."""

from uuid import UUID, uuid4, uuid5

from sqlalchemy import Connection, func, insert, select, update

from app.affection import STARTING_AFFECTION, apply_affection
from app.agents.scene_state import GeneratedPosition, GeneratedSceneProgress, SceneFact
from app.memory import remember_choice, store_memories
from app.scenario_content import ChoiceRequest, Expression, Observation, StoryEvent
from app.scenario_runtime import Cursor, Position, ScenarioEvent, Timeline, Transition
from app.schema import (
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
            payload = {"choice_name": choice_name}
            if transition.choice_affection:
                payload["affection_delta"] = transition.choice_affection
            self._append(
                current_run,
                "choice_confirmed",
                payload,
                link=("decision_event_id", current_event),
            )
            self._apply_affection(transition.choice_affection or {})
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
        run_id = self.connection.execute(
            select(scene_runs.c.id).where(
                scene_runs.c.session_id == self.session_id,
                scene_runs.c.scenario_event_id == event.id,
            )
        ).scalar_one_or_none()
        if run_id is not None:
            self.scene_ids[event.id] = run_id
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
                    {
                        "id": uuid4(),
                        "session_id": self.session_id,
                        "name": name,
                        "hidden_affection": STARTING_AFFECTION,
                    }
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
        link: tuple[str, UUID | None] | None = None,
        event_id: UUID | None = None,
    ) -> UUID:
        event_id = event_id or uuid4()
        self.sequence += 1
        self.connection.execute(
            insert(game_events).values(
                id=event_id,
                session_id=self.session_id,
                scene_run_id=run_id,
                sequence=self.sequence,
                type=event_type,
                payload=payload,
                **(dict([link]) if link is not None else {}),
            )
        )
        return event_id

    def record_generated(
        self, cursor: Cursor, event: ScenarioEvent, position: GeneratedPosition
    ) -> Cursor:
        """Append only the generated effects introduced at this committed position."""
        run_id = self._scene(event)
        progress = position.progress
        old = cursor.generated.progress if cursor.generated is not None else None
        current_event = cursor.current_event_id
        if old is None:
            draft = progress.draft
            self.connection.execute(
                update(scene_runs)
                .where(scene_runs.c.id == run_id)
                .values(
                    background_name=draft.background_id,
                    bgm_name=draft.bgm_id,
                )
            )
            current_event = self._append(
                run_id,
                "narration",
                {"text": draft.narration, "step_index": cursor.step_index},
                event_id=uuid5(progress.run_id, "intro"),
            )
        for fact in progress.facts[len(old.facts) if old is not None else 0 :]:
            self._record_fact(run_id, cursor.step_index, fact.fact, generated=fact)
        if position.beat == "choice" and (
            cursor.generated is None or cursor.generated.beat != "choice"
        ):
            decision = progress.draft.decision
            current_event = self._append(
                run_id,
                "choice_request",
                decision.model_dump(mode="json"),
                event_id=uuid5(progress.run_id, "decision"),
            )
        choice = progress.choice
        if choice is not None and (old is None or old.choice is None):
            self._append(
                run_id,
                "choice_confirmed",
                {"choice_name": choice.option.name, "label": choice.option.label},
                link=("decision_event_id", cursor.current_event_id),
                event_id=choice.event_id,
            )
            self._observe_generated(choice.event_id, choice.observer_ids)
        current_event = (
            self._record_generated_turns(run_id, position, cursor.generated) or current_event
        )
        if (
            old is not None
            and progress.analysis_status in ("accepted", "deferred")
            and old.analysis_status != progress.analysis_status
        ):
            proposal = progress.analysis
            self._append(
                run_id,
                "choice_analysis",
                {
                    "choice_event_id": str(progress.choice.event_id),
                    "label": progress.choice.option.label,
                    "status": progress.analysis_status,
                    "proposal": proposal.model_dump(mode="json") if proposal is not None else None,
                },
            )
            remember_choice(self.connection, self.session_id, progress)
            for name, character in progress.characters.items():
                if character.hidden_affection != old.characters[name].hidden_affection:
                    self.connection.execute(
                        update(character_states)
                        .where(
                            character_states.c.session_id == self.session_id,
                            character_states.c.name == name,
                        )
                        .values(hidden_affection=character.hidden_affection)
                    )
        return cursor.model_copy(
            update={
                "scene_run_id": run_id,
                "current_event_id": current_event,
                "generated": position,
            }
        )

    def record_analysis(
        self, scored: GeneratedSceneProgress, before: GeneratedSceneProgress
    ) -> bool:
        """
        Write a choice analysis that finished after its scene was already committed.

        Affection moves by the analysed change on top of the stored score, so a scene that
        was committed meanwhile keeps its own changes. Writing the same analysis twice is a
        no-op (the event ID is derived from the choice).
        """
        choice = scored.choice
        if choice is None or scored.analysis_status not in ("accepted", "deferred"):
            return False
        event_id = uuid5(choice.event_id, "analysis")
        exists = self.connection.execute(
            select(game_events.c.id).where(game_events.c.id == event_id)
        ).scalar_one_or_none()
        run_id = self.connection.execute(
            select(game_events.c.scene_run_id).where(game_events.c.id == choice.event_id)
        ).scalar_one_or_none()
        if exists is not None or run_id is None:
            return False
        proposal = scored.analysis
        self._append(
            run_id,
            "choice_analysis",
            {
                "choice_event_id": str(choice.event_id),
                "label": choice.option.label,
                "status": scored.analysis_status,
                "proposal": proposal.model_dump(mode="json") if proposal is not None else None,
            },
            event_id=event_id,
        )
        remember_choice(self.connection, self.session_id, scored)
        self._apply_affection(
            {
                name: delta
                for name, character in scored.characters.items()
                if name in before.characters
                and (
                    delta := round(
                        character.hidden_affection - before.characters[name].hidden_affection
                    )
                )
            }
        )
        return True

    def _record_generated_turns(
        self, run_id: UUID, position: GeneratedPosition, previous_position: GeneratedPosition | None
    ) -> UUID | None:
        progress = position.progress
        old = previous_position.progress if previous_position is not None else None
        current_event = None
        for previous, block in (
            (old.opening if old is not None else None, progress.opening),
            (old.reaction if old is not None else None, progress.reaction),
        ):
            if block is None:
                continue
            for turn in block.turns[len(previous.turns) if previous is not None else 0 :]:
                current_event = self._append(
                    run_id,
                    "dialogue",
                    {**turn.line.model_dump(mode="json"), "action": turn.action},
                    event_id=turn.event_id,
                )
                self._observe_generated(
                    turn.event_id, turn.observer_ids, speaker=turn.line.speaker_id
                )
                change = turn.emotion_change
                if change is not None:
                    self.connection.execute(
                        update(character_states)
                        .where(
                            character_states.c.session_id == self.session_id,
                            character_states.c.name == turn.line.speaker_id,
                        )
                        .values(
                            emotion_kind=change.kind,
                            emotion_intensity=change.intensity,
                            trigger_event_id=change.trigger_event_id,
                        )
                    )
        return current_event

    def _observe_generated(
        self, event_id: UUID, observers: list[str], *, speaker: str | None = None
    ) -> None:
        if not observers:
            return
        rows = self.connection.execute(
            select(character_states.c.id, character_states.c.name).where(
                character_states.c.session_id == self.session_id,
                character_states.c.name.in_(observers),
            )
        )
        self.connection.execute(
            insert(event_observers),
            [
                {
                    "id": uuid4(),
                    "session_id": self.session_id,
                    "event_id": event_id,
                    "character_state_id": row.id,
                    "observation_type": "experienced" if row.name == speaker else "witnessed",
                }
                for row in rows
            ],
        )

    def _record_step(self, run_id: UUID, position: Position) -> UUID | None:
        step = position.event.content.steps[position.index]
        if isinstance(step, Expression):
            return None
        if not isinstance(step, StoryEvent):
            return self._append(
                run_id, step.type, {**step.model_dump(mode="json"), "step_index": position.index}
            )
        return self._record_fact(run_id, position.index, step)

    def _record_fact(
        self, run_id: UUID, step_index: int, step: StoryEvent, *, generated: SceneFact | None = None
    ) -> UUID:
        reported = None
        if step.reported_event is not None:
            reported = self.connection.execute(
                select(game_events.c.id).where(
                    game_events.c.session_id == self.session_id,
                    game_events.c.type == "story_event",
                    game_events.c.payload["name"].as_string() == step.reported_event,
                )
            ).scalar_one()
        deltas = (
            step.affection_delta
            if generated is None
            else {
                name: delta
                for name, delta in step.affection_delta.items()
                if name in generated.observer_ids
            }
        )
        payload = {"name": step.name, "step_index": step_index}
        if deltas:
            payload["affection_delta"] = deltas
        event_id = self._append(
            run_id,
            step.type,
            payload,
            link=("reported_event_id", reported),
            event_id=generated.event_id if generated is not None else None,
        )
        for observation in step.observations:
            if generated is None or observation.character_id in generated.observer_ids:
                self._record_observation(event_id, observation)
        self._apply_affection(deltas)
        return event_id

    def _apply_affection(self, deltas: dict[str, int]) -> None:
        if not deltas:
            return
        rows = self.connection.execute(
            select(
                character_states.c.id, character_states.c.name, character_states.c.hidden_affection
            ).where(
                character_states.c.session_id == self.session_id,
                character_states.c.name.in_(deltas),
            )
        ).all()
        for row in rows:
            current = (
                float(row.hidden_affection)
                if row.hidden_affection is not None
                else STARTING_AFFECTION
            )
            self.connection.execute(
                update(character_states)
                .where(character_states.c.id == row.id)
                .values(hidden_affection=apply_affection(current, deltas[row.name]))
            )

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
        store_memories(
            self.connection,
            [
                {
                    "id": uuid4(),
                    "observer_id": observer_id,
                    "known_fact": observation.known_fact,
                    "interpretation": observation.interpretation,
                    "emotion_at_event": {"kind": emotion, "intensity": intensity},
                    "importance": 1,
                }
            ],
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

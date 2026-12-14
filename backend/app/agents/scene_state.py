"""Authored inputs and checkpoint state for a generated scene."""

from typing import Literal, Self
from uuid import UUID, uuid4

from pydantic import Field, model_validator

from app.agents.dialogue_block import DialogueBlockState, DialogueCharacter
from app.agents.schemas import (
    AnalysisProposal,
    Emotion,
    SceneDraftProposal,
    ScenePlanInput,
    ScenePlanProposal,
)
from app.scenario_content import AssetCatalog, ContentModel, Name, Option, StoryEvent
from app.story import Ending


def check_draft(
    draft: SceneDraftProposal,
    catalog: AssetCatalog,
    *,
    decision_required: bool,
    authored: bool = False,
) -> None:
    """Validate proposed media and the presence of the authored decision point."""
    if draft.background_id is not None and draft.background_id not in catalog.backgrounds:
        message = "등록된 배경 ID를 사용해야 합니다."
        raise ValueError(message)
    if draft.bgm_id is not None and draft.bgm_id not in catalog.music:
        message = "등록된 BGM ID를 사용해야 합니다."
        raise ValueError(message)
    if (draft.decision is not None) != decision_required:
        message = "게시된 장면의 선택 지점 여부를 따라야 합니다."
        raise ValueError(message)
    if draft.decision is not None and any(choice.jump_to for choice in draft.decision.choices):
        message = "장면 분기는 게시된 시나리오에서 지정합니다."
        raise ValueError(message)
    if (
        not authored
        and draft.decision is not None
        and any(choice.affection_delta is not None for choice in draft.decision.choices)
    ):
        message = "선택지의 확정 호감도는 게시된 시나리오에서 지정합니다."
        raise ValueError(message)


class GeneratedSceneInput(ContentModel):
    """Server-provided constraints and an authored fallback for one generated scene."""

    authored: ScenePlanInput
    characters: dict[Name, DialogueCharacter]
    catalog: AssetCatalog
    fallback: SceneDraftProposal
    required_facts: list[StoryEvent] = Field(default_factory=list)
    background_id: Name | None = None
    bgm_id: Name | None = None
    use_published_choices: bool = False

    @model_validator(mode="after")
    def check_authored_input(self) -> Self:
        """Check the cast, authored facts and fallback before calling any model."""
        cast = set(self.authored.character_ids)
        if not cast or cast != self.characters.keys() or not cast <= self.catalog.characters.keys():
            message = "The scene cast must match the registered character profiles"
            raise ValueError(message)
        if len(cast) != len(self.authored.character_ids) or any(
            not character.expressions <= self.catalog.characters[name]
            for name, character in self.characters.items()
        ):
            message = "The scene contains duplicate characters or unregistered expressions"
            raise ValueError(message)
        self._check_facts(cast)
        check_draft(
            self.fallback,
            self.catalog,
            decision_required=self.fallback.decision is not None,
            authored=True,
        )
        if (
            self.background_id is not None and self.background_id not in self.catalog.backgrounds
        ) or (self.bgm_id is not None and self.bgm_id not in self.catalog.music):
            message = "The authored scene contains unregistered media"
            raise ValueError(message)
        return self

    def _check_facts(self, cast: set[str]) -> None:
        names = [fact.name for fact in self.required_facts]
        if names != self.authored.required_events or len(names) != len(set(names)):
            message = "Each required event needs a unique authored fact in scene order"
            raise ValueError(message)
        earlier: set[str] = set()
        for fact in self.required_facts:
            observers = {item.character_id for item in fact.observations}
            if not observers <= cast or len(observers) != len(fact.observations):
                message = "Required events need unique observers from the scene cast"
                raise ValueError(message)
            if not fact.affection_delta.keys() <= observers:
                message = "Required events can change affection only for their observers"
                raise ValueError(message)
            if fact.reported_event is not None and fact.reported_event not in earlier:
                message = "Reports in a generated scene need an earlier authored source"
                raise ValueError(message)
            for observation in fact.observations:
                if (observation.observation_type == "told") != (fact.reported_event is not None):
                    message = "A told observation needs a source event"
                    raise ValueError(message)
                if observation.emotion is not None or observation.intensity is not None:
                    Emotion(kind=observation.emotion, intensity=observation.intensity)
            earlier.add(fact.name)


class SceneChoice(ContentModel):
    """One player input confirmed against the current decision's options."""

    event_id: UUID
    decision_id: Name
    option: Option
    observer_ids: list[Name]


class SceneFact(ContentModel):
    """An authored fact reached in the generated scene."""

    event_id: UUID
    fact: StoryEvent
    observer_ids: list[Name]


class GeneratedSceneProgress(ContentModel):
    """Private scene state stored in a LangGraph checkpoint."""

    run_id: UUID = Field(default_factory=uuid4)
    scene: GeneratedSceneInput
    characters: dict[Name, DialogueCharacter]
    plan: ScenePlanProposal | None = None
    draft: SceneDraftProposal | None = None
    used_fallback: bool = False
    opening: DialogueBlockState | None = None
    facts: list[SceneFact] = Field(default_factory=list)
    choice: SceneChoice | None = None
    choice_error: str | None = None
    reaction: DialogueBlockState | None = None
    analysis: AnalysisProposal | None = None
    analysis_status: Literal["not_requested", "pending", "accepted", "deferred"] = "not_requested"
    ending: Ending | None = None
    completed: bool = False
    phase: Literal["new", "opening", "waiting", "reaction", "done"] = "new"


class GeneratedPosition(ContentModel):
    """A session's committed player-facing position and resumable graph progress."""

    thread_id: UUID
    beat: Literal["intro", "turn", "choice"]
    progress: GeneratedSceneProgress

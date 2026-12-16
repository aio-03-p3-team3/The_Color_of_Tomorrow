"""Authored inputs and checkpoint state for a generated scene."""

from typing import Literal, Self
from uuid import UUID, uuid4

from pydantic import Field, model_validator

from app.agents.dialogue_block import DialogueBlockState, DialogueCharacter
from app.agents.line_rules import narration_has_speech
from app.agents.schemas import (
    AnalysisProposal,
    CharacterCue,
    Emotion,
    SceneDirective,
    SceneDraftProposal,
    ScenePlanInput,
    ScenePlanProposal,
    SceneStaging,
    StagingProposal,
)
from app.scenario_content import AssetCatalog, ContentModel, Name, Option, StoryEvent
from app.story import Ending


def check_draft(
    draft: SceneDraftProposal,
    catalog: AssetCatalog,
    *,
    decision_required: bool,
    authored: bool = False,
    venues: dict[str, str] | None = None,
) -> None:
    """Validate proposed media and the presence of the authored decision point."""
    if draft.background_id is not None and draft.background_id not in catalog.backgrounds:
        message = "등록된 배경 ID를 사용해야 합니다."
        raise ValueError(message)
    if venues and draft.background_id not in venues:
        message = "venues 중 장면에 맞는 장소 하나를 골라 background_id로 쓰세요."
        raise ValueError(message)
    if not authored and (
        narration_has_speech(draft.narration)
        or (draft.decision is not None and narration_has_speech(draft.decision.prompt))
    ):
        message = "내레이션에는 대사를 쓰지 않습니다. 따옴표와 '이름:' 없이 상황만 서술하세요."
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
    player_input: Literal["choice", "chat", "director"] = "choice"
    opening_turns: int | None = None
    reaction_turns: int | None = None
    # Outfits staging may pick per character: candidates for this place, or the one kept today.
    outfits: dict[Name, list[Name]] = Field(default_factory=dict)
    outfit_tags: dict[Name, dict[Name, list[str]]] = Field(default_factory=dict)
    # False when the event has more generated beats after this one: no farewells yet.
    last_beat: bool = True
    # Before the 12/23 reveal, away from the palace: 율 must not give away who he is.
    hide_identity: bool = False
    # Another generated beat of the same event came just before: carry on from its last line.
    follows_beat: bool = False
    # The authored line right after this beat, which the conversation must lead into.
    next_line: str | None = None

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
    directive: SceneDirective | None = None
    opening: DialogueBlockState | None = None
    facts: list[SceneFact] = Field(default_factory=list)
    choice: SceneChoice | None = None
    choice_error: str | None = None
    reaction: DialogueBlockState | None = None
    analysis: AnalysisProposal | None = None
    analysis_status: Literal["not_requested", "pending", "queued", "accepted", "deferred"] = (
        "not_requested"
    )
    ending: Ending | None = None
    completed: bool = False
    phase: Literal["new", "opening", "waiting", "reaction", "done"] = "new"

    @property
    def closed(self) -> bool:
        """Whether a character ended the meeting during this scene run."""
        return any(
            block is not None and block.scene_closed for block in (self.opening, self.reaction)
        )


def build_directive(
    progress: "GeneratedSceneProgress",
    plan: ScenePlanProposal,
    draft: SceneDraftProposal,
    *,
    used_fallback: bool,
) -> SceneDirective:
    """Package the approved plan and draft as the Director's hand-off for this scene run."""
    authored = progress.scene.authored
    return SceneDirective(
        request_id=progress.run_id,
        scene_id=authored.scene_id,
        game_date=authored.game_date,
        objective=plan.objective,
        guidance=plan.guidance,
        character_ids=authored.character_ids,
        turn_limit=plan.turn_limit,
        required_events=plan.required_events,
        narration=draft.narration,
        stop_point=draft.decision,
        staging=SceneStaging(background_id=draft.background_id, bgm_id=draft.bgm_id),
        used_fallback=used_fallback,
    )


def checked_staging(
    proposal: StagingProposal,
    directive: SceneDirective,
    catalog: AssetCatalog,
    scene: GeneratedSceneInput,
) -> SceneStaging:
    """Keep only registered choices; authored media and the Director's draft win otherwise."""
    current = directive.staging
    background = proposal.background_id if proposal.background_id in catalog.backgrounds else None
    music = proposal.bgm_id if proposal.bgm_id in catalog.music else None
    cues = {}
    for name, cue in proposal.character_cues.items():
        if name not in directive.character_ids:
            continue
        expression = cue.expression if cue.expression in catalog.characters[name] else None
        outfit = cue.outfit if cue.outfit in scene.outfits.get(name, []) else None
        cues[name] = CharacterCue(expression=expression, action=cue.action, outfit=outfit)
    if scene.authored.venues:
        # The screenwriter already chose the place and named it in the narration.
        background = None
    return SceneStaging(
        background_id=scene.background_id or background or current.background_id,
        bgm_id=scene.bgm_id or music or current.bgm_id,
        character_cues=cues,
    )


class GeneratedPosition(ContentModel):
    """A session's committed player-facing position and resumable graph progress."""

    thread_id: UUID
    beat: Literal["intro", "turn", "choice"]
    progress: GeneratedSceneProgress

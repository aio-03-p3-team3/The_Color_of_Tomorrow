"""Outfits are picked per place, kept for the day, and sportswear is worn while exercising."""

# ruff: noqa: S101

from datetime import date
from uuid import uuid4

from app.outfits import Wardrobe, candidates, described, dress, location_group, options, tags
from app.scenario_content import Condition, EventContent
from app.scenario_runtime import Cursor, ScenarioEvent, Timeline

DAY = "2026-12-05"


def test_location_group_reads_the_background_prefix() -> None:
    """Group backgrounds by their location prefix."""
    assert location_group("gym_track_evening_02") == "sports"
    assert location_group("palace_office_morning") == "everyday"
    assert location_group("riverside_park_evening_snow_02") == "date"
    assert location_group("bakery_evening_snow") == "bakery"
    assert location_group("study_room_evening") == "study_room"
    assert location_group("fitness_gym_evening") == "fitness"
    assert location_group("myeongdong_night_snow") == "christmas"
    assert location_group("jamsil_christmas_market_night_snow") == "christmas"
    assert location_group("namsan_tower_night_snow") == "christmas"
    assert location_group(None) == "everyday"


def test_every_outfit_in_the_folder_is_a_candidate() -> None:
    """Offer the whole wardrobe off the sports ground, and only exercise clothes on it."""
    everyday = ["date", "smart_casual", "designer_casual", "business_suit"]
    assert candidates("player", "everyday") == everyday
    assert candidates("player", "date") == everyday
    assert candidates("player", "sports") == ["sportswear", "under_armour"]
    assert candidates("player", "fitness") == ["sportswear", "under_armour"]
    assert candidates("heroine_a", "date") == ["default", "date", "bakery"]
    assert candidates("heroine_c", "date") == ["default"]
    assert candidates("heroine_c", "fitness") == ["sportswear", "gym"]
    # A single outfit leaves nothing to choose.
    assert candidates("minjae", "everyday") == []


def test_outfits_are_described_by_tags() -> None:
    """Tag outfits from their names so staging can match them to the place and time."""
    assert tags("player", "business_suit") == ["정장"]
    assert tags("player", "smart_casual") == ["캐주얼"]
    assert "운동" in tags("player", "under_armour")
    assert tags("heroine_b", "tutor") == ["과외"]
    assert tags("heroine_a", "default") == ["평상복"]
    # A new folder with an unknown name is everyday wear.
    assert tags("heroine_a", "winter_coat") == ["평상복"]
    assert described("player", ["date"]) == {"date": ["데이트"]}


def test_staging_picks_once_and_the_outfit_stays_for_the_day() -> None:
    """Use the staging pick for a new place and keep it when the place comes back."""
    morning = dress(Wardrobe(), DAY, "classroom_day", ["heroine_a"], {"player": "designer_casual"})
    assert morning.outfits() == {"player": "designer_casual", "heroine_a": "default"}
    # A later scene in the same place keeps the outfit even if staging asks for another.
    later = dress(morning, DAY, "palace_office_morning", [], {"player": "smart_casual"})
    assert later.outfits()["player"] == "designer_casual"
    # Staging is shown only the kept outfit for that place.
    assert options("player", later, DAY, "classroom_day") == ["designer_casual"]
    assert options("player", later, DAY, "cafe_023") == candidates("player", "date")


def test_changing_place_changes_clothes_and_a_new_day_picks_again() -> None:
    """Change clothes when the place group changes, and pick again on a new date."""
    morning = dress(Wardrobe(), DAY, "classroom_day", [], {"player": "smart_casual"})
    evening = dress(morning, DAY, "cafe_evening_snow_02", ["heroine_a"], {"player": "date"})
    assert evening.outfits() == {"player": "date", "heroine_a": "date"}
    back = dress(evening, DAY, "classroom_day", [])
    assert back.outfits()["player"] == "smart_casual"
    tomorrow = dress(back, "2026-12-06", "classroom_day", [], {"player": "designer_casual"})
    assert tomorrow.outfits() == {"player": "designer_casual"}


def test_sportswear_only_while_exercising() -> None:
    """Wear sportswear on a sports ground; characters without it keep their outfit."""
    morning = dress(Wardrobe(), DAY, "cafe_023", ["heroine_a"], {"player": "date"})
    track = dress(
        morning, DAY, "gym_track_evening", ["heroine_a", "heroine_c"], {"player": "under_armour"}
    )
    assert track.outfits() == {
        "player": "under_armour",
        "heroine_a": "date",
        "heroine_c": "sportswear",
    }
    # Sportswear is not offered elsewhere.
    assert "sportswear" not in candidates("player", "everyday")


def test_context_outfits_are_worn_only_at_their_locations() -> None:
    """The bakery, study room and fitness gym select their dedicated clothes."""
    bakery = dress(Wardrobe(), DAY, "bakery_evening_snow", ["heroine_a"])
    assert bakery.outfits()["heroine_a"] == "bakery"
    study = dress(bakery, DAY, "study_room_evening", ["heroine_b"])
    assert study.outfits()["heroine_b"] == "tutor"
    fitness = dress(study, DAY, "fitness_gym_evening", ["heroine_c"])
    assert fitness.outfits()["heroine_c"] == "gym"
    track = dress(fitness, DAY, "gym_track_evening", ["heroine_c"])
    assert track.outfits()["heroine_c"] == "sportswear"


def test_finale_outfits_are_reserved_for_christmas_scenes() -> None:
    """The final date and ending keep the matching Christmas clothes for both characters."""
    for letter, background in (
        ("a", "myeongdong_night_snow"),
        ("b", "jamsil_christmas_market_night_snow"),
        ("c", "namsan_tower_night_snow"),
    ):
        heroine = f"heroine_{letter}"
        assert candidates(heroine, "christmas") == ["christmas"]
        assert "christmas" not in candidates(heroine, "date")
        worn = dress(Wardrobe(), "2026-12-25", background, [heroine])
        assert worn.outfits() == {"player": "christmas", heroine: "christmas"}
        assert dress(worn, "2026-12-25", background, [heroine]).outfits() == worn.outfits()


def test_fixed_scenes_without_staging_still_pick_a_candidate() -> None:
    """Pick a preferred candidate by date when no staging agent ran for the scene."""
    worn = dress(Wardrobe(), DAY, "palace_office_morning", ["minjae"]).outfits()
    assert worn["player"] in ["smart_casual", "designer_casual"]
    assert "minjae" not in worn
    cafe = dress(Wardrobe(), DAY, "cafe_023", ["heroine_a"]).outfits()
    assert cafe == {"player": "date", "heroine_a": "date"}


def test_staging_may_pick_any_outfit_for_the_place() -> None:
    """A suit picked for the palace is worn, even though no rule lists it there."""
    palace = dress(Wardrobe(), DAY, "palace_office_morning", [], {"player": "business_suit"})
    assert palace.outfits()["player"] == "business_suit"
    # Exercise clothes are refused off the sports ground.
    cafe = dress(Wardrobe(), DAY, "cafe_023", [], {"player": "under_armour"})
    assert cafe.outfits()["player"] != "under_armour"


def _event(name: str, background: str, required: Condition | None = None) -> ScenarioEvent:
    content = EventContent(
        title=name,
        character_ids=["player"],
        background_id=background,
        steps=[{"type": "narration", "text": name}],
    )
    return ScenarioEvent(uuid4(), name, date(2026, 12, 5), required, content)


def test_a_route_day_dresses_for_the_scene_the_player_actually_sees() -> None:
    """Skip the other route's scene: the cafe evening wears date clothes."""
    classroom_route = _event(
        "free05_a", "classroom_day", Condition(event_name="pick", choice_name="a")
    )
    cafe_route = _event("free05_b", "cafe_023", Condition(event_name="pick", choice_name="b"))
    timeline = Timeline((classroom_route, cafe_route))
    cursor = Cursor(event_id=cafe_route.id, decisions={"pick": ["b"]})
    view = timeline.present(uuid4(), uuid4(), 0, cursor)
    assert view.scene.character_outfits["player"] in candidates("player", "date")

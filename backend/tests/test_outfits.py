"""Outfits follow the first background of the day and only change into sportswear."""

# ruff: noqa: S101

from app.outfits import allowed_outfits, day_outfit, location_group, scene_outfits


def test_location_group_reads_the_background_prefix() -> None:
    """Group backgrounds by their location prefix."""
    assert location_group("gym_track_evening_02") == "sports"
    assert location_group("palace_office_morning") == "everyday"
    assert location_group("riverside_park_evening_snow_02") == "date"
    assert location_group(None) == "everyday"


def test_the_day_outfit_follows_the_first_background_of_the_day() -> None:
    """Pick the day outfit from the first background of the day."""
    assert day_outfit("player", "palace_office_morning") == "smart_casual"
    assert day_outfit("heroine_a", "cafe_evening_snow_02") == "date"
    assert day_outfit("heroine_c", "cafe_evening_snow_02") == "default"
    assert day_outfit("minjae", "palace_office_morning") is None
    assert allowed_outfits("player", "classroom_day") == [
        "smart_casual",
        "sportswear",
        "under_armour",
    ]


def test_outfits_stay_for_the_day_and_only_change_into_sportswear() -> None:
    """Keep the day outfit and allow only sportswear changes."""
    # A date day: the evening classroom scene keeps the date outfit.
    assert scene_outfits(["heroine_a"], "cafe_023", "classroom_day") == {
        "player": "date",
        "heroine_a": "date",
    }
    # Reaching the gym puts both 율 and 달리 in their sportswear.
    assert scene_outfits(["heroine_c"], "classroom_day", "fitness_gym_evening") == {
        "player": "sportswear",
        "heroine_c": "sportswear",
    }
    assert scene_outfits(["heroine_c"], "classroom_day", "classroom_day") == {
        "player": "smart_casual",
        "heroine_c": "default",
    }
    # Sportswear only while exercising; staging may pick which sportswear there.
    assert scene_outfits(
        ["heroine_a"], "classroom_day", "classroom_day", {"player": "under_armour"}
    ) == {"player": "smart_casual", "heroine_a": "default"}
    assert scene_outfits([], "classroom_day", "gym_track_evening", {"player": "under_armour"}) == {
        "player": "under_armour"
    }
    # A day that starts at the track still has an everyday outfit for later scenes.
    assert scene_outfits([], "gym_track_evening", "classroom_day") == {"player": "smart_casual"}
    assert scene_outfits([], "classroom_day", "classroom_day", {"player": "date"}) == {
        "player": "smart_casual"
    }

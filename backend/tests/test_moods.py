"""An upset heroine (affection below zero) shows it in her lines and her face."""

# ruff: noqa: S101

from app.agents.moods import is_upset, upset_expression, upset_note

ALL = {"neutral", "smile", "sad", "angry", "grin"}


def test_only_a_heroine_below_zero_is_upset() -> None:
    """Zero is neutral; the player and other characters never sulk."""
    assert not is_upset("heroine_a", 0)
    assert is_upset("heroine_a", -1)
    assert not is_upset("player", -2)
    assert upset_note("heroine_b", 1) is None


def test_each_heroine_is_upset_her_own_way() -> None:
    """서윤 feels let down, 도희 turns cold, 달리 says it; -2 is harder to soften."""
    assert "서운" in upset_note("heroine_a", -1)
    assert "차가워" in upset_note("heroine_b", -1)
    assert "직접" in upset_note("heroine_c", -1)
    assert "많이" in upset_note("heroine_c", -2)
    assert "많이" not in upset_note("heroine_c", -1)


def test_an_upset_heroine_does_not_smile() -> None:
    """A smile becomes her upset face; a fitting face is kept."""
    assert upset_expression("heroine_c", -1, "grin", ALL) == "angry"
    assert upset_expression("heroine_a", -1, "smile", ALL) == "sad"
    assert upset_expression("heroine_a", -1, "angry", ALL) == "angry"
    assert upset_expression("heroine_b", -1, None, ALL) == "angry"
    assert upset_expression("heroine_b", 2, "smile", ALL) == "smile"
    assert upset_expression("heroine_b", -1, "smile", {"smile"}) == "smile"

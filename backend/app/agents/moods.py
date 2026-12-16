"""How a heroine acts while her hidden affection is below zero (the player hurt her)."""

from app.affection import MIN_AFFECTION

UPSET_NOTES = {
    "heroine_a": (
        "서윤은 율에게 서운해서 화가 나 있다. 웃지 않고, 서운한 마음을 돌려 말하거나 "
        "짧게 대답한다. 평소처럼 챙겨 주지 않는다."
    ),
    "heroine_b": (
        "도희는 율에게 화가 나 차가워졌다. 말수가 줄고 짧고 사무적인 말로 선을 긋는다. "
        "필요하면 날카롭게 한마디 지적한다."
    ),
    "heroine_c": (
        "달리는 율에게 화가 나 있고 숨기지 않는다. 화났다고 직접 말하고, 장난이나 내기는 "
        "걸지 않는다."
    ),
}
STRONGLY = "많이 화가 나서 쉽게 풀리지 않는다. "
SOFTEN = "율이 진심으로 사과하거나 마음을 쓰면 조금 누그러질 수 있다."
# Expressions that fit an upset heroine, the first being her default.
UPSET_EXPRESSIONS = {
    "heroine_a": ("sad", "angry"),
    "heroine_b": ("angry",),
    "heroine_c": ("angry",),
}


def is_upset(character_id: str, affection: float) -> bool:
    """Tell whether a heroine is hurt enough to show it (affection below zero)."""
    return character_id in UPSET_NOTES and affection < 0


def upset_note(character_id: str, affection: float) -> str | None:
    """Describe how the heroine shows she is upset, or None when she is not."""
    if not is_upset(character_id, affection):
        return None
    strength = STRONGLY if affection <= MIN_AFFECTION else ""
    return f"{UPSET_NOTES[character_id]} {strength}{SOFTEN}"


def upset_expression(
    character_id: str, affection: float, proposed: str | None, allowed: set[str]
) -> str | None:
    """Keep an upset heroine from smiling: use a fitting expression she has."""
    if not is_upset(character_id, affection):
        return proposed
    fitting = [name for name in UPSET_EXPRESSIONS[character_id] if name in allowed]
    if not fitting or proposed in fitting:
        return proposed
    return fitting[0]

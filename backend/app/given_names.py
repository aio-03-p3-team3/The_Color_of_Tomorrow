"""Names the player gives things in the story, and the placeholders that stand for them."""

import re

# key → (placeholder written in the scenario, name used until the player picks one)
GIVEN_NAMES = {"app_name": ("{앱이름}", "한자리")}
GIVEN_NAME_PATTERN = re.compile(r"[0-9A-Za-z가-힣 ]{1,12}")


def fill_given_names(text: str, names: dict[str, str] | None) -> str:
    """Replace each placeholder with the player's name for it, or its default."""
    for key, (placeholder, default) in GIVEN_NAMES.items():
        text = text.replace(placeholder, (names or {}).get(key) or default)
    return text

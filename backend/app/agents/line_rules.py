"""
One speaker per dialogue box.

Narration must not carry spoken lines, and one character's line must not carry another
character's line: the client shows a single speaker name per box.
"""

import re

SPEAKER_NAMES = (
    "율",
    "이율",
    "서윤",
    "도희",
    "달리",
    "진영",
    "player",
    "heroine_a",
    "heroine_b",
    "heroine_c",
)
_SPEAKER_TAG = re.compile(rf"(?:^|\s)(?:{'|'.join(SPEAKER_NAMES)})\s*[:\uff1a]")
_DOUBLE_QUOTES = re.compile(r"[\"“”「」『』]")


def narration_has_speech(text: str) -> bool:
    """Return True when narration quotes someone's words or tags a speaker."""
    return bool(_DOUBLE_QUOTES.search(text) or _SPEAKER_TAG.search(text))


def line_has_other_speaker(text: str) -> bool:
    """Return True when a spoken line also writes out a speaker tag (a second person's line)."""
    return bool(_SPEAKER_TAG.search(text))


def own_part(text: str) -> str:
    """Keep only the speaker's own words, before any second speaker tag."""
    match = _SPEAKER_TAG.search(text)
    return text[: match.start()].strip() if match else text

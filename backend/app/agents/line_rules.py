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


# Words that give away who 율 is. "궁" and "전하" only as whole words (not 궁금, 전하다).
_IDENTITY = re.compile(
    r"황실|황태자|왕세자|황궁|서림궁|즉위|의전|폐하"
    r"|(?<![가-힣])궁(?:에서|으로|에|의|은|이|도|을|로)?(?![가-힣])"
    r"|(?<![가-힣])전하(?:께서|께|는|가|의)?(?![가-힣])"
)


def reveals_identity(text: str) -> bool:
    """Return True when a line of 율's gives away the palace or his title."""
    return bool(_IDENTITY.search(text))


# 율 calling himself by his name (the heroines call him "{가명} 씨"), or "율 씨".
_SELF_ADDRESS = re.compile(r"\{가명\}\s*(?:씨|님)|(?<![가-힣])이?율\s*(?:씨|님)")


def addresses_self(text: str) -> bool:
    """Return True when 율's line calls 율 by name, as if someone else were speaking."""
    return bool(_SELF_ADDRESS.search(text))


MAX_SENTENCES = 2
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")


def sentences(text: str) -> list[str]:
    """Split a line into sentences at ., !, ? and … followed by a space."""
    return [part for part in _SENTENCE_END.split(text.strip()) if part]


def first_sentences(text: str, limit: int = MAX_SENTENCES) -> str:
    """Keep the first sentences of a line that runs longer than the rule allows."""
    return " ".join(sentences(text)[:limit])


def narration_has_speech(text: str) -> bool:
    """Return True when narration quotes someone's words or tags a speaker."""
    return bool(_DOUBLE_QUOTES.search(text) or _SPEAKER_TAG.search(text))


# A spoken line that narrates ("달리가 다시 나란히 달리며 말한다. “페이스가…") or quotes.
_NARRATED = re.compile(
    rf"(?:^|\s)(?:{'|'.join(SPEAKER_NAMES[:6])})(?:이|가|은|는)\s[^.!?]*"
    r"(?:말한다|말했다|묻는다|물었다|대답한다|대답했다|외친다|중얼거린다|웃는다|웃었다)"
)


def narrates(text: str) -> bool:
    """Return True when a spoken line narrates a character or quotes someone."""
    return bool(_DOUBLE_QUOTES.search(text) or _NARRATED.search(text))


def spoken_part(text: str) -> str:
    """Drop narrating sentences and quote marks, keeping what is left to say."""
    kept = [sentence for sentence in sentences(text) if not _NARRATED.search(sentence)]
    return _DOUBLE_QUOTES.sub("", " ".join(kept)).strip()


def line_has_other_speaker(text: str) -> bool:
    """Return True when a spoken line also writes out a speaker tag (a second person's line)."""
    return bool(_SPEAKER_TAG.search(text))


def own_part(text: str) -> str:
    """Keep only the speaker's own words, before any second speaker tag."""
    match = _SPEAKER_TAG.search(text)
    return text[: match.start()].strip() if match else text


# Output guardrail: a character talking about the machinery behind the story.
_INTERNAL = re.compile(
    r"호감도|호감\s*(?:수치|점수)|affection|프롬프트|prompt|시스템\s*(?:메시지|지시)"
    r"|에이전트|언어\s*모델|AI\s*모델|인공지능|\bLLM\b|지시\s*사항",
    re.IGNORECASE,
)


def leaks_internal(text: str) -> bool:
    """Return True when a line mentions the hidden score, the prompt or the AI itself."""
    return bool(_INTERNAL.search(text))

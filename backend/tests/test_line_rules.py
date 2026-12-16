"""One speaker per dialogue box: narration has no speech, a line has one speaker."""

# ruff: noqa: S101, RUF001

from app.agents.line_rules import line_has_other_speaker, narration_has_speech, own_part


def test_narration_with_quotes_or_speaker_tags_is_rejected() -> None:
    """Flag narration that carries someone's words."""
    assert narration_has_speech("달리가 웃으며 “그럼 걷죠.”라고 말한다.")
    assert narration_has_speech("달리: 그럼 걷죠. 율: 좋아.")
    assert not narration_has_speech("도희가 펜 끝으로 화면의 ‘확인 중’ 문구를 가리킨다.")


def test_a_line_keeps_only_its_own_speaker() -> None:
    """Cut a second speaker's line out of an actor's turn."""
    text = "그렇게 뛰면 세 바퀴 못 가요. 율: 벌써 네 바퀴째야."
    assert line_has_other_speaker(text)
    assert own_part(text) == "그렇게 뛰면 세 바퀴 못 가요."
    assert own_part("오늘은 여기까지예요.") == "오늘은 여기까지예요."

"""A greeting or a short reply at the start of a chat line is not a person."""
from __future__ import annotations

from pathlib import Path

import pytest

from veilbench.detect.rules import NOT_NAMES, RuleDetector

FIELD_WORDS = ("Customer", "User", "From", "Name", "To", "CC")


def people(text: str) -> list[str]:
    return [text[s.start : s.end] for s in RuleDetector().detect(text) if s.label == "PERSON"]


@pytest.mark.parametrize("field", FIELD_WORDS)
def test_no_listed_word_is_a_person_after_a_field_word(field):
    for word in NOT_NAMES:
        for tail in (", my invoice is wrong.", ". You charged the card twice.", " about that."):
            text = f"{field}: {word.capitalize()}{tail}"
            assert people(text) == [], (text, people(text))


@pytest.mark.parametrize("field", FIELD_WORDS)
def test_a_name_behind_a_greeting_is_still_found(field):
    for word in NOT_NAMES:
        text = f"{field}: {word.capitalize()} Megan Foster, the invoice."
        assert "Megan Foster" in people(text), (text, people(text))


def test_a_name_that_only_starts_like_a_listed_word_is_kept():
    for name in ("Noel Cruz", "Hillary Yeo", "Surendra Okafor", "Heyward Nolan"):
        assert people(f"Customer: {name}, hello.") == [name]


def test_the_demo_chat_hides_the_customer_and_no_greeting():
    text = (Path(__file__).parents[1] / "examples" / "support_chat.txt").read_text(encoding="utf-8")
    found = people(text)
    assert "Megan Foster" in found
    assert "Hi" not in found and "Yes" not in found

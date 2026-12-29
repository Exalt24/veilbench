"""Australian Tax File and Medicare numbers: the check digit rules, and when a number is taken for one."""

import random

import pytest

from veilbench import ids
from veilbench.detect.rules import RuleDetector


def found(text: str) -> list[tuple[str, str]]:
    return [(s.label, text[s.start : s.end]) for s in RuleDetector().detect(text)]


def test_the_check_digit_rules():
    assert ids.tfn_valid("123 456 782") and not ids.tfn_valid("123 456 789")
    assert ids.medicare_valid("2123 45670 1") and ids.medicare_valid("2123 45670 1 2")
    assert not ids.medicare_valid("2123 45671 1")  # wrong check digit
    assert not ids.medicare_valid("1123 45679 1")  # right check digit, but a card starts with 2 to 6


@pytest.mark.parametrize(
    "text, number",
    [
        ("My TFN is 123456782.", "123456782"),
        ("tax file number: 12345678", "12345678"),
        ("TFN 123 456 789 (I may have mistyped it)", "123 456 789"),
        ("Medicare card number is 2123456701", "2123456701"),
        ("Medicare no. 2123 45670 1 2", "2123 45670 1 2"),
        ("Here it is, 123 456 782, thanks", "123 456 782"),
        ("The card reads 2123 45670 1 on the front", "2123 45670 1"),
    ],
)
def test_the_number_is_found(text, number):
    assert ("NATIONAL_ID", number) in found(text)


@pytest.mark.parametrize(
    "text",
    [
        "Order 123456782 shipped today",  # unnamed and unprinted: an order number
        "Reference 123 456 789 please",  # printed like a TFN, wrong check digit
        "Medicare covers that visit",
        "Call +61 2 123 456 782",
    ],
)
def test_an_ordinary_number_is_not_called_a_national_id(text):
    assert not [v for label, v in found(text) if label == "NATIONAL_ID"]


def test_every_valid_printed_tfn_is_found_and_no_invalid_one_is():
    rng = random.Random(11)
    for _ in range(400):
        digits = "".join(rng.choice("0123456789") for _ in range(9))
        printed = f"{digits[:3]} {digits[3:6]} {digits[6:]}"
        hit = ("NATIONAL_ID", printed) in found(f"It was {printed} yesterday")
        assert hit == ids.tfn_valid(digits), printed


def test_every_named_number_is_redacted_whatever_its_check_digit():
    rng = random.Random(12)
    for _ in range(200):
        digits = "".join(rng.choice("0123456789") for _ in range(rng.choice((8, 9, 10, 11))))
        name = rng.choice(["TFN", "Tax File Number", "Medicare", "medicare card number"])
        assert ("NATIONAL_ID", digits) in found(f"{name}: {digits} thanks"), (name, digits)

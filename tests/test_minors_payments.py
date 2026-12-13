"""Payment data rules: Luhn plus brand prefix, separators, lengths, security codes, expiry, IBAN and bank accounts."""
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from veilbench import ids
from veilbench.minors import card_brand, detect_payments

VALID = [
    ("4111 1111 1111 1111", "visa"), ("4222222222222", "visa"), ("5555 5555 5555 4444", "mastercard"),
    ("2221 0000 0000 0009", "mastercard"), ("3782 822463 10005", "amex"), ("6011 1111 1111 1117", "discover"),
    ("3530 1113 3330 0000", "jcb"), ("3056 9309 0259 04", "diners"), ("6200 0000 0000 0005", "unionpay"),
]


def labels(text):
    return [(s.label, text[s.start:s.end]) for s in detect_payments(text)]


@pytest.mark.parametrize("number,brand", VALID)
def test_positive_control_every_brand_is_caught(number, brand):
    assert card_brand(number) == brand
    assert labels(f"Card: {number}\n") == [("CARD_NUMBER", number)]


@pytest.mark.parametrize("sep", ["", " ", "-"])
def test_separators_spaces_dashes_and_none(sep):
    n = "4111111111111111"
    shown = sep.join(n[i:i + 4] for i in range(0, 16, 4))
    assert labels(f"paid with {shown} today") == [("CARD_NUMBER", shown)]


@pytest.mark.parametrize("number", ["4111 1111 1111 1112", "5555 5555 5555 4445", "3782 822463 10006"])
def test_luhn_edge_a_wrong_check_digit_is_not_a_card(number):
    assert card_brand(number) is None
    assert labels(f"Card: {number}") == []


def test_luhn_edge_valid_check_digit_without_a_brand_prefix_is_not_a_card():
    assert ids.luhn_valid("9999 9999 9999 9995") and card_brand("9999 9999 9999 9995") is None
    assert labels("Tracking: 9999 9999 9999 9995") == []


@pytest.mark.parametrize("digits,found", [
    ("4222222222222", True),          # 13 digits, the shortest Visa
    ("4000001234983496761", True),    # 19 digits, the longest
    ("411111111111", False),          # 12 digits
    ("41111111111111111111", False),  # 20 digits
])
def test_luhn_edge_lengths_13_to_19(digits, found):
    assert bool(labels(f"number {digits} end")) is found


def test_a_brand_prefix_with_a_length_that_brand_does_not_use_is_not_a_card():
    fourteen_visa = ids.luhn_complete("42222222222", 14)
    sixteen_amex = ids.luhn_complete("378282246310", 16)
    assert ids.luhn_valid(fourteen_visa) and ids.luhn_valid(sixteen_amex)
    assert card_brand(fourteen_visa) is None and card_brand(sixteen_amex) is None


def test_a_card_next_to_an_expiry_keeps_its_own_edges():
    text = "Card: 4111 1111 1111 1111 exp 09/28 CVV 123"
    assert labels(text) == [("CARD_NUMBER", "4111 1111 1111 1111"), ("CARD_EXPIRY", "09/28"), ("CARD_CVV", "123")]
    assert labels("Card: 4111 1111 1111 1111 09 28") == [("CARD_NUMBER", "4111 1111 1111 1111")]  # two more digit groups after the number


def test_masked_cards_and_order_numbers_are_not_findings():
    assert labels("Card on file: **** **** **** 1111") == []
    assert labels("Order ref: 4676599574137383 shipped") == []  # fails the Luhn check


@pytest.mark.parametrize("text,value", [
    ("CVV: 123", "123"), ("cvv=1234", "1234"), ("CVC 987", "987"), ("Security code: 456", "456"), ("card verification code is 321", "321"),
])
def test_security_codes_are_found_by_their_words(text, value):
    assert ("CARD_CVV", value) in labels(text)


@pytest.mark.parametrize("text", ["CVV: 12", "CVV: 12345", "CVV on the back", "the 123 steps"])
def test_digits_that_are_not_a_security_code_are_left_alone(text):
    assert not [l for l in labels(text) if l[0] == "CARD_CVV"]


@pytest.mark.parametrize("text,value", [("Exp: 09/28", "09/28"), ("expiry 12/2029", "12/2029"), ("exp=01/30", "01/30"), ("Valid thru: 11/27", "11/27")])
def test_expiry_needs_a_valid_month_and_its_words(text, value):
    assert ("CARD_EXPIRY", value) in labels(text)


@pytest.mark.parametrize("text", ["Exp: 13/28", "meeting on 09/28", "Exp: 00/28"])
def test_a_date_without_expiry_words_or_with_a_bad_month_is_not_an_expiry(text):
    assert not [l for l in labels(text) if l[0] == "CARD_EXPIRY"]


def test_iban_needs_valid_check_digits():
    good = ids.iban_make("DE", "370400440532013000")
    bad = good[:2] + "00" + good[4:]
    assert ("IBAN", good) in labels(f"IBAN {good}")
    assert not [l for l in labels(f"IBAN {bad}") if l[0] == "IBAN"]


def test_bank_account_number_needs_its_introducing_words():
    assert ("BANK_ACCOUNT", "0123456789") in labels("Bank account number: 0123456789")
    assert not labels("Order number: 0123456789")
    assert not labels("Account number: 12345")


@settings(max_examples=40, deadline=None)
@given(st.sampled_from(["4", "51", "55", "2221", "34", "37", "6011", "65", "3530", "36", "62"]), st.integers(0, 10**6), st.sampled_from(["", " ", "-"]))
def test_any_generated_valid_card_is_found_under_any_separator(prefix, seed, sep):
    length = 15 if prefix in ("34", "37") else 14 if prefix == "36" else 16
    n = ids.luhn_complete(prefix + str(seed).zfill(6)[: length - len(prefix) - 1], length)
    shown = sep.join(n[i:i + 4] for i in range(0, len(n), 4)) if sep else n
    assert ("CARD_NUMBER", shown) in labels(f"paid by {shown}.")

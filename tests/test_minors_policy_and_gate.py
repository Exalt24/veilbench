"""The handling policy (what each finding becomes) and the gate (an output that still shows a card, a code or a minor is refused)."""
import copy
import datetime as dt

import pytest

from veilbench import ids
from veilbench.minors import GateViolation, MinorsPaymentsProfile, Policy, card_brand
from veilbench.minors.policy import ALLOWED, TECHNIQUES, token

AS_OF = dt.date(2026, 7, 1)
UNDER13 = (
    "Child: Mateo Santos\nDate of birth: 2016-03-14\nSwim level: Level 2 (Fish)\nSchool: Lahug Elementary School, Grade 4\n"
    "Parent/guardian: Elena Santos\nGuardian phone: +63 917 555 0142\nGuardian email: elena.santos@mail.example\n"
)
TEEN = UNDER13.replace("2016-03-14", "2011-03-14").replace("Lahug Elementary School, Grade 4", "Lahug National High School, Grade 9")
RECEIPT = "Receipt R-1\nCardholder: Elena Santos\nCard: 4111 1111 1111 1111\nExp: 09/28\nCVV: 123\n"
VALUES = ["Mateo Santos", "2016-03-14", "Level 2 (Fish)", "Lahug Elementary School", "Elena Santos", "917 555 0142", "elena.santos@mail.example",
          "4111 1111 1111 1111", "09/28", "CVV: 123"]


def profile(key=b"k" * 32):
    return MinorsPaymentsProfile(as_of=AS_OF, key=key)


def data():
    return copy.deepcopy(Policy.load().data)


@pytest.mark.parametrize("technique", TECHNIQUES)
@pytest.mark.parametrize("text", [UNDER13, TEEN, RECEIPT])
def test_nothing_of_a_minors_or_payment_record_passes_through_unmodified(text, technique):
    res = profile().protect(text, technique)  # raises if the gate sees a leak
    for v in VALUES:
        assert v not in res.text
    assert "4111111111111111" not in res.text.replace(" ", "").replace("-", "")


def test_the_policy_is_stricter_under_13_than_for_13_to_17():
    young = profile().protect(UNDER13, "pseudonymize").text
    teen = profile().protect(TEEN, "pseudonymize").text
    assert "Child: [CHILD_NAME]\n" in young and "Date of birth: under 13" in young and "Parent/guardian: [GUARDIAN_NAME]\n" in young
    assert "Child: [CHILD_NAME_" in teen and "Date of birth: 2011" in teen and "Parent/guardian: [GUARDIAN_NAME_" in teen
    assert "School: primary school\n" in young and "School: secondary school\n" in teen and "Swim level: beginner\n" in teen


def test_masking_a_card_keeps_the_last_four_and_nothing_else():
    out = profile().protect(RECEIPT, "mask").text
    assert "Card: **** **** **** 1111\n" in out and "CVV: [CARD_CVV]\n" in out and "123" not in out


def test_a_token_is_the_same_for_the_same_value_and_key_and_differs_otherwise():
    assert token(b"a" * 32, "CARD_NUMBER", "4111 1111 1111 1111") == token(b"a" * 32, "CARD_NUMBER", "4111-1111-1111-1111")
    assert token(b"a" * 32, "CARD_NUMBER", "4111 1111 1111 1111") != token(b"b" * 32, "CARD_NUMBER", "4111 1111 1111 1111")
    assert token(b"a" * 32, "CARD_NUMBER", "4111 1111 1111 1111") != token(b"a" * 32, "CARD_NUMBER", "4222 2222 2222 2222")


def test_every_label_has_an_action_for_every_technique_and_none_keeps_the_value():
    p = Policy.load()
    for label in ALLOWED:
        for technique in TECHNIQUES:
            for tier in ("under13", "13to17", "adult"):
                assert p.action(label, technique, tier) in ALLOWED[label]


@pytest.mark.parametrize("edit,why", [
    (lambda d: d["labels"]["CARD_CVV"]["default"].update(mask="mask_last4"), "a security code may only be dropped"),
    (lambda d: d["labels"]["CARD_NUMBER"]["default"].update(redact="keep"), "there is no keep action"),
    (lambda d: d["labels"]["CHILD_NAME"].setdefault("under13", {}).update(pseudonymize="token"), "no token for a child under 13"),
    (lambda d: d["labels"]["CHILD_DOB"].setdefault("under13", {}).update(anonymize="year_only"), "no year of birth for a child under 13"),
    (lambda d: d["labels"]["GUARDIAN_EMAIL"].setdefault("under13", {}).update(pseudonymize="token"), "no token for a guardian's e-mail under 13"),
    (lambda d: d["labels"]["IBAN"]["default"].pop("anonymize"), "every technique needs an action"),
    (lambda d: d["labels"].pop("SCHOOL"), "every label needs an entry"),
])
def test_a_policy_that_lets_something_pass_is_refused_at_load(edit, why):
    d = data()
    edit(d)
    with pytest.raises(ValueError):
        Policy(d)


# ---------------------------------------------------------------- the gate


def planted(text, technique="redact"):
    p = profile()
    spans, tier = p.detect(text)
    return p, spans, p.apply(text, spans, tier, technique)[0]


def test_a_clean_output_passes_the_gate():
    p, spans, out = planted(UNDER13 + RECEIPT)
    assert p.gate(out, UNDER13 + RECEIPT, spans) == []


@pytest.mark.parametrize("plant", ["\nCard: 4111-1111-1111-1111\n", "\ncard number 4111111111111111\n", "\nCVV: 123\n", "\nsecurity code 4567\n",
                                   "\nChild: Mateo Santos\n", "\nDate of birth: 2016-03-14\n", "\nBank account number: 0123456789\n"])
def test_a_planted_leak_makes_the_gate_fail(plant):
    p, spans, out = planted(UNDER13 + RECEIPT)
    assert p.gate(out + plant, UNDER13 + RECEIPT, spans)


def test_a_value_from_the_input_is_refused_even_where_the_detectors_see_nothing_new():
    p, spans, out = planted(UNDER13)
    found = p.gate(out + "Notes: Mateo Santos was here.\n", UNDER13, spans)
    assert [f for f in found if f[3] == "a value found in the input is still there"]


def test_a_card_number_that_was_never_in_the_input_is_refused_by_the_second_layer():
    p, spans, out = planted("Hello there\n")
    found = p.gate(out + "Card: 5555 5555 5555 4444\n", "Hello there\n", spans)
    assert found and found[0][0] == "CARD_NUMBER" and found[0][3] == "found again in the output"


def test_protect_raises_when_the_handling_leaks_and_the_message_never_holds_the_value(monkeypatch):
    p = profile()
    monkeypatch.setattr(MinorsPaymentsProfile, "apply", lambda self, text, spans, tier, technique: (text, {}))
    with pytest.raises(GateViolation) as e:
        p.protect(RECEIPT, "redact")
    assert e.value.findings
    assert "4111" not in str(e.value) and "Elena" not in str(e.value)


def test_enforce_false_returns_the_output_without_the_gate(monkeypatch):
    p = profile()
    monkeypatch.setattr(MinorsPaymentsProfile, "apply", lambda self, text, spans, tier, technique: (text, {}))
    assert p.protect(RECEIPT, "redact", enforce=False).text == RECEIPT


def test_a_mutation_style_check_breaking_the_luhn_rule_makes_the_edge_case_fail(monkeypatch):
    """The Luhn edge case test asserts a wrong check digit is not a card. Break the rule and that assertion must fail."""
    wrong = "4111 1111 1111 1112"
    assert card_brand(wrong) is None
    monkeypatch.setattr(ids, "luhn_valid", lambda number: True)
    assert card_brand(wrong) == "visa"  # the same assertion would now fail, so the test is sensitive to the rule


def test_a_mutation_style_check_dropping_the_brand_prefix_rule_makes_the_unbranded_case_fail(monkeypatch):
    from veilbench.minors import payments

    unbranded = "9999 9999 9999 9995"
    assert card_brand(unbranded) is None
    monkeypatch.setattr(payments, "BRANDS", [("any", tuple(range(13, 20)), lambda d: True)])
    assert card_brand(unbranded) == "any"

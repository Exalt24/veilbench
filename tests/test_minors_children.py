"""Children's data: age from a birth date, the under 13 versus 13 to 17 line, the 18 line, and which fields identify a minor."""
import datetime as dt

import pytest

from veilbench.corpus.families import dob_for_age
from veilbench.minors import MinorsPaymentsProfile, age_on, tier_of

AS_OF = dt.date(2026, 7, 1)


def detect(text, as_of=AS_OF):
    spans, tier = MinorsPaymentsProfile(as_of=as_of).detect(text)
    return tier, [(s.label, text[s.start:s.end]) for s in spans]


def form(age_line="Age: 9", name="Child: Mateo Santos"):
    return f"{name}\n{age_line}\nSwim level: Level 2 (Fish)\nSchool: Lahug Elementary School, Grade 4\nParent/guardian: Elena Santos\nGuardian phone: +63 917 555 0142\n"


@pytest.mark.parametrize("born,as_of,age", [
    (dt.date(2013, 7, 1), dt.date(2026, 7, 1), 13),    # the birthday is today: already 13
    (dt.date(2013, 7, 2), dt.date(2026, 7, 1), 12),    # tomorrow: still 12
    (dt.date(2008, 7, 1), dt.date(2026, 7, 1), 18),
    (dt.date(2008, 7, 2), dt.date(2026, 7, 1), 17),
    (dt.date(2012, 2, 29), dt.date(2026, 2, 28), 13),  # a leap day birthday before it has happened this year
    (dt.date(2012, 2, 29), dt.date(2026, 3, 1), 14),
])
def test_age_on_counts_whole_years_and_the_birthday_itself(born, as_of, age):
    assert age_on(born, as_of) == age


@pytest.mark.parametrize("age,tier", [(0, "under13"), (12, "under13"), (13, "13to17"), (17, "13to17"), (18, "adult"), (40, "adult")])
def test_tier_boundaries_under_13_13_to_17_and_18(age, tier):
    assert tier_of(age) == tier


@pytest.mark.parametrize("age,tier", [(12, "under13"), (13, "13to17"), (17, "13to17"), (18, "adult")])
def test_a_record_takes_its_tier_from_the_age_line(age, tier):
    assert detect(form(f"Age: {age}"))[0] == tier


@pytest.mark.parametrize("edge,tier", [("today", "13to17"), ("tomorrow", "under13")])
def test_a_thirteenth_birthday_today_is_13_and_tomorrow_is_12(edge, tier):
    import random

    born = dob_for_age(random.Random(1), 13 if edge == "today" else 12, AS_OF, edge)
    text = form(f"Date of birth: {born.isoformat()}")
    assert detect(text)[0] == tier


def test_positive_control_a_minors_record_is_caught_field_by_field():
    tier, found = detect(form("Date of birth: 2016-03-14"))
    assert tier == "under13"
    assert found == [("CHILD_NAME", "Mateo Santos"), ("CHILD_DOB", "2016-03-14"), ("SWIM_LEVEL", "Level 2 (Fish)"),
                     ("SCHOOL", "Lahug Elementary School, Grade 4"), ("GUARDIAN_NAME", "Elena Santos"), ("GUARDIAN_PHONE", "+63 917 555 0142")]


def test_an_adult_record_reports_no_child_fields():
    tier, found = detect(form("Age: 18", "Swimmer: Marco Reyes"))
    assert tier == "adult" and found == []


def test_child_fields_with_no_age_are_unknown_and_handled_as_under_13():
    tier, found = detect(form("Preferred class: Saturday"))
    assert tier == "unknown" and ("CHILD_NAME", "Mateo Santos") in found
    spans, _ = MinorsPaymentsProfile(as_of=AS_OF).detect(form("Preferred class: Saturday"))
    out = MinorsPaymentsProfile(as_of=AS_OF).apply(form("Preferred class: Saturday"), spans, "unknown", "pseudonymize")[0]
    assert "[CHILD_NAME]" in out and "[CHILD_NAME_" not in out  # no token: the strict rule


def test_plain_text_with_no_child_field_is_none():
    assert detect("The pool opens at 8 and closes at 6.\nAge: 34\n")[0] == "adult"
    assert detect("The pool opens at 8.")[0] == "none"


def test_the_youngest_child_decides_the_tier():
    text = "Child: Ana Cruz\nAge: 15\nChild: Ben Cruz\nAge: 7\n"
    assert detect(text)[0] == "under13"


def test_an_age_written_in_a_sentence_and_a_name_from_a_cue():
    tier, found = detect("Hi, my name is Elena Santos. My daughter Lia is 7 years old and swims on Saturdays.")
    assert tier == "under13"
    assert ("CHILD_NAME", "Lia") in found and ("CHILD_AGE", "7 years old") in found and ("GUARDIAN_NAME", "Elena Santos") in found


def test_a_birth_date_in_a_sentence_and_one_that_is_not_a_date():
    assert detect("My son Leo was born on March 14, 2016 and likes the pool.")[0] == "under13"
    tier, found = detect("Child: Leo Santos\nDate of birth: 2016-02-30\n")
    assert tier == "unknown" and ("CHILD_DOB", "2016-02-30") in found  # an impossible date is still a finding, and the strict tier applies


def test_an_age_band_written_by_the_policy_is_a_result_and_not_a_new_finding():
    assert detect("Child: [CHILD_NAME]\nAge: under 13\n")[1] == []
    assert detect("Age: 13 to 17\n")[1] == []
    assert detect("School: primary school\nSwim level: beginner\n")[1] == []

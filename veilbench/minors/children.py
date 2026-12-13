"""Children's data rules: who is a minor, and which fields identify one.

A record is a minor's record when a date of birth or an age in it says under 18. The tier is `under13` when the
youngest child is under 13 and `13to17` when the youngest is 13 to 17; the handling policy is stricter for `under13`
(the age line in the FTC COPPA guidance). Age comes from the date of birth as of a given day, so a child whose 13th
birthday is today is already 13. A record with child fields (a swimmer, a school, a parent or guardian) and no age
at all is `unknown`, and unknown is handled as `under13`: with no evidence of age the stricter rule applies.

A record whose only age evidence says 18 or over is `adult`: the profile then reports its payment data only.
"""
from __future__ import annotations

import datetime as dt
import re

from veilbench.detect.rules import DATE_RE, NAME, RuleDetector
from veilbench.schema import Span
from veilbench.transform.ops import _parse_date

SOURCE = "minors"

FIELD_RE = re.compile(r"(?m)^[ \t]*([A-Za-z][A-Za-z /'’-]{1,30}?)[ \t]*[:=][ \t]*(\S.*?)[ \t]*$")

CHILD_KEYS = {"child", "child name", "child's name", "student", "student name", "swimmer", "swimmer name", "participant", "participant name", "learner", "lessons for", "trainee", "applicant"}
GUARDIAN_KEYS = {"parent", "guardian", "parent/guardian", "parent or guardian", "parent name", "guardian name", "mother", "father", "emergency contact"}
CARDHOLDER_KEYS = {"cardholder", "card holder", "cardholder name", "name on card", "billing contact", "account holder"}
GUARDIAN_CONTACT = {"parent phone", "guardian phone", "parent mobile", "guardian mobile", "parent email", "guardian email", "parent address", "guardian address", "parent/guardian phone", "parent/guardian email"}
SCHOOL_KEYS = {"school", "school and class", "school class", "grade", "year level"}
LEVEL_KEYS = {"swim level", "swimming level", "level", "skill level"}
DOB_KEYS = {"dob", "date of birth", "birth date", "birthdate", "born"}
AGE_KEYS = {"age"}

CUE_CHILD_RE = re.compile(rf"(?i:\bmy (?:son|daughter|child|kid|boy|girl|nephew|niece)(?:,| is)?\s+(?:(?:named|called)\s+)?)({NAME})")
AGE_PHRASES = [
    re.compile(r"(?i)\b(\d{1,2})(?:[- ]years?[- ]old|[- ]yo|[- ]y/o)\b"),
    re.compile(r"(?i)\baged?\s+(\d{1,2})\b(?!\s*(?:to|-)\s*\d)"),
    re.compile(r"(?i)\(age[: ]\s*(\d{1,2})\)"),
]
LEVEL_RE = re.compile(r"\bLevel\s+\d(?:\s*\([A-Za-z ]{3,20}\))?")
SCHOOL_RE = re.compile(r"\b(?:[A-Z][\w'’.-]*\s+){1,4}(?:(?:Elementary|Primary|Central|High|Senior High|Junior High) School|Academy)\b")
AGE_VALUE_RE = re.compile(r"(\d{1,2})(?!\d)(?!\s*(?:to|-)\s*\d)")

# What the policy writes in place of a value. A value that is one of these is a result, not a finding.
GENERALISED = {"primary school", "secondary school", "school", "beginner", "intermediate", "advanced", "swim level", "under 13", "13 to 17"}
GUARDIAN_LABELS = {"GUARDIAN_NAME", "GUARDIAN_PHONE", "GUARDIAN_EMAIL", "HOME_ADDRESS"}
CHILD_LABELS = {"CHILD_NAME", "CHILD_DOB", "CHILD_AGE", "SCHOOL", "SWIM_LEVEL"}
MINOR_LABELS = CHILD_LABELS | GUARDIAN_LABELS


def age_on(born: dt.date, as_of: dt.date) -> int:
    """Whole years of age on `as_of`: a birthday that falls on `as_of` has already happened."""
    return as_of.year - born.year - ((as_of.month, as_of.day) < (born.month, born.day))


def tier_of(age: int, strict_under: int = 13, minor_under: int = 18) -> str:
    if age < strict_under:
        return "under13"
    return "13to17" if age < minor_under else "adult"


def _norm_key(k: str) -> str:
    return re.sub(r"\s+", " ", k.strip().lower())


def _real_value(v: str) -> bool:
    """False for a placeholder, a mask or an alias: those are results of handling, never new findings."""
    return bool(re.match(r"[A-Za-z0-9À-ÿ]", v)) and v.strip().lower() not in GENERALISED


def _dob_age(value: str, as_of: dt.date) -> int | None:
    try:
        parsed = _parse_date(value)
        return age_on(parsed[0], as_of) if parsed else None
    except ValueError:
        return None


def detect_children(text: str, as_of: dt.date, payment_spans: list[Span], strict_under: int = 13, minor_under: int = 18) -> tuple[list[Span], str]:
    """The children's spans of `text` and the record tier: under13, 13to17, unknown, adult or none."""
    taken = list(payment_spans)
    found: list[Span] = []
    ages: list[int] = []
    adult_seen = False

    def free(a: int, b: int) -> bool:
        return b > a and not any(a < s.end and s.start < b for s in taken + found)

    def add(a: int, b: int, label: str, canon: str = "") -> None:
        if free(a, b):
            found.append(Span(a, b, label, SOURCE, canon))

    def note_age(age: int | None, a: int, b: int, label: str) -> None:
        nonlocal adult_seen
        if age is None:
            add(a, b, label, "")  # a birth date or age that cannot be read: flagged, tier unknown
        elif age < minor_under:
            ages.append(age)
            add(a, b, label, str(age))
        else:
            adult_seen = True

    rule_spans = [s for s in RuleDetector().detect(text) if not any(s.start < p.end and p.start < s.end for p in payment_spans)]

    for m in FIELD_RE.finditer(text):
        key, a, b = _norm_key(m.group(1)), m.start(2), m.end(2)
        value = text[a:b]
        if key in CHILD_KEYS or key in GUARDIAN_KEYS or key in CARDHOLDER_KEYS:
            value = re.split(r"\s+[(\[]", value)[0].rstrip(" ,;")
            if _real_value(value) and re.match(r"[A-ZÀ-ÖØ-Þ]", value):
                label = "CHILD_NAME" if key in CHILD_KEYS else "CARDHOLDER_NAME" if key in CARDHOLDER_KEYS else "GUARDIAN_NAME"
                add(a, a + len(value), label)
        elif key in SCHOOL_KEYS and _real_value(value):
            add(a, b, "SCHOOL")
        elif key in LEVEL_KEYS and _real_value(value):
            add(a, b, "SWIM_LEVEL")
        elif key in DOB_KEYS and DATE_RE.fullmatch(value) and _real_value(value):
            note_age(_dob_age(value, as_of), a, b, "CHILD_DOB")
        elif key in AGE_KEYS:
            am = AGE_VALUE_RE.match(value)
            if am:
                note_age(int(am.group(1)), a + am.start(1), a + am.end(1), "CHILD_AGE")
        elif key in GUARDIAN_CONTACT:
            wanted = "EMAIL" if "email" in key else "ADDRESS" if "address" in key else "PHONE"
            for s in rule_spans:
                if s.label == wanted and a <= s.start and s.end <= b:
                    if key in GUARDIAN_CONTACT:
                        add(s.start, s.end, {"EMAIL": "GUARDIAN_EMAIL", "PHONE": "GUARDIAN_PHONE", "ADDRESS": "HOME_ADDRESS"}[wanted])

    for s in rule_spans:  # a birth date given in a sentence ("born on March 14, 2016") and not in a field
        if s.label == "DATE_OF_BIRTH" and free(s.start, s.end):
            note_age(_dob_age(text[s.start:s.end], as_of), s.start, s.end, "CHILD_DOB")
    for rx in AGE_PHRASES:
        for m in rx.finditer(text):
            if free(m.start(), m.end()):
                note_age(int(m.group(1)), m.start(), m.end(), "CHILD_AGE")
    for m in CUE_CHILD_RE.finditer(text):
        add(m.start(1), m.end(1), "CHILD_NAME")

    labels = {s.label for s in found}
    if ages:
        tier = tier_of(min(ages), strict_under, minor_under)
    elif adult_seen:
        tier = "adult"
    elif labels & (CHILD_LABELS | GUARDIAN_LABELS):
        tier = "unknown"
    else:
        tier = "none"

    if tier in ("none", "adult"):
        found = [s for s in found if s.label == "CARDHOLDER_NAME"]
        return found, tier

    # in a minor's record the other contact details and signatures are the family's
    wanted = {"EMAIL": "GUARDIAN_EMAIL", "PHONE": "GUARDIAN_PHONE", "ADDRESS": "HOME_ADDRESS", "PERSON": "GUARDIAN_NAME"}
    for s in rule_spans:
        if s.label in wanted and free(s.start, s.end):
            add(s.start, s.end, wanted[s.label])
    for m in LEVEL_RE.finditer(text):  # a swim level named in a sentence or a receipt line
        add(m.start(), m.end(), "SWIM_LEVEL")
    for m in SCHOOL_RE.finditer(text):  # a school written out in a sentence ("at Osmena Elementary School")
        add(m.start(), m.end(), "SCHOOL")
    return sorted(found), tier

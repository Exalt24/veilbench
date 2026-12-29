"""One alias per person inside a conversation: the rules as examples, then as properties over many random chats."""
from __future__ import annotations

import random
import re

import pytest

from veilbench.boundary import ALIAS_RE, Boundary, StreamScrubber, Vault
from veilbench.detect.pipeline import build_component
from veilbench.evaluation.chat_run import make_chat, run
from veilbench.schema import Span
from veilbench.transform import convo

KEY = b"a-key-for-the-convo-tests-only"
RULES = build_component("rules")


def boundary(link: bool = True, names: list[str] | None = None) -> Boundary:
    return Boundary(RULES.detect, Vault(KEY), {"PERSON": names or []}, link=link)


def ids(text: str) -> list[str]:
    return [m.group(2) for m in ALIAS_RE.finditer(text) if m.group(1) == "PERSON"]


def test_first_name_and_title_take_the_full_names_alias_and_restore_exactly():
    b = boundary()
    text = "Customer: Hi, this is Megan Foster.\nAgent: Thanks Megan.\nCustomer: Mrs. Foster wants a call. Megan is waiting."
    out = b.scrub(text).text
    assert len(set(ids(out))) == 1 and len(ids(out)) == 4
    assert b.restore(out).text == text


def test_without_linking_each_spelling_is_its_own_person():
    out = boundary(link=False).scrub("Customer: Hi, this is Megan Foster.\nAgent: Thanks, Megan\nCustomer: Mrs. Foster here.").text
    assert len(set(ids(out))) == 3


def test_a_name_that_is_a_word_does_not_catch_the_word_and_a_lower_case_name_is_still_found():
    b = boundary()
    text = "Customer: Hi, this is Will Cruz.\nAgent: Thanks Will\nAgent: I will call, will."
    out = b.scrub(text).text
    b.egress(out)
    assert "I will call, will." in out and "Will" not in out
    out = boundary().scrub("Customer: Hi, this is Megan Foster.\nAgent: thanks megan, done.").text
    assert "megan" not in out.lower()


def test_two_people_with_one_first_name_are_never_joined():
    text = "Hi, this is Megan Foster. Dear Megan Cruz, hello. Thanks, Megan"
    out = boundary().scrub(text).text
    first, second, bare = ids(out)
    assert len({first, second, bare}) == 3


def test_mr_and_mrs_in_one_chat_are_two_people():
    text = "Hi, this is Megan Foster. Mr. Foster paid it. Mrs. Foster is not happy."
    out = boundary().scrub(text).text
    full, his, hers = ids(out)
    assert his != hers and full not in {his, hers}


def test_a_lone_title_and_family_name_is_still_linked():
    out = boundary().scrub("Hi, this is Megan Foster. Mrs. Foster is not happy.").text
    assert len(set(ids(out))) == 1


@pytest.mark.parametrize("full,short", [("Michelle de Guzman", "de Guzman"), ("Jose dela Cruz", "dela Cruz"), ("Ana de la Torre", "de la Torre")])
def test_a_family_name_with_particles_is_one_name(full, short):
    out = boundary().scrub(f"Good day, I am {full}. Note for Ms. {short}: call back.").text
    assert short.split()[-1] not in out and len(set(ids(out))) == 1


def test_a_partly_found_name_is_widened_not_dropped():
    text = "Michelle de Guzman wrote. Ms. de Guzman again."
    half = text.index("Ms. de")

    def half_blind(t: str) -> list[Span]:  # a detector that finds the full name and only "Ms. de" of the second mention
        return [Span(0, 18, "PERSON", "stat"), Span(half, half + 6, "PERSON", "stat")] if t == text else []

    assert "Guzman" not in Boundary(half_blind, Vault(KEY)).scrub(text).text


def test_a_middle_initial_that_looks_like_a_title_still_makes_a_full_name():
    out = boundary().scrub("Hi, this is Albert G. Baker. Note for Mrs. Baker, thanks Albert").text
    assert len(set(ids(out))) == 1


def test_a_model_guess_of_another_type_gives_way_to_a_known_name_but_a_rule_does_not():
    text = "Michelle Cruz wrote. No worries Michelle, call 0419 588 142."
    at = text.index("Michelle,")

    def says(source: str):
        def detect(t: str) -> list[Span]:
            return [Span(0, 13, "PERSON", "stat"), Span(at, at + 8, "DATE_OF_BIRTH", source)] if t == text else []
        return detect

    guessed = Boundary(says("stat"), Vault(KEY)).scrub(text).text
    assert "DATE_OF_BIRTH" not in guessed and len(set(ids(guessed))) == 1
    ruled = Boundary(says("rules"), Vault(KEY)).scrub(text).text
    assert "DATE_OF_BIRTH" in ruled


def test_the_listed_staff_name_is_replaced_by_its_first_name_alone():
    text = "Agent: I'll raise it with Dave in accounts."
    assert "Dave" in boundary().scrub(text).text
    assert "Dave" not in boundary(names=["Dave Nguyen"]).scrub(text).text


@pytest.mark.parametrize("line", ["Customer: My card was charged.", "Customer: This is wrong.", "Customer: When will it come?", "Customer: Good morning, all.", "Customer: Refund has not arrived.", "Hi, this is Good day service."])
def test_the_word_a_sentence_starts_with_is_not_a_person(line):
    assert not [s for s in RULES.detect(line) if s.label == "PERSON"]


def test_a_stream_links_a_later_first_name_and_restores_exactly():
    text = "Customer: Hi, this is Megan Foster, about my roof.\n" + "Agent: one moment please while I look that up for you. " * 4 + "\nAgent: Thanks Megan, all done."
    for size in (7, 64, 500):
        b = boundary()
        stream = StreamScrubber(b)
        out = "".join(stream.feed(text[i:i + size]) for i in range(0, len(text), size)) + stream.flush()
        assert len(set(ids(out))) == 1 and b.restore(out).text == text, size


def test_a_long_name_that_arrives_in_pieces_is_still_one_person():
    text = "Hi, this is Carlos Dolores Arias Serrano. " + "Do you offer a student discount for this plan? " * 4 + "Thanks, Carlos"
    for size in (1, 5, 16, 40):
        b = boundary()
        stream = StreamScrubber(b, holdback=24)
        out = "".join(stream.feed(text[i:i + size]) for i in range(0, len(text), size)) + stream.flush()
        assert len(set(ids(out))) == 1 and b.restore(out).text == text, size


FIRST = ["Megan","Dave", "Maria", "Jose", "Ana", "Will", "Ma.", "Grace"]
LAST = ["Foster", "Cruz", "dela Cruz", "de Guzman", "Lee", "Smith"]
LINES = ["Hi, this is {full}.", "Thanks, {first}.", "Note for Mr. {last}.", "Note for Mrs. {last}.", "Dear {full}, hello.", "{first} will call.", "My order is late.", "This is the second time."]


def world(seed: int) -> tuple[str, list[str]]:
    rng = random.Random(seed)
    people = [f"{rng.choice(FIRST)} {rng.choice(LAST)}" for _ in range(rng.randint(1, 4))]
    lines = []
    for _ in range(rng.randint(2, 10)):
        person = rng.choice(people)
        first, _, last = person.partition(" ")
        lines.append("Customer: " + rng.choice(LINES).format(full=person, first=first, last=last))
    return "\n".join(lines), people


@pytest.mark.parametrize("seed", range(250))
def test_random_chats_keep_the_rules(seed):
    text, people = world(seed)
    b = boundary()
    out = b.scrub(text).text
    assert b.restore(out).text == text
    b.egress(out)
    written = [p for p in people if p in text]
    for person in written:
        assert person not in out
    # one alias id never stands for two different full names
    owners: dict[str, set[str]] = {}
    for alias in ALIAS_RE.finditer(out):
        surface = b.vault.original("PERSON", alias.group(2), int(alias.group(3) or 0)) if alias.group(1) == "PERSON" else None
        if surface and convo.is_full(re.sub(r"^(?:Mrs?|Ms)\.?\s+", "", surface)):
            owners.setdefault(alias.group(2), set()).add(re.sub(r"^(?:Mrs?|Ms)\.?\s+", "", surface))
    assert all(len(names) == 1 for names in owners.values()), owners
    # the same chat fed in pieces still restores exactly
    b2 = boundary()
    stream = StreamScrubber(b2)
    size = random.Random(seed + 1).randint(3, 200)
    streamed = "".join(stream.feed(text[i:i + size]) for i in range(0, len(text), size)) + stream.flush()
    assert b2.restore(streamed).text == text


def test_the_measured_run_is_seeded_and_counts_add_up():
    a, b = run(20, 5, RULES.detect), run(20, 5, RULES.detect)
    assert a == b
    for row in a["rows"].values():
        assert row["customer_mentions_readable"] <= row["customer_mentions"] and row["chats_restored_exactly"] == 20
    text, mentions, staff = make_chat(random.Random(1), partner=True)
    assert all(text[s:e] for _, s, e in mentions) and any(w == "partner" for w, _, _ in mentions) and staff

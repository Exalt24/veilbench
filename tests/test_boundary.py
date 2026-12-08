import json
import random
import re

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from veilbench.boundary import ALIAS_RE, Boundary, BoundaryViolation, StreamRestorer, StreamScrubber, Vault
from veilbench.corpus import people as P
from veilbench.corpus.generate import generate_corpus
from veilbench.detect.rules import RuleDetector
from veilbench.schema import SECRET_TYPES, Span

KEY = b"boundary-test-key-0123456789abcd"
RULES = RuleDetector()
FILLER = "the order was late and we moved it again so please check that for us before friday because the warehouse closed".split()


def boundary(key: bytes = KEY, **kw) -> Boundary:
    return Boundary(RULES.detect, Vault(key), **kw)


def secret_free(text: str) -> bool:
    return not any(s.label in SECRET_TYPES for s in RULES.detect(text))


def world_text(seed: int, secrets: bool = True) -> str:
    """A document with every kind of identifier in it, a different person for each, and filler between them. No later text decides what an earlier one means."""
    rng = random.Random(seed)
    parts: list[str] = []
    makers = [
        lambda p: f"my name is {p.full}.",
        lambda p: f"you can write to {p.email} about it.",
        lambda p: f"call {P.phone_surface(rng, p)[0]} after lunch.",
        lambda p: f"the iban is {p.iban}.",
        lambda p: f"it came from {p.ip} last night.",
        lambda p: f"ship it to {p.address}.",
    ]
    if secrets:  # a card number counts as a secret: it is replaced and never stored
        makers.append(lambda p: f"the token is {P.make_secret(rng, rng.choice(['jwt', 'generic']))[1]} for now.")
        makers.append(lambda p: f"the card is {P.card_surface(rng, p)[0]}.")
    for _ in range(rng.randint(3, 9)):
        p = P.make_person(random.Random(rng.random()), ["en", "es", "ph", "de"])
        parts.append(" ".join(rng.choices(FILLER, k=rng.randint(2, 40))))
        parts.append(rng.choice(makers)(p))
    return " ".join(parts) + "\n"


def streamed(b: Boundary, text: str, sizes: list[int], **kw) -> tuple[str, StreamScrubber]:
    sc = StreamScrubber(b, **kw)
    out, i, k = [], 0, 0
    while i < len(text):
        n = sizes[k % len(sizes)]
        out.append(sc.feed(text[i:i + n]))
        i, k = i + n, k + 1
    out.append(sc.flush())
    return "".join(out), sc


# ---------------------------------------------------------------- aliases and the way back
@settings(max_examples=40, deadline=None)
@given(st.integers(0, 100_000))
def test_the_text_comes_back_exactly_when_it_held_no_secret(seed):
    text = world_text(seed, secrets=False)
    b = boundary()
    s = b.scrub(text)
    assert not RULES.detect(s.text)
    back = b.restore(s.text, s.issued)
    assert back.text == text
    assert not back.unknown and not back.dropped and not back.unrestorable


def test_a_secret_is_never_stored_and_stays_a_placeholder():
    rng = random.Random(3)
    jwt = P.make_secret(rng, "jwt")[1]
    key = P.make_secret(rng, "generic")[1]
    text = f"hello, my token is {jwt} and the other key is {key} thanks"
    b = boundary()
    s = b.scrub(text)
    assert jwt not in s.text and key not in s.text
    dump = b.vault.dump()
    assert jwt not in dump and key not in dump
    assert jwt.lower() not in dump.lower() and key.lower() not in dump.lower()   # not even a case folded spelling
    back = b.restore(s.text, s.issued)
    assert back.text == s.text and len(back.unrestorable) == 2


def test_the_same_value_gets_the_same_alias_under_one_key_and_another_under_a_second():
    text = "write to maria.santos@example.com please"
    a1, a2 = boundary().scrub(text).text, boundary().scrub(text).text
    other = boundary(b"another-key-0123456789abcdef!!").scrub(text).text
    assert a1 == a2 and a1 != other
    assert "maria.santos" not in a1


def test_another_spelling_of_one_value_shares_the_alias_and_comes_back_as_written():
    b = boundary()
    text = "first Maria.Santos@Example.com then maria.santos@example.com again"
    s = b.scrub(text)
    ids = [m.group(2) for m in ALIAS_RE.finditer(s.text)]
    assert len(ids) == 2 and ids[0] == ids[1]
    assert s.text.count(".1]") == 1
    assert b.restore(s.text).text == text


def test_an_alias_nobody_issued_is_reported_and_left_alone_and_a_dropped_one_is_named():
    b = boundary()
    s = b.scrub("write to maria.santos@example.com please")
    invented = "[EMAIL_00000000]"
    back = b.restore(f"{invented} and nothing else", s.issued)
    assert back.text == f"{invented} and nothing else"
    assert back.unknown == [invented] and back.dropped == s.issued


def test_text_that_looks_like_an_alias_is_aliased_too_and_an_original_is_never_restored_twice():
    b = boundary()
    text = "the ticket says [EMAIL_deadbeef] and also mail maria.santos@example.com"
    s = b.scrub(text)
    assert "[EMAIL_deadbeef]" not in s.text
    assert b.restore(s.text).text == text
    # an original that itself looks like an alias comes back as that text, and is not read again
    b2 = boundary()
    s2 = b2.scrub("keep [PERSON_cafebabe] as it is")
    assert b2.restore(s2.text).text == "keep [PERSON_cafebabe] as it is"


def test_a_model_that_changes_the_case_of_an_alias_still_gets_its_value_back():
    b = boundary()
    s = b.scrub("write to maria.santos@example.com please")
    assert b.restore(s.text.lower()).text == "write to maria.santos@example.com please"


def test_a_vault_that_was_saved_restores_in_another_process():
    b = boundary()
    s = b.scrub("write to maria.santos@example.com or Maria.Santos@Example.com")
    again = Boundary(RULES.detect, Vault.load(KEY, b.vault.dump()))
    assert again.restore(s.text).text == "write to maria.santos@example.com or Maria.Santos@Example.com"
    assert json.loads(b.vault.dump())


def test_two_values_that_meet_on_one_id_get_different_ids_and_keep_them():
    v = Vault(KEY)
    first = v.alias_for("a@example.com", "EMAIL")
    ident = ALIAS_RE.match(first).group(2)
    w = Vault(KEY)
    from veilbench.boundary import Entry
    w.entries[("EMAIL", ident)] = Entry("EMAIL", "someone-else", ["someone else"])
    w._by_canon[("EMAIL", "someone-else")] = ident
    second = w.alias_for("a@example.com", "EMAIL")
    assert second != first and w.alias_for("a@example.com", "EMAIL") == second
    assert w.original("EMAIL", ALIAS_RE.match(second).group(2), 0) == "a@example.com"


def test_the_customers_own_list_is_found_without_a_pattern():
    b = boundary(dictionary={"ORG": ["Project Kestrel", "Acme Holdings"]})
    s = b.scrub("we are talking to ACME holdings about project kestrel next week")
    assert "kestrel" not in s.text.lower() and "acme" not in s.text.lower()
    assert b.restore(s.text).text == "we are talking to ACME holdings about project kestrel next week"


def test_a_value_seen_before_is_found_again_even_where_no_pattern_fits():
    b = boundary()
    b.scrub("my name is Maria Santos and that is all")
    s = b.scrub("later, the file said Maria Santos was not available")
    assert "Maria Santos" not in s.text


# ---------------------------------------------------------------- the gate
def test_clean_text_leaves_with_a_record_that_holds_no_content():
    b = boundary()
    s = b.scrub("write to maria.santos@example.com please, also call +63 917 555 0142")
    rel = b.egress(s.text)
    assert rel.aliases == 2 and len(rel.sha256) == 64 and "maria" not in repr(rel)


def test_a_value_the_vault_holds_is_refused_even_where_no_detector_would_find_it():
    b = boundary()
    b.scrub("my name is Maria Santos and the email is maria.santos@example.com")
    with pytest.raises(BoundaryViolation) as e:
        b.egress("the summary mentions Maria Santos in the third line")
    assert "Maria" not in str(e.value) and e.value.findings[0][0] == "PERSON"


def test_an_identifier_the_detectors_find_is_refused_and_the_message_names_no_value():
    b = boundary()
    with pytest.raises(BoundaryViolation) as e:
        b.egress("reach me at never.seen@example.com")
    assert "never.seen" not in str(e.value)


def test_an_alias_read_as_an_identifier_by_a_detector_does_not_stop_the_release():
    class Greedy:
        def detect(self, text):
            return [Span(m.start(), m.end(), "PERSON", "greedy") for m in ALIAS_RE.finditer(text)]

    b = Boundary(lambda t: RULES.detect(t) + Greedy().detect(t), Vault(KEY))
    s = b.scrub("write to maria.santos@example.com please")
    b.egress(s.text)


def test_the_value_after_a_password_cue_is_an_alias_and_leaves_clean_but_a_real_one_does_not():
    b = boundary()
    s = b.scrub("the password is Sunrise#4821tig for the portal")
    assert "Sunrise" not in s.text
    b.egress(s.text)
    with pytest.raises(BoundaryViolation):
        b.egress(s.text + " and the password is Maple!77zzz")


# ---------------------------------------------------------------- streaming
@settings(max_examples=30, deadline=None)
@given(st.integers(0, 100_000), st.lists(st.integers(1, 300), min_size=1, max_size=6))
def test_any_chunking_gives_the_text_a_single_pass_gives(seed, sizes):
    text = world_text(seed)
    batch = boundary().scrub(text).text
    out, sc = streamed(boundary(), text, sizes)
    assert out == batch


@settings(max_examples=25, deadline=None)
@given(st.integers(0, 100_000), st.integers(1, 40))
def test_streamed_text_restores_and_nothing_readable_crosses_in_pieces(seed, size):
    text = world_text(seed, secrets=False)
    b = boundary()
    out, sc = streamed(b, text, [size])
    assert not RULES.detect(out)
    assert b.restore(out, sc.issued).text == text


def test_a_secret_longer_than_the_holdback_is_never_cut_open():
    # a token whose middle part alone is longer than the holdback: no pattern fits it until its last part has started to arrive
    secret = "eyJ" + "hdrAbc12" * 4 + ".eyJ" + "payLoad9" * 30 + "." + "sigSig77" * 6
    assert len(secret) > 3 * 96 and RULES.detect(secret)
    text = "note one two three four five six " + secret + " and the rest of the note follows here for a while"
    for size in (1, 5, 17, 60):
        out, _ = streamed(boundary(), text, [size])
        assert "payLoad9" not in out and "hdrAbc12" not in out and "sigSig77" not in out, size


def test_a_cue_just_before_the_cut_still_finds_the_name_after_it():
    text = "hello there. " * 12 + "my name is Maria Santos and I need help. " + "thanks again for the quick answer. " * 6
    for size in (1, 3, 11):
        out, _ = streamed(boundary(), text, [size])
        assert "Maria Santos" not in out, size


def test_each_piece_is_timed_and_the_tail_is_held_until_the_end():
    b = boundary()
    sc = StreamScrubber(b, holdback=40)
    first = sc.feed("write to maria.santos@exam")
    assert first == ""  # nothing can be sent yet: the address is not whole
    rest = sc.feed("ple.com and then a long enough tail so that the first part is safe to send out now")
    assert "maria" not in rest and sc.flush() != "" and len(sc.latencies_ms) == 3


def test_nothing_is_lost_when_there_is_nothing_to_find():
    text = "just words, " * 30
    out, _ = streamed(boundary(), text, [7])
    assert out == text


def test_generated_tickets_round_trip_through_the_stream_when_they_hold_no_secret():
    checked = 0
    for rec in generate_corpus(120, 11):
        if rec.kind not in ("ticket", "transcript") or not secret_free(rec.text):
            continue
        b = boundary()
        out, sc = streamed(b, rec.text, [9])
        assert b.restore(out, sc.issued).text == rec.text
        checked += 1
    assert checked >= 10


def test_a_card_number_is_not_in_the_vault_dump_in_any_spelling():
    b = boundary()
    first = b.scrub("the card is 4111 1111 1111 1111 please")
    dump = b.vault.dump()
    assert "4111" not in dump and "1111111111111111" not in dump
    again = b.scrub("the card is 4111-1111-1111-1111 please")
    assert again.text == first.text   # the same card still gets the same alias


def test_a_secret_keeps_its_alias_after_the_vault_is_saved_and_loaded():
    b = boundary()
    secret = "sk_" + "live_51Hq8vK2eZvKYlo2C0a9XbQ7d"   # built in two pieces so a secret scanner does not read a test value as a key
    b.scrub(f"token {secret} here")
    reloaded = type(b.vault).load(b.vault.key, b.vault.dump())
    assert reloaded.alias_for(secret, "API_KEY") == b.vault.alias_for(secret, "API_KEY")
    assert len(reloaded.entries) == len(b.vault.entries)


# ---------------------------------------------------------------- streaming the way back
def restored_in_pieces(b: Boundary, text: str, sizes: list[int], expect=()) -> tuple[str, StreamRestorer]:
    rs = StreamRestorer(b, expect)
    out, i, k = [], 0, 0
    while i < len(text):
        n = sizes[k % len(sizes)]
        out.append(rs.feed(text[i:i + n]))
        i, k = i + n, k + 1
    out.append(rs.flush())
    return "".join(out), rs


@settings(max_examples=40, deadline=None)
@given(st.integers(0, 100_000), st.lists(st.integers(1, 40), min_size=1, max_size=6))
def test_any_chunking_restores_what_one_pass_restores(seed, sizes):
    b = boundary()
    s = b.scrub(world_text(seed))
    one = b.restore(s.text, s.issued)
    out, rs = restored_in_pieces(b, s.text, sizes, s.issued)
    assert out == one.text
    assert rs.unknown == one.unknown and rs.unrestorable == one.unrestorable and rs.dropped == one.dropped


@settings(max_examples=60, deadline=None)
@given(st.integers(0, 100_000), st.lists(st.sampled_from(["[", "]", "[PERSON_3fa9", "[EMAIL_", "_", ".1]", "[x]", "word ", " ", "[PERSON_3fa9c1d2]", "[SECRET_00000000]"]), min_size=1, max_size=25), st.lists(st.integers(1, 12), min_size=1, max_size=5))
def test_bracket_noise_and_half_aliases_never_change_what_comes_back(seed, noise, sizes):
    b = boundary()
    issued = b.scrub(world_text(seed, secrets=False)).issued or ["[PERSON_3fa9c1d2]"]
    rng = random.Random(seed)
    pieces = [rng.choice(issued) if n == "word " and rng.random() < 0.5 else n for n in noise]
    text = "".join(pieces)
    out, rs = restored_in_pieces(b, text, sizes)
    one = b.restore(text)
    assert out == one.text and rs.unknown == one.unknown


def test_an_alias_cut_at_every_position_still_comes_back():
    b = boundary()
    s = b.scrub("write to maria.santos@example.com about the order please")
    text = "Sure. I will write to " + s.issued[0] + " today."
    for cut in range(1, len(text)):
        rs = StreamRestorer(b, s.issued)
        out = rs.feed(text[:cut]) + rs.feed(text[cut:]) + rs.flush()
        assert out == "Sure. I will write to maria.santos@example.com today.", cut
        assert not rs.dropped and not rs.unknown


def test_the_restorer_holds_back_at_most_one_alias_length():
    b = boundary()
    rs = StreamRestorer(b)
    sent = rs.feed("hello [" + "a" * 200)          # an open bracket that never becomes an alias
    assert sent.startswith("hello ") and len(rs._buf) <= 31
    assert rs.feed("]") + rs.flush() != "" and rs._buf == ""
    held = StreamRestorer(b)
    assert held.feed("see [PERSON_3fa") == "see " and held._buf == "[PERSON_3fa"
    assert held.flush() == "[PERSON_3fa"            # what never closed is sent as the text it was


def test_a_made_up_alias_and_a_dropped_one_are_reported_through_the_stream():
    b = boundary()
    s = b.scrub("the person is Maria Santos and the mail is maria.santos@example.com")
    reply = "Done for [PERSON_deadbeef] only"
    out, rs = restored_in_pieces(b, reply, [3], s.issued)
    assert out == reply and rs.unknown == ["[PERSON_deadbeef]"]
    assert rs.dropped == list(dict.fromkeys(s.issued))

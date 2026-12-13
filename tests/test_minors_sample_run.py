"""The generated swim school sample and the measured run: determinism, ground truth against the detector, and the gate over every output."""
import datetime as dt
import hashlib
import json

import pytest

from veilbench.corpus.families import AS_OF, dob_for_age, generate_families
from veilbench.evaluation.minors_run import leaked, run, to_markdown
from veilbench.minors import MinorsPaymentsProfile, age_on
from veilbench.minors.policy import TECHNIQUES


@pytest.fixture(scope="module")
def recs():
    return generate_families(60, 5)


@pytest.fixture(scope="module")
def profile():
    return MinorsPaymentsProfile(as_of=AS_OF)


def test_the_sample_is_deterministic_for_a_seed_and_differs_for_another():
    def sha(seed):
        return hashlib.sha256(json.dumps([(r.id, r.text) for r in generate_families(30, seed)]).encode()).hexdigest()

    assert sha(5) == sha(5) and sha(5) != sha(6)


def test_ground_truth_offsets_point_at_the_value(recs):
    for r in recs:
        for s in r.spans:
            assert r.text[s.start:s.end].strip() == r.text[s.start:s.end] and s.end > s.start


def test_generated_ages_match_their_birth_dates_on_the_reference_day(recs):
    for r in recs:
        for s in r.spans:
            if s.label == "CHILD_DOB":
                from veilbench.transform.ops import _parse_date

                assert age_on(_parse_date(r.text[s.start:s.end])[0], AS_OF) == int(s.canon)


def test_birthday_edge_dates_are_exactly_today_or_tomorrow():
    import random

    rng = random.Random(0)
    assert dob_for_age(rng, 13, AS_OF, "today") == dt.date(2013, 7, 1)
    assert age_on(dob_for_age(rng, 12, AS_OF, "tomorrow"), AS_OF) == 12


def test_every_card_number_security_code_and_bank_value_in_the_sample_is_found(recs, profile):
    for r in recs:
        spans, _ = profile.detect(r.text)
        for g in r.spans:
            if g.label in ("CARD_NUMBER", "CARD_CVV", "CARD_EXPIRY", "IBAN", "BANK_ACCOUNT"):
                assert any(s.label == g.label and s.iou(g) >= 0.5 for s in spans), (r.id, g.label)


def test_every_minors_record_gets_its_true_tier(recs, profile):
    for r in recs:
        assert profile.detect(r.text)[1] == r.meta["tier"], (r.id, r.meta)


def test_the_looks_like_a_card_cases_are_not_findings(recs, profile):
    negatives = [(r, n) for r in recs for n in r.negatives]
    assert negatives
    for r, n in negatives:
        spans, _ = profile.detect(r.text)
        assert not [s for s in spans if s.overlaps(n)], (r.id, r.text[n.start:n.end])


@pytest.mark.parametrize("technique", TECHNIQUES)
def test_the_gate_passes_every_output_of_every_technique_and_nothing_is_readable(recs, profile, technique):
    for r in recs:
        res = profile.protect(r.text, technique)  # raises GateViolation on any leak
        for s in r.spans:
            if s.label in ("CARD_NUMBER", "CARD_CVV", "CARD_EXPIRY", "CHILD_NAME", "CHILD_DOB", "GUARDIAN_PHONE", "GUARDIAN_EMAIL", "IBAN", "BANK_ACCOUNT"):
                assert not leaked(s.label, r.text[s.start:s.end], res.text), (r.id, s.label)


def test_leaked_sees_a_value_in_every_spelling_and_not_a_masked_one():
    assert leaked("CARD_NUMBER", "4111 1111 1111 1111", "x 4111-1111-1111-1111 y")
    assert not leaked("CARD_NUMBER", "4111 1111 1111 1111", "x **** **** **** 1111 y")
    assert leaked("CARD_CVV", "123", "CVV: 123") and not leaked("CARD_CVV", "123", "total 123 items")
    assert leaked("CHILD_NAME", "Lia Cruz", "note: lia cruz arrived") and not leaked("CHILD_NAME", "Lia", "Julia arrived")


def test_the_cli_protects_a_file_and_writes_the_measured_run(tmp_path, capsys):
    from veilbench.cli import main

    form = tmp_path / "form.txt"
    form.write_text("Child: Mateo Santos\nAge: 9\nCard: 4111 1111 1111 1111 exp 09/28 CVV 123\n", encoding="utf-8")
    assert main(["minors-protect", str(form), "--technique", "mask", "--as-of", "2026-07-01"]) == 0
    out = capsys.readouterr().out
    assert "**** **** **** 1111" in out and "Mateo" not in out and "123" not in out
    doc = tmp_path / "run.md"
    assert main(["minors", "--n", "5", "--seed", "2", "--out", str(tmp_path), "--doc", str(doc)]) == 0
    assert doc.read_text(encoding="utf-8").startswith("# Minors and payment data: measured run") and (tmp_path / "minors_payments.json").exists()


def test_the_measured_run_reports_what_it_counted_and_the_generic_pipeline_leaks_what_the_profile_does_not():
    res = run(25, 3)
    rows = {(r["method"], r["technique"]): r for r in res["handling"]}
    for t in TECHNIQUES:
        mine = rows[("minors and payment profile", t)]
        assert mine.get("card_readable", 0) == 0 and mine.get("cvv_readable", 0) == 0 and mine.get("gate_refused", 0) == 0
    assert rows[("generic rules + existing technique", "mask")]["cvv_readable"] == res["totals"]["security_codes"] > 0
    for kind, v in res["planted_leaks"].items():
        assert v["planted"] > 0 and v["refused"] == v["planted"], kind
    md = to_markdown(res, "veilbench minors --n 25 --seed 3")
    assert "Command: `veilbench minors --n 25 --seed 3`" in md and "| CARD_NUMBER |" in md

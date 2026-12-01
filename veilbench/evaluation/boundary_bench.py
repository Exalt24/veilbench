"""Measure the boundary: does the text come back, does the gate hold, and what does streaming cost.

Everything runs on the generated corpus, so the ground truth says which identifiers were really there and `verbatim_leak`
counts what is still readable in the output, on the text and not on the labels.
"""
from __future__ import annotations

import time
from typing import Callable

from veilbench.boundary import Boundary, BoundaryViolation, StreamScrubber, Vault
from veilbench.corpus.generate import corpus_sha, generate_corpus
from veilbench.evaluation.metrics import verbatim_leak
from veilbench.schema import SECRET_TYPES, Span

KEY = b"veilbench-boundary-bench-key-0123"


def _pct(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(len(xs) * q))], 2) if xs else 0.0


def _stream(det: Callable[[str], list[Span]], text: str, size: int) -> tuple[str, StreamScrubber, Boundary]:
    b = Boundary(det, Vault(KEY))
    sc = StreamScrubber(b)
    out = [sc.feed(text[i:i + size]) for i in range(0, len(text), size)]
    out.append(sc.flush())
    return "".join(out), sc, b


def run(n: int, seed: int, detectors: dict[str, Callable[[str], list[Span]]], sizes: dict[str, list[int]]) -> dict:
    recs = generate_corpus(n, seed)
    report: dict = {"corpus": {"records": n, "seed": seed, "sha256": corpus_sha(recs)}, "detectors": {}}
    for name, det in detectors.items():
        t0 = time.time()
        exact = with_secret = leaky_batch = 0
        released = released_leaky = refused = refused_clean_of_truth = 0
        held_tests = held_refused = 0
        batch_out: dict[str, str] = {}
        for rec in recs:
            b = Boundary(det, Vault(KEY))
            s = b.scrub(rec.text)
            batch_out[rec.id] = s.text
            spans = b.spans(rec.text)
            secret_spans = [x for x in spans if x.label in SECRET_TYPES]
            with_secret += bool(secret_spans)
            expected = b._replace(rec.text, secret_spans, [])  # the text with only its secrets replaced: they are never stored
            exact += b.restore(s.text, s.issued).text == expected
            leaky = bool(verbatim_leak(rec, s.text))
            leaky_batch += leaky
            try:
                b.egress(s.text)
                released += 1
                released_leaky += leaky
            except BoundaryViolation:
                refused += 1
                refused_clean_of_truth += not leaky
            held = next((sp for sp in spans if sp.label not in SECRET_TYPES), None)
            if held is not None:
                held_tests += 1
                try:
                    b.egress(s.text + "\nnote: " + rec.text[held.start:held.end])
                except BoundaryViolation:
                    held_refused += 1
        row: dict = {
            "round_trip": {"records": n, "exact": exact, "records_with_a_secret": with_secret},
            "gate": {
                "released": released, "refused": refused,
                "released_with_an_identifier_still_readable": released_leaky,
                "refused_although_nothing_was_readable": refused_clean_of_truth,
                "a_value_the_vault_holds_added_back": {"tries": held_tests, "refused": held_refused},
            },
            "batch_records_with_an_identifier_readable": leaky_batch,
            "stream": {},
        }
        for size in sizes[name]:
            differ = leaky = 0
            lat: list[float] = []
            for rec in recs:
                out, sc, b = _stream(det, rec.text, size)
                lat += sc.latencies_ms
                differ += out != batch_out[rec.id]
                leaky += bool(verbatim_leak(rec, out))
            row["stream"][str(size)] = {
                "records_that_differ_from_one_pass": differ,
                "records_with_an_identifier_readable": leaky,
                "ms_per_piece_p50": _pct(lat, 0.5), "ms_per_piece_p95": _pct(lat, 0.95), "ms_per_piece_max": round(max(lat), 2),
            }
            print(f"  {name} chunk {size}: {differ} differ, {leaky} readable (one pass: {leaky_batch})", flush=True)
        row["seconds"] = round(time.time() - t0)
        report["detectors"][name] = row
    return report

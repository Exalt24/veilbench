# Tests

Commands: `python -m pytest` (the whole suite) and `python scripts/mutation_check.py` (breaks one guard at a time in a temporary copy). The summary of the last mutation run is in [`test-runs/mutation_check.txt`](test-runs/mutation_check.txt).

## What the suite covers

The suite mixes unit tests with Hypothesis property tests. With perfect detection no technique leaves an identifier of its own record readable, over random corpora. A pseudonym is the same every time under one key and almost never under another. Every k-anonymous group has at least k rows, for any k. Laplace noise has no measurable bias. FF1 matches the NIST vectors and decrypts back. The text comes back exactly through the boundary, and any chunking of a stream gives what a single pass gives.

The minors and payment profile has four files: `test_minors_payments.py` (a positive control for each of seven card brands, Luhn edge cases with a wrong check digit, a valid digit with no brand prefix, 12, 13, 19 and 20 digits, spaces, dashes and none, security codes, expiry months, IBAN and bank account words), `test_minors_children.py` (the birthday itself, a leap day birthday, the under 13, 13 to 17 and 18 lines, the youngest child deciding, unknown age), `test_minors_policy_and_gate.py` (no action keeps a value, the loader refuses a policy that lets something pass, planted leaks the gate must fail on, and two tests that break one rule on purpose and show the edge case test would then fail) and `test_minors_sample_run.py` (the seeded swim school sample against its ground truth, the gate over every output of every technique, and the measured run).

## The mutation check

[`scripts/mutation_check.py`](../scripts/mutation_check.py) removes one guard at a time (the Luhn check, a check letter, the key in the pseudonym hash, the split that keeps k rows, the noise scale, the Luhn and brand prefix checks of the card rule, the under 13 line, the policy loader's refusals and the gate's two layers among them) and requires a failing test for each. A mutant counts as caught only when a test fails; a syntax error or a crashed runner does not count. Its first full run left six mutants alive and one pointing at code that had changed. Two were guards made dead by another one and were deleted. Four had no test that reached them and got one.

# More measured results

Result sections that used to sit in the README, moved here to keep the README short. The commands and the raw numbers are the ones in the README's Run it list and in [`test-runs/`](test-runs/).

## What the corpus is

Every record is written by seeded code in [`veilbench/corpus/`](../veilbench/corpus/): people from nine name cultures (Philippine and Spanish among them), with e-mails, phone numbers in four countries, addresses, national ID shapes with real check digits, Luhn valid cards, IBANs that pass mod 97, API keys in nine vendor shapes, and JWTs. They appear in support tickets, call transcripts, JSON with six schema layouts, CSV with five, logs and file listings, beside look-alikes that are not identifiers (order numbers, version strings, commit hashes, UUIDs). The ground truth is recorded while the text is built, so every span offset is exact. Every identifier comes from those generators.

## Privacy techniques and an attack on them

All on a generated population of 3,000 people with zip, birth year and gender, and an attacker who holds a named list of everyone ([`privacy.json`](test-runs/privacy.json)):

- **Linkage attack.** On 1,513 released rows with exact values the attacker re-identifies 722 (47.7%); 61.3% of rows are unique and the measured k is 1. After Mondrian k-anonymity the measured k is 5 and no row is re-identified, at 4.6% information loss. k of 25 costs 21.2%.
- **Differential privacy.** A Laplace count at epsilon 0.1 is off by 9.9 on average (theory 10) and at epsilon 1 by 1.00, over 20,000 draws each. Against a membership attack the attacker is right 100% of the time at no noise, 70% at epsilon 1 and 52% at epsilon 0.1 (chance is 50%).
- **Format preserving masking.** Digit identifiers are encrypted with FF1 (NIST SP 800-38G), which reproduces the published sample vectors ([`tests/test_ids_and_fpe.py`](../tests/test_ids_and_fpe.py)); a card stays Luhn valid and an IBAN still validates.
- **Names across documents.** `Maria Santos`, `SANTOS, MARIA` and `M. Santos` get one pseudonym and `Mario Santos` does not. At a threshold of 0.96, 80.9% of 2,150 name variants land in their person's cluster and none of 30 near twin pairs merge; 0.90 recovers 90.3% and merges 24 twins ([`cross_document_names.json`](test-runs/cross_document_names.json)).

## Schema drift, hidden fields, odd formats

[`veilbench/structured.py`](../veilbench/structured.py) never assumes which field holds what: it walks every JSON value and key, opens a string that is itself JSON, treats a mostly one type column as that type, uses a field name as a hint and never a requirement, and falls back to a plain text pass if a structured step fails. On 192 JSON and 80 CSV records (keys renamed to `f1` or `Nme`, a name inside a notes field, a key inside an escaped JSON string) with the rules alone it leaves an identifier readable in 107 JSON records against 137 for a flat pass, and in 61 CSV records against 69 ([`robustness.json`](test-runs/robustness.json)). With the statistical model both paths leave 0 of 272, so there the structure buys nothing and costs about 17 times the time.

## The boundary: what the numbers say

`veilbench scrub` swaps each identifier for a keyed alias like `[EMAIL_9c01ab33]`, the same value giving the same alias every time and another spelling of it a variant (`.1`), and `veilbench restore` puts the originals back from the vault. Design and costs: [`BOUNDARY.md`](BOUNDARY.md); numbers: [`boundary.json`](test-runs/boundary.json).

- **The text comes back.** On the 800 records it came back exactly in all 800, with rules and with rules plus the model. Secrets turn up in about half of them, so those come back as placeholders on purpose.
- **The gate.** Adding a value the vault holds to a clean text was refused 794 of 794 times with rules and 800 of 800 with the model. A gate is only as good as its detectors: with rules plus the model it released 743 of 800 outputs, 36 still showing an identifier nothing had found, and refused 57, 54 of them for a false alarm.
- **The stream.** In pieces of 1,024 characters 1 record of 800 differs from a single pass with rules (2 with the model); at one character 23 do, mostly a name that only an e-mail address later in the record gives away, which had already gone out. Per piece the p95 is 1.1 ms with rules and 20 ms with the model.

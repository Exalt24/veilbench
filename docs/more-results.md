# More measured results

Result sections that used to sit in the README, moved here to keep the README short. The commands and the raw numbers are the ones in the README's Run it list and in [`test-runs/`](test-runs/).

## What the corpus is

Every record is written by seeded code in [`veilbench/corpus/`](../veilbench/corpus/): people from nine name cultures (Philippine and Spanish among them), with e-mails, phone numbers in four countries, addresses, national ID shapes with real check digits, Luhn valid cards, IBANs that pass mod 97, API keys in nine vendor shapes, and JWTs. They appear in support tickets, call transcripts, JSON with six schema layouts, CSV with five, logs and file listings, beside look-alikes that are not identifiers (order numbers, version strings, commit hashes, UUIDs). The ground truth is recorded while the text is built, so every span offset is exact. Every identifier comes from those generators.

The rules also find Australian tax file numbers and Medicare numbers, either named (`TFN`, `tax file number`, `Medicare`) or printed in their usual groups with a right check digit. They are not in the corpus, so no figure here measures them; [`tests/test_au_ids.py`](../tests/test_au_ids.py) covers them. The same rules find Australian street addresses with a state and postcode, New Zealand street addresses in the main cities, a BSB with the account number beside it, a labelled driver licence, and labelled New Zealand IRD and NHI numbers.

## Privacy techniques and an attack on them

All on a generated population of 3,000 people with zip, birth year and gender, and an attacker who holds a named list of everyone ([`privacy.json`](test-runs/privacy.json)):

- **Linkage attack.** On 1,513 released rows with exact values the attacker re-identifies 722 (47.7%); 61.3% of rows are unique and the measured k is 1. After Mondrian k-anonymity the measured k is 5 and no row is re-identified, at 4.6% information loss. k of 25 costs 21.2%.
- **Differential privacy.** A Laplace count at epsilon 0.1 is off by 9.9 on average (theory 10) and at epsilon 1 by 1.00, over 20,000 draws each. Against a membership attack the attacker is right 100% of the time at no noise, 70% at epsilon 1 and 52% at epsilon 0.1 (chance is 50%).
- **Format preserving masking.** Digit identifiers are encrypted with FF1 (NIST SP 800-38G), which reproduces the published sample vectors ([`tests/test_ids_and_fpe.py`](../tests/test_ids_and_fpe.py)); a card stays Luhn valid and an IBAN still validates.
- **Names across documents.** `Maria Santos`, `SANTOS, MARIA` and `M. Santos` get one pseudonym and `Mario Santos` does not. At a threshold of 0.96, 80.9% of 2,150 name variants land in their person's cluster and none of 30 near twin pairs merge; 0.90 recovers 90.3% and merges 24 twins ([`cross_document_names.json`](test-runs/cross_document_names.json)).

## Schema drift, hidden fields, odd formats

[`veilbench/structured.py`](../veilbench/structured.py) never assumes which field holds what: it walks every JSON value and key, opens a string that is itself JSON, treats a mostly one type column as that type, uses a field name as a hint and never a requirement, and falls back to a plain text pass if a structured step fails. On 192 JSON and 80 CSV records (keys renamed to `f1` or `Nme`, a name inside a notes field, a key inside an escaped JSON string) with the rules alone it leaves an identifier readable in 107 JSON records against 137 for a flat pass, and in 61 CSV records against 69 ([`robustness.json`](test-runs/robustness.json)). With the statistical model both paths leave 0 of 272, so there the structure buys nothing and costs about 17 times the time.

## One alias per person across a conversation

A support chat names a customer in full once and then says "Megan" or "Mrs. Cole". Aliased spelling by spelling that is three people, which is wrong for training data. [`veilbench/transform/convo.py`](../veilbench/transform/convo.py) gives a short mention the full name's alias when exactly one full name in the text could own it, and searches the rest of the text for the first and family name, since a bare first name often has no cue a detector can see. Command: `veilbench chat --n 500 --seed 21` ([`chat.json`](test-runs/chat.json)), rules plus the statistical model, on generated chats from one template (not real conversations).

| | each spelling on its own | linked in the conversation | linked, with a staff list |
|---|---|---|---|
| customer name mentions still readable, of 2,000 | 197 | 0 | 0 |
| staff first name mentions still readable, of 670 | 451 | 383 | 0 |
| chats where the customer has one alias, of 500 | 0 | 435 | 434 |
| partner merged into the customer, of 100 chats with a partner | 0 | 35 | 35 |
| text restored exactly, of 500 | 500 | 500 | 500 |

The 65 chats that keep two aliases are all ones that also mention a partner as "Mr." and the same family name: with both a "Mr." and a "Mrs." or "Ms." in one chat, neither titled mention is linked. The 35 merges are the cases the text cannot tell apart, such as a partner written as "Mr. Cole" where the customer is only ever "Dr. Cole". A member of staff who is only ever called by first name is not found by a detector often enough, so pass your own list: `veilbench scrub notes.txt --names staff.txt`. A name that is also a word ("Will", "May") is replaced wherever it stands capitalised, which leans to removing too much. In a stream the linking looks backwards only.

## The boundary: what the numbers say

`veilbench scrub` swaps each identifier for a keyed alias like `[EMAIL_9c01ab33]`, the same value giving the same alias every time and another spelling of it a variant (`.1`), and `veilbench restore` puts the originals back from the vault. Design and costs: [`BOUNDARY.md`](BOUNDARY.md); numbers: [`boundary.json`](test-runs/boundary.json).

- **The text comes back.** On the 800 records it came back exactly in all 800, with rules and with rules plus the model. Secrets turn up in about half of them, so those come back as placeholders on purpose.
- **The gate.** Adding a value the vault holds to a clean text was refused 794 of 794 times with rules and 800 of 800 with the model. A gate is only as good as its detectors: with rules plus the model it released 744 of 800 outputs, 26 still showing an identifier nothing had found, and refused 56, 55 of them for a false alarm.
- **The stream.** A stream can only look backwards, so a name that only later text gives away has already gone out. In pieces of 1,024 characters 80 records of 800 differ from a single pass with rules (65 with the model), and with the model the records left readable are 27 at that size, as in one pass, and 29 at smaller ones. Per piece the p95 stays under 1 ms with rules and under 18 ms with the model.

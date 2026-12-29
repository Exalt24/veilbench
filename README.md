# veilbench

[![CI](https://github.com/Exalt24/veilbench/actions/workflows/ci.yml/badge.svg)](https://github.com/Exalt24/veilbench/actions/workflows/ci.yml)

Finds personal data and secrets in raw data, removes them five ways, and measures what each way costs and leaks.

![A generated support ticket through redact, mask, pseudonymize, anonymize and synthesize, with the identifiers still readable counted after each](docs/demo.gif)

*A real run of `veilbench demo`: one generated ticket, what the detector found, and the text after each technique. The frames are the command's own output ([`scripts/make_demo_gif.py`](scripts/make_demo_gif.py)).*

**Proof:** on 800 generated records with 4,512 labelled identifiers, rules plus a statistical model leave an identifier readable in 5% of redacted records (39 of 800), against 59% for rules alone. On three layouts that model never trained on the same configuration leaves one in 37% of 300 records, and spaCy added to it brings that to 18%. 577 tests pass, and a mutation check that breaks the code one guard at a time is caught by a real test failure 111 times out of 111 ([`test-runs/mutation_check.txt`](docs/test-runs/mutation_check.txt)). CI: [green on `main`](https://github.com/Exalt24/veilbench/actions/workflows/ci.yml).

## What it is

Data that goes into training, evaluation or a data generator has to be cleaned first, and a cleaner is only as good as its worst miss. This repo builds the cleaner and then tries to break it: detectors compared on recall, precision, latency and cost, a leak counted on the output and not on the labels, odd formats and hidden fields, and a linkage attack on the anonymized data. A minors and payment data profile adds card numbers, security codes and children's records, each with its own handling policy and a gate that refuses a leak.

**What the corpus is.** Every record is written by seeded code in [`veilbench/corpus/`](veilbench/corpus/): people from nine name cultures, with e-mails, phones, addresses, national IDs, Luhn valid cards, IBANs, API keys and JWTs, in tickets, transcripts, JSON, CSV, logs and file listings, beside look-alikes (order numbers, version strings, commit hashes). The ground truth is recorded while the text is built, so every span offset is exact. The full list is in [`docs/more-results.md`](docs/more-results.md).

## Measured results

Command: `veilbench benchmark` (raw output: [`docs/test-runs/benchmark.md`](docs/test-runs/benchmark.md), [`benchmark.json`](docs/test-runs/benchmark.json)). Corpus: 800 records, 4,512 labelled spans, 1,849 hard negatives, seed 7, sha256 `cba2e93e7d815941`. A span counts as found when it has the right type and at least half overlap. F2 weights recall four times as much as precision. "Readable after redaction" means an identifier can still be read in the output; it is counted on the text, not on the labels.

| configuration | precision | recall | F2 | readable after redaction | hard negatives flagged | p50 ms | p95 ms | compute s per 1,000 records |
|---|---|---|---|---|---|---|---|---|
| rules | 0.989 | 0.825 | 0.854 | 59% | 0% | 0.32 | 0.78 | 0.38 |
| rules + statistical model | 0.873 | 0.953 | 0.936 | 5% | 2% | 12.2 | 20.2 | 13.2 |
| rules + statistical model + spaCy | 0.731 | 0.954 | 0.899 | 5% | 13% | 24.9 | 41.3 | 26.3 |
| rules + statistical model + GLiNER PII | 0.711 | 0.956 | 0.894 | 4% | 59% | 83.9 | 187.0 | 98.1 |
| spaCy alone | 0.295 | 0.218 | 0.230 | 98% | 10% | 12.0 | 24.2 | 13.1 |
| GLiNER PII alone | 0.641 | 0.591 | 0.600 | 77% | 58% | 71.5 | 170.6 | 84.9 |

Latency is wall time per record on one 16 core CPU, no GPU. The models are `en_core_web_sm` and `xx_ent_wiki_sm` (spaCy 3.8) and `knowledgator/gliner-pii-small-v1.0` (Apache 2.0).

**The LLM second pass, on 120 records.** `openai/gpt-oss-120b` (Groq) sees the text with everything found so far replaced by `[X]` and lists what is left. On the first 120 records rules + statistical model + GLiNER leave an identifier readable in 5 and adding the LLM pass leaves 0, at p50 568 ms against 87 ms ([`benchmark.md`](docs/test-runs/benchmark.md), [`llm_cache.jsonl`](docs/test-runs/llm_cache.jsonl)). A slice that size shows what the pass does, not a general rate.

**The statistical model was trained on this generator, so read the next table too.** It learned from 1,500 other generated records but shares the generator's way of writing, so its scores above are friendly. [`benchmark_ood.md`](docs/test-runs/benchmark_ood.md) scores the same configurations on 300 records in three layouts it never trained on (an e-mail thread, meeting notes, a chat export; 2,350 spans, seed 17):

| configuration | precision | recall | F2 | readable after redaction |
|---|---|---|---|---|
| rules | 0.934 | 0.674 | 0.713 | 87% |
| rules + statistical model | 0.753 | 0.843 | 0.823 | 37% |
| rules + statistical model + spaCy | 0.659 | 0.878 | 0.823 | 18% |
| rules + statistical model + GLiNER PII | 0.712 | 0.893 | 0.850 | 31% |

Rules are exact on validated identifiers (cards, IBANs, keys, e-mail, IP) and weak on names (recall 0.54). GLiNER flags look-alikes freely: 59% of the hard negatives.

### Schema drift, hidden fields, odd formats

[`veilbench/structured.py`](veilbench/structured.py) never assumes which field holds what. On 272 records with renamed keys and hidden fields the rules alone leave an identifier readable in 168 against 206 for a flat pass, and with the statistical model both leave 0 ([`robustness.json`](docs/test-runs/robustness.json), detail in [`docs/more-results.md`](docs/more-results.md)).

### The five techniques, measured on a downstream task

On 1,200 generated tickets ([`utility.json`](docs/test-runs/utility.json)) a six category classifier scores 0.775 on raw text and 0.786 to 0.817 after any technique. The techniques differ on the join key (246 customers): pseudonyms keep all 246, redaction leaves 1, masking 241. [`docs/DECISIONS.md`](docs/DECISIONS.md) has the table.

### Privacy techniques and an attack on them

On a generated population of 3,000 people, an attacker who holds a named list of everyone re-identifies 722 of 1,513 released rows (47.7%); after Mondrian k-anonymity the measured k is 5 and no row is re-identified, at 4.6% information loss ([`privacy.json`](docs/test-runs/privacy.json)). Digit identifiers are masked with FF1 (NIST SP 800-38G), which reproduces the published vectors ([`tests/test_ids_and_fpe.py`](tests/test_ids_and_fpe.py)). Differential privacy and cross document names: [`docs/more-results.md`](docs/more-results.md).

### The boundary: aliases out, originals back, a gate, a stream

`veilbench scrub` swaps each identifier for a keyed alias like `[EMAIL_9c01ab33]` and `veilbench restore` puts the originals back from the vault; a secret is replaced and never stored. A gate refuses a text that still shows an identifier, and a stream scrubber holds back the tail so a name is not split between two pieces. Design: [`docs/BOUNDARY.md`](docs/BOUNDARY.md); numbers: [`boundary.json`](docs/test-runs/boundary.json).

A full name, a later "Megan" and "Mrs. Cole" get one alias: on 500 generated chats, readable customer mentions fall from 197 of 2,000 to 0, and a same-named partner is merged in 35 of 100 ([detail](docs/more-results.md)).

The text comes back exactly in 800 of 800 records. The gate refused a vault value added to a clean text 794 of 794 times with rules, and with rules plus the model it released 26 outputs that still showed an identifier nothing had found. In 1,024 character pieces, with the model, 65 records differ from one pass and as many stay readable ([counts](docs/more-results.md)).

### Minors and payment data

[`veilbench/minors/`](veilbench/minors/) is a detection profile for the data of a swim school: children's records and card payments. It finds a card number (a Luhn valid run of 13 to 19 digits with a real brand prefix), the security code, the expiry, an IBAN and a bank account number, and a child's name, birth date, age, school, swim level and a guardian's name and contact details. A record is a minor's record when a birth date or age in it says under 18, with the tier (under 13 or 13 to 17) taken from the youngest child on a given day; a record with child fields and no age is handled as under 13. [`policy.json`](veilbench/minors/policy.json) gives every finding an action for each technique and has no action that keeps a value; under 13 it allows no token and no year of birth, because a stable token follows a child across records. A gate refuses an output that still shows a card number, a security code or a minor's identifier. The PCI Security Standards Council and FTC COPPA pages the rules come from are quoted with URLs and read dates in [`docs/minors-and-payments-sources.md`](docs/minors-and-payments-sources.md).

Command: `veilbench minors` ([`docs/minors-payments-run.md`](docs/minors-payments-run.md)). Sample: 1,036 generated records from 300 made up families (seed 11), with 287 card numbers, 158 security codes and 671 minors' records.

- **Found.** 287 of 287 card numbers across seven brands, 158 of 158 security codes, and the right tier for 671 of 671 minors' records, including 198 of 198 children aged 12, 13, 17 or 18 and 37 of 37 whose birthday is the reference day or the next. Order numbers, tracking numbers and masked cards raised 0 false alarms.
- **Readable after handling.** With the profile, in all four techniques, no card number, security code, child's name or birth date can be read in any of the 1,036 outputs. The existing generic rules with the existing five techniques leave all 158 security codes readable and a child's name or birth date in 822 of 915 records; their pseudonymize and synthesize put a card shaped number in 138 and 349 outputs.
- **The gate** refused 0 of 4,144 profile outputs and all of the planted leaks: 287 of 287 card numbers, 158 of 158 security codes, 915 of 915 child's names and 413 of 413 birth dates added to a redacted output.
- **Still readable:** 8 values, each a school written as an abbreviation (`Lahug ES`) in an e-mail. The gate cannot see what the detectors missed.

## How it fits together

The detectors, the merge, the five transformations, the evaluation and the boundary are drawn in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Run it

You need Python 3.11 or newer. Nothing needs an account. The GLiNER weights (326 MB) download from Hugging Face on first use, and the LLM pass needs a `GROQ_API_KEY` in the environment and is skipped without it.

```
python -m venv .venv
.venv\Scripts\activate          # Windows
source .venv/bin/activate       # macOS and Linux
pip install -e ".[dev,models]"
python -m spacy download en_core_web_sm && python -m spacy download xx_ent_wiki_sm
veilbench demo                  # one record through all five techniques
export VEILBENCH_KEY="a secret of at least 16 characters"   # it decides every alias
veilbench scrub notes.txt --vault vault.json > out.txt      # aliases out, and a refusal to write a text that still shows an identifier
veilbench restore out.txt --vault vault.json                # the originals back
```

Each of these writes under `docs/test-runs/`:

```
veilbench corpus                           # statistics and the sha256 of the generated corpus
veilbench benchmark --no-llm               # the detector table above (a few minutes with the models)
veilbench benchmark --split ood --n 300 --seed 17 --no-llm
veilbench privacy                          # k-anonymity, differential privacy, the linkage attack
veilbench utility | xdoc | techniques | robustness
veilbench boundary                         # the round trip, the egress gate and the stream (docs/test-runs/boundary.json)
veilbench minors                           # the minors and payment data profile on generated swim school records (docs/minors-payments-run.md)
veilbench anonymize file.json --technique pseudonymize
veilbench minors-protect form.txt --technique redact       # the policy applied to one file; exit 3 and nothing written if the gate refuses
```

A benchmark that is stopped (`--max-seconds`) resumes from the `.work/` folder.

## Tests

```
python -m pytest                           # 577 tests, about 40 seconds
python scripts/mutation_check.py           # breaks 111 guards one at a time, in a temporary copy
```

The suite mixes unit tests with Hypothesis property tests: with perfect detection no technique leaves an identifier of its own record readable, FF1 matches the NIST vectors, and any chunking of a stream gives what a single pass gives. The minors and payment profile has Luhn edge cases, the under 13 and 13 to 17 line, planted leaks the gate must fail on and tests that break a rule on purpose. [`scripts/mutation_check.py`](scripts/mutation_check.py) removes one guard at a time (the Luhn check, the card brand prefix, the under 13 line, the gate's two layers, the key in the pseudonym hash) and requires a failing test for each; output: [`docs/test-runs/mutation_check.txt`](docs/test-runs/mutation_check.txt). What each file covers: [`docs/tests.md`](docs/tests.md).

## Limits

- **The corpus is generated by the same code that trains the statistical model.** Its scores are for that corpus and for the held-out layouts above. Treat them as a comparison between methods, not as a rate to expect on other data.
- **The rules have no name list.** A name is found only from a cue (a title, "my name is", a signature) or because its parts appear in an e-mail address in the text. An address is found only in US, Philippine, Spanish, Australian and New Zealand street forms (New Zealand in the main cities), not inside a file path.
- **The minors and payment profile detects the patterns it knows.** It was built and tested on generated swim school records written by the same code as its rules, so its 0 readable and 287 of 287 describe that sample, and a school's own records will vary from it. A mistyped card number is missed, a school is read only after a field name or as `Lahug Elementary School`, and a child only from a field name, a cue such as `my son` or an age phrase. It cannot tell whether COPPA covers an operator or consent was given, and it is not legal advice or a compliance certification.
- **The LLM pass was measured on 120 records** (a free key's daily token limit), so the claim for it is what it found there, not a rate.
- **Names cannot always be told apart.** A bare `Ms. Santos` that fits two people is linked to neither, so cross document recall stops near 81%.
- **k-anonymity covers three columns.** It says nothing about a sensitive column shared by a whole group.
- **Pseudonymized names need a stored map** to reverse; digit identifiers decrypt with the key.
- **CPU only.** Latency is from one machine with 16 cores and no GPU.

## Stack

Python 3.13, NumPy, scikit-learn (the statistical detector and the utility classifier), `cryptography` (AES for FF1), spaCy, GLiNER, Hypothesis and pytest, and `openai/gpt-oss-120b` on Groq for the LLM pass.

## License

MIT, see [LICENSE](LICENSE).

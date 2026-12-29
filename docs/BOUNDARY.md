# The boundary: aliases out, originals back, a gate, and a stream

Source: [`veilbench/boundary.py`](../veilbench/boundary.py), tests in [`tests/test_boundary.py`](../tests/test_boundary.py), measurements from `veilbench boundary` in [`test-runs/boundary.json`](test-runs/boundary.json). Every number below is read from that file. The corpus is the generated one from the README, so each figure says what it was measured against.

## What it is for

A customer's text is scrubbed before an outside model reads it and put back after. The part that has to hold is the boundary itself: what is captured, what is replaced, what is put back, and what is refused.

## Design decisions and what each costs

**Aliases come from a keyed hash, not a counter.** `[PERSON_3fa9c1d2]` is the first 8 hex digits of HMAC-SHA256 over the label and the value. The same value gets the same alias in every document and every run, so the outside model can still tell that two mentions are one party, and a different key gives different aliases. A counter (`PERSON_1`) would give the same value different aliases in two documents and would reveal how many people a document mentions. The price: the key is now sensitive, and two different values can meet on one id, which the vault settles by giving the later one the next id (tested by forcing a collision).

**One value, several spellings, exact restore.** `Maria.Santos@Example.com` and `maria.santos@example.com` share an alias, and the second spelling gets a variant number (`[EMAIL_9c01ab33.1]`). The vault keeps each spelling it saw, so the restored text is the text that went in, byte for byte. Collapsing both to one stored form would be tidier and would silently rewrite the customer's text.

**One person, one alias, inside a text.** "Megan Cole", "Megan" and "Mrs. Cole" share an alias when only one full name in the text could own the short form. Two people called Megan stay apart, and so do a "Mr. Cole" and a "Mrs. Cole", because a wrong link joins two people's records and a missed one only splits one. The price is the case nothing in the text can settle, such as a partner who shares the family name and is never named in full. Measured on generated chats in [`more-results.md`](more-results.md); `Boundary(..., link=False)` turns it off.

**A secret is never stored.** An API key, token, password or card number gets an alias, but the vault records no spelling for it, so there is nothing to restore and the placeholder stays a placeholder after the round trip. A reversible secret would make the vault the most valuable file in the building; the vault keeps only a keyed hash of a secret (so the same key still gets the same alias), and the test dumps the vault and looks for the secret in it, in its own spelling and in a lower case one.

**Text that already looks like an alias is aliased too.** If the input contains `[PERSON_deadbeef]`, a restore would turn it into whatever the vault holds under that id, or flag it as forged. It gets its own alias instead, and comes back as the text it was. The restore is a single pass, so an original that looks like an alias is never read again.

**The gate checks two things and fails closed.** Before text leaves, it blanks the aliases this vault issued (a model that reads `[PHONE_12345678]` as a phone number would stop every release), then looks for every value the vault holds and runs the detectors. Any finding raises `BoundaryViolation` with labels and offsets and never the value. A release returns a record with a sha256 of the text, its length and the number of aliases, and no content, so the audit log is not a second copy of the data. The gate is as good as the detectors behind it: a value nothing ever found is not in the vault and is not found now. The measured size of that gap is below.

**The customer's own list.** A `LookupDetector` takes a list of values the customer already knows (client names, project code names) and finds them by exact match, case insensitive, on word boundaries. Values the vault learned while scrubbing go through the same lookup, so a name seen once is found again even where no pattern fits. It ranks below the rules and the models in the merge, so a validated rule still wins an overlap.

**The stream holds back its tail.** Text arriving in pieces cannot be cut anywhere: a name split across two pieces is two harmless halves to a detector, and the first half would already have gone out. The scrubber keeps the last 96 characters, moves the cut back to a whitespace boundary and in front of any identifier it would split, and keeps 64 characters of already sent text in view so a cue just before the cut ("my name is") still counts. The costs are latency (nothing in the last 96 characters is sent until more text or the end arrives), a re-run of the detectors over the buffer on every piece, and one hole that no tail length closes: a name that only an e-mail address later in the document gives away, because the name had already gone out.

**The way back streams too.** The reply from the outside model also arrives in pieces, and an alias can be cut in two (`[PERSON_3f` then `a9c1d2]`). `StreamRestorer` holds back only a trailing `[` that could still become an alias, which is at most 31 characters, restores everything before it, and at the end sends whatever it still holds as plain text. Restoring a half alias would leave it in the output, so the hold is the whole point. It also reports the aliases it saw that nobody issued, and the ones it was told to expect that never came back. The cost is a short delay on text that happens to end in a bracket; nothing else waits.

## What was measured

`veilbench boundary` on the 800 generated records (seed 7, 4,512 labelled spans), two detector configurations, from [`test-runs/boundary.json`](test-runs/boundary.json):

| | rules | rules + statistical model |
|---|---|---|
| text comes back exactly | 800 of 800 | 800 of 800 |
| records holding a secret, which stays a placeholder | 407 | 413 |
| a value the vault holds, added back to the clean text, refused | 794 of 794 | 800 of 800 |
| outputs the gate released | 797 | 744 |
| of those, still showing an identifier | 383 | 26 |
| outputs the gate refused | 3 | 56 |
| of those, showing nothing readable (false alarm) | 0 | 55 |
| one pass, records with an identifier readable | 386 | 27 |

The gate adds no recall of its own. With rules alone it released 383 texts that still showed an identifier because the rules never found it; with the model that falls to 26. What it adds is the fail closed behaviour and the vault lookup, which refuses a known value wherever it shows up. The 55 false alarms come from the model reading the words next to an alias as a name; a gate that cries wolf on 7 percent of outputs is the price of a model behind it.

Streaming, pieces of 1, 16, 128 and 1,024 characters against one pass:

| piece size | records that differ from one pass (rules) | identifier readable (rules, one pass 386) | p50 and p95 ms per piece (rules) | records that differ (model) | p50 and p95 ms per piece (model) |
|---|---|---|---|---|---|
| 1 | 158 | 459 | 0.13 and 0.28 | not run | not run |
| 16 | 156 | 457 | 0.15 and 0.34 | 93 | 11.4 and 15.5 |
| 128 | 141 | 446 | 0.25 and 0.49 | 75 | 11.9 and 17.6 |
| 1,024 | 80 | 388 | 0.30 and 0.74 | 65 | 12.2 and 17.3 |

The records differ for one reason: a stream can only look backwards. A single pass that sees a full name or an e-mail address late in a record finds the first name earlier in it and gives it the same alias. The stream has already sent that part, so with rules alone the name stays readable (457 records against 386 at 16 characters) or gets an alias of its own. With the statistical model the difference in readable records is 2 (29 against 27). A tail longer than 96 characters would move this limit, not remove it. Latency is per piece on one 16 core CPU, no GPU, and is the detector run over the held tail plus the new piece, so it grows with the model, not with the length of the stream.

## What the tests check

Rules, written as properties and run over seeded random documents with every identifier type, split at random sizes:

- The text comes back exactly when it held no secret, and with secrets it comes back with only those replaced.
- Any chunking gives the text a single pass gives, on documents where no later text decides what an earlier one means.
- A token longer than the tail, whose middle part matches no pattern until its last part arrives, is never cut open.
- A cue just before the cut still finds the name after it.
- Any chunking of the reply restores what one pass restores, an alias cut at every position still comes back, and the restorer never holds more than one alias length.
- The gate refuses a value the vault holds even where no detector would find it, and passes a text whose aliases a greedy detector reads as names.

[`scripts/mutation_check.py boundary`](../scripts/mutation_check.py) removes one guard at a time (the key in the alias, the variant number, the rule that a secret is not stored, the gate's vault lookup, the tail, the cut in front of an identifier, the word boundary, the sent context, and seven more, three of them on the way back) and requires a failing test for each. Its first run left one alive, the word boundary, because the long secret in the test was detected before it reached the cut; the test now uses one whose middle part matches nothing until its last part starts.

# Minors and payment data: measured run

Command: `veilbench minors --n 300 --seed 11 --as-of 2026-07-01`

Generated sample: 300 families, seed 11, reference date 2026-07-01: 1036 records (472 registration, 187 parent_email, 300 payment, 77 trainee). No real child and no real card is in it. 287 card numbers, 158 security codes, 915 records that carry a child or guardian identifier.

## What the detector found

| label | found | missed | false alarms |
|---|---|---|---|
| BANK_ACCOUNT | 42 | 0 | 0 |
| CARDHOLDER_NAME | 236 | 0 | 0 |
| CARD_CVV | 158 | 0 | 0 |
| CARD_EXPIRY | 287 | 0 | 0 |
| CARD_NUMBER | 287 | 0 | 0 |
| CHILD_AGE | 441 | 0 | 0 |
| CHILD_DOB | 413 | 0 | 0 |
| CHILD_NAME | 915 | 0 | 0 |
| GUARDIAN_EMAIL | 502 | 0 | 0 |
| GUARDIAN_NAME | 864 | 0 | 0 |
| GUARDIAN_PHONE | 576 | 0 | 0 |
| HOME_ADDRESS | 356 | 0 | 0 |
| IBAN | 42 | 0 | 0 |
| SCHOOL | 518 | 8 | 0 |
| SWIM_LEVEL | 780 | 0 | 0 |

Minors' records (true tier under 13 or 13 to 17): 671; flagged with the right tier 671, flagged as a minor's record 671.

Tier of the record, truth then detected: 13to17 -> 13to17: 264; adult -> adult: 57; none -> none: 64; under13 -> under13: 407; unknown -> unknown: 244.

Boundary children (ages 12, 13, 17, 18, and a birthday on the reference day or the day after): age_boundary right 198; age_boundary total 198; birthday_edge right 37; birthday_edge total 37.

Card numbers found by brand: amex 29 of 29, diners 25 of 25, discover 49 of 49, jcb 30 of 30, mastercard 37 of 37, unionpay 46 of 46, visa 71 of 71. Order numbers, tracking numbers and masked cards flagged as card, account or security code: 0.

## What can still be read after each way of handling

Counted on the output text against the ground truth. Totals: 287 card numbers, 158 security codes, 915 records with a child's name or birth date, 915 records with any minor identifier (name, birth date, school, swim level, guardian name, phone, e-mail or home address), 371 records with a payment value, 1036 outputs.

| way of handling | technique | card numbers readable | card shaped values in the output | security codes readable | records where a child's name or birth date is readable | records with any minor identifier readable | records with a payment value readable | outputs the gate refuses |
|---|---|---|---|---|---|---|---|---|
| raw, no handling | none | 287 | 287 | 158 | 915 | 915 | 371 | 999 |
| generic rules + existing technique | redact | 0 | 0 | 158 | 822 | 915 | 371 | 1028 |
| generic rules + existing technique | mask | 0 | 0 | 158 | 822 | 915 | 371 | 1028 |
| generic rules + existing technique | pseudonymize | 0 | 138 | 158 | 822 | 915 | 371 | 1002 |
| generic rules + existing technique | anonymize | 0 | 0 | 158 | 822 | 915 | 371 | 1028 |
| generic rules + existing technique | synthesize | 0 | 349 | 158 | 822 | 915 | 371 | 1000 |
| minors and payment profile | redact | 0 | 0 | 0 | 0 | 8 | 0 | 0 |
| minors and payment profile | mask | 0 | 0 | 0 | 0 | 8 | 0 | 0 |
| minors and payment profile | pseudonymize | 0 | 0 | 0 | 0 | 8 | 0 | 0 |
| minors and payment profile | anonymize | 0 | 0 | 0 | 0 | 8 | 0 | 0 |

What the profile still leaves readable, by label and technique (values, not records): redact: {'SCHOOL': 8}; mask: {'SCHOOL': 8}; pseudonymize: {'SCHOOL': 8}; anonymize: {'SCHOOL': 8}. The generator writes a school as an abbreviation (for example `Lahug ES`) in one e-mail template, and the rules read a school only when it ends in a word such as `Elementary School` or sits after a field name, so those values are missed and the gate cannot see what the detectors missed.

## The gate

On the profile's own outputs the gate refused 0 of 4144. Leaks planted into a redacted output:

| planted leak | planted | refused |
|---|---|---|
| card number | 287 | 287 |
| security code | 158 | 158 |
| child's name | 915 | 915 |
| date of birth | 413 | 413 |

"""Payment data rules: a card number is a Luhn valid run of 13 to 19 digits that starts like a real card brand.

Why both checks: a Luhn digit alone passes one random number in ten, and an order number or a tracking number is
often that long. A brand prefix on top of the check digit keeps those out. A number that fails either check is not
reported, so a mistyped card number is a known miss (see Limits in the README).

Also found here: the card security code (CVV, CVC, CID), the expiry date, an IBAN (mod 97) and a bank account number
that is introduced by a word such as "account number". The sources for what must happen to each are in
docs/minors-and-payments-sources.md.
"""
from __future__ import annotations

import re

from veilbench import ids
from veilbench.detect.rules import IBAN_RE
from veilbench.schema import Span

SOURCE = "minors"

# (brand, allowed lengths, prefix test on the digit string)
BRANDS: list[tuple[str, tuple[int, ...], "callable"]] = [
    ("visa", (13, 16, 19), lambda d: d[0] == "4"),
    ("mastercard", (16,), lambda d: 51 <= int(d[:2]) <= 55 or 2221 <= int(d[:4]) <= 2720),
    ("amex", (15,), lambda d: d[:2] in ("34", "37")),
    ("discover", (16, 17, 18, 19), lambda d: d[:4] == "6011" or 644 <= int(d[:3]) <= 649 or d[:2] == "65"),
    ("jcb", (16, 17, 18, 19), lambda d: 3528 <= int(d[:4]) <= 3589),
    ("diners", (14, 15, 16, 17, 18, 19), lambda d: 300 <= int(d[:3]) <= 305 or d[:2] in ("36", "38", "39")),
    ("unionpay", (16, 17, 18, 19), lambda d: d[:2] == "62"),
]

DIGIT_RUN_RE = re.compile(r"(?<![\w.])\d+(?:[ -]\d+)*(?![\w])")
CVV_RE = re.compile(r"(?i)\b(?:cvv2?|cvc2?|cid|cav2|csc|security code|card verification (?:code|value))\b[\"']?\s*(?:is|[:=])?\s*[\"']?(\d{3,4})(?!\d)")
EXPIRY_RE = re.compile(r"(?i)\b(?:exp(?:iry|iration)?(?: date)?|valid (?:thru|through|until)|expires)\b[\"']?\s*(?:is|on|[:=])?\s*[\"']?((?:0[1-9]|1[0-2])\s*/\s*(?:\d{2}|\d{4}))(?!\d)")
ACCOUNT_RE = re.compile(r"(?i)\b(?:bank )?(?:account|acct|a/c)\s*(?:number|no\.?|num|#)?\s*(?:is|[:=])?\s*(\d(?:[ -]?\d){7,16})(?!\d)")


def card_brand(number: str) -> str | None:
    """The brand when `number` is a plausible card number (13 to 19 digits, brand prefix, Luhn), else None."""
    d = ids.digits_only(number)
    if not 13 <= len(d) <= 19 or not ids.luhn_valid(d):
        return None
    for brand, lengths, prefix_ok in BRANDS:
        if len(d) in lengths and prefix_ok(d):
            return brand
    return None


def _overlaps(a: int, b: int, spans: list[Span]) -> bool:
    return any(a < s.end and s.start < b for s in spans)


def _card_spans(text: str) -> list[Span]:
    """Card numbers, also when the number sits next to other digit groups ("4111 1111 1111 1111 09/28")."""
    out: list[Span] = []
    for m in DIGIT_RUN_RE.finditer(text):
        groups = [(m.start() + g.start(), m.start() + g.end(), g.group(0)) for g in re.finditer(r"\d+", m.group(0))]
        if sum(len(g[2]) for g in groups) < 13:
            continue
        best = None
        for i in range(len(groups)):
            for j in range(len(groups), i, -1):
                window = groups[i:j]
                if not 13 <= sum(len(g[2]) for g in window) <= 19:
                    continue
                if card_brand("".join(g[2] for g in window)):
                    best = (window[0][0], window[-1][1])
                    break
            if best:
                break
        if best and not _overlaps(best[0], best[1], out):
            out.append(Span(best[0], best[1], "CARD_NUMBER", SOURCE))
    return out


def detect_payments(text: str) -> list[Span]:
    """Card numbers, security codes, expiry dates, IBANs and bank account numbers found in `text`."""
    out = _card_spans(text)

    def add(a: int, b: int, label: str) -> None:
        if b > a and not _overlaps(a, b, out):
            out.append(Span(a, b, label, SOURCE))

    for m in CVV_RE.finditer(text):
        add(m.start(1), m.end(1), "CARD_CVV")
    for m in EXPIRY_RE.finditer(text):
        add(m.start(1), m.end(1), "CARD_EXPIRY")
    for m in IBAN_RE.finditer(text):
        v = m.group(0)
        while v and not ids.iban_valid(v):
            v = v[:-1].rstrip()
            if len(v) < 15:
                v = ""
        if v:
            add(m.start(), m.start() + len(v), "IBAN")
    for m in ACCOUNT_RE.finditer(text):  # 8 to 17 digits after the introducing words; a card number found above wins an overlap
        add(m.start(1), m.end(1), "BANK_ACCOUNT")
    return sorted(out)

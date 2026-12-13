"""The minors and payment data profile: detect, apply the policy, and refuse an output that still shows something it must not.

    profile = MinorsPaymentsProfile(as_of=date(2026, 7, 1))
    result = profile.protect(text, "pseudonymize")      # raises GateViolation if a card number, a security code or a
    result.text, result.tier, result.spans              # minor's identifier is still readable in the output

The gate has two layers. Layer one knows what was found in the input and refuses an output that still contains any
of those values (a spelling with other separators too). Layer two runs the detectors again on the output and refuses
whatever they find: a card number, a security code, a bank account, a full date of birth, a child's name field.
A gate only knows what the detectors can find, so a value they missed in the input is invisible to it.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field

from veilbench.minors import policy as pol
from veilbench.minors.children import detect_children
from veilbench.minors.payments import detect_payments
from veilbench.schema import Span

DEMO_KEY = b"veilbench-minors-demo-key-0123456789"
DIGITISH = {"CARD_NUMBER", "BANK_ACCOUNT", "IBAN", "GUARDIAN_PHONE"}
NO_VERBATIM_CHECK = {"CARD_CVV", "CHILD_AGE"}  # three digits or two: found again by layer two through their field words, never by value


class GateViolation(Exception):
    """`findings` holds (label, start, end, how) and never the value itself. A start of -1 means the offset is of the input."""

    def __init__(self, findings: list[tuple[str, int, int, str]]) -> None:
        self.findings = findings
        super().__init__("; ".join(f"{label}@{a}-{b} ({how})" for label, a, b, how in findings[:8]))


@dataclass
class Result:
    text: str
    tier: str
    spans: list[Span]
    technique: str = ""
    actions: dict[str, int] = field(default_factory=dict)


class MinorsPaymentsProfile:
    def __init__(self, policy: pol.Policy | None = None, key: bytes = DEMO_KEY, as_of: dt.date | None = None) -> None:
        self.policy = policy or pol.Policy.load()
        self.key = key
        self.as_of = as_of or dt.date.today()

    def detect(self, text: str) -> tuple[list[Span], str]:
        payments = detect_payments(text)
        children, tier = detect_children(text, self.as_of, payments, self.policy.strict_under, self.policy.minor_under)
        return sorted(payments + children), tier

    def apply(self, text: str, spans: list[Span], tier: str, technique: str) -> tuple[str, dict[str, int]]:
        if technique not in pol.TECHNIQUES:
            raise ValueError(f"technique must be one of {list(pol.TECHNIQUES)}")
        out, pos, used = [], 0, {}
        for s in sorted(spans):
            if s.start < pos:
                continue
            action = self.policy.action(s.label, technique, tier)
            used[action] = used.get(action, 0) + 1
            out.append(text[pos:s.start])
            out.append(pol.replacement(text[s.start:s.end], s.label, action, key=self.key, bands=self.policy.bands, age=s.canon, strict_under=self.policy.strict_under))
            pos = s.end
        out.append(text[pos:])
        return "".join(out), used

    def gate(self, output: str, original: str | None = None, spans: list[Span] | None = None) -> list[tuple[str, int, int, str]]:
        found: list[tuple[str, int, int, str]] = []
        for s in spans or []:
            if s.label in NO_VERBATIM_CHECK or original is None:
                continue
            value = original[s.start:s.end]
            alnum = re.sub(r"[^0-9A-Za-z]", "", value)
            if len(alnum) < 5:
                continue
            if s.label in DIGITISH:
                rx = re.compile(r"(?<![0-9A-Za-z])" + r"[^0-9A-Za-z]{0,2}".join(re.escape(c) for c in alnum) + r"(?![0-9A-Za-z])", re.I)
            else:
                rx = re.compile(r"(?<![0-9a-z])" + re.escape(value.casefold()) + r"(?![0-9a-z])", re.I)
            for m in rx.finditer(output):
                found.append((s.label, m.start(), m.end(), "a value found in the input is still there"))
        again, _ = self.detect(output)
        for s in again:
            found.append((s.label, s.start, s.end, "found again in the output"))
        return found

    def protect(self, text: str, technique: str, enforce: bool = True) -> Result:
        spans, tier = self.detect(text)
        out, used = self.apply(text, spans, tier, technique)
        if enforce:
            violations = self.gate(out, text, spans)
            if violations:
                raise GateViolation(violations)
        return Result(out, tier, spans, technique, used)

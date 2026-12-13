"""The handling policy: what each finding becomes, per technique, per age tier.

The policy lives in `policy.json` next to this file. There is no action called "keep": every label of the minors and
payment profile has a real action for every technique, so nothing of these labels passes through unmodified. Loading
a policy refuses (ValueError) one that
  - leaves a label without an action for a technique,
  - names an action the label does not allow (a security code can only be dropped; a card number can only be dropped,
    shown as the last four or replaced by a token),
  - gives a child or a guardian under 13 a token or a year of birth, because both are a persistent identifier that
    can be used to recognise a child over time and across systems (one of the items in the FTC's list of personal
    information under COPPA).

Actions: drop `[LABEL]`; mask_all `****`; mask_last4 every character but the last four; token `[LABEL_1a2b3c4d]` (a keyed
hash, the same value gives the same token under one key); year_only (a date of birth becomes its year); age_band
(`under 13` or `13 to 17`); school_stage (`primary school`); level_band (`beginner`).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
from pathlib import Path

from veilbench.transform.ops import _parse_date

TIERS = ("under13", "13to17")
TECHNIQUES = ("redact", "mask", "pseudonymize", "anonymize")
DEFAULT_PATH = Path(__file__).with_name("policy.json")

_COMMON = {"drop", "mask_all", "token"}
ALLOWED: dict[str, set[str]] = {
    "CARD_NUMBER": {"drop", "mask_last4", "token"},
    "CARD_CVV": {"drop"},
    "CARD_EXPIRY": {"drop", "mask_all"},
    "CARDHOLDER_NAME": set(_COMMON),
    "IBAN": {"drop", "mask_last4", "token"},
    "BANK_ACCOUNT": {"drop", "mask_last4", "token"},
    "CHILD_NAME": set(_COMMON),
    "CHILD_DOB": {"drop", "mask_all", "year_only", "age_band"},
    "CHILD_AGE": {"drop", "mask_all", "age_band"},
    "GUARDIAN_NAME": set(_COMMON),
    "GUARDIAN_PHONE": _COMMON | {"mask_last4"},
    "GUARDIAN_EMAIL": set(_COMMON),
    "HOME_ADDRESS": set(_COMMON),
    "SCHOOL": _COMMON | {"school_stage"},
    "SWIM_LEVEL": _COMMON | {"level_band"},
}
PAYMENT_LABELS = {"CARD_NUMBER", "CARD_CVV", "CARD_EXPIRY", "CARDHOLDER_NAME", "IBAN", "BANK_ACCOUNT"}
# an under 13 record may not give these a persistent stand-in
UNDER13_NO_IDENTIFIER = {"CHILD_NAME", "CHILD_DOB", "GUARDIAN_NAME", "GUARDIAN_PHONE", "GUARDIAN_EMAIL", "HOME_ADDRESS", "SCHOOL"}
UNDER13_FORBIDDEN = {"token", "year_only"}


class Policy:
    def __init__(self, data: dict) -> None:
        self.data = data
        self.strict_under = int(data["age"]["strict_under"])
        self.minor_under = int(data["age"]["minor_under"])
        self.bands = data["bands"]
        self.labels: dict[str, dict] = data["labels"]
        self._validate()

    @classmethod
    def load(cls, path: str | Path | None = None) -> "Policy":
        return cls(json.loads(Path(path or DEFAULT_PATH).read_text(encoding="utf-8")))

    def _validate(self) -> None:
        if set(self.labels) != set(ALLOWED):
            raise ValueError(f"the policy must name exactly these labels: missing {sorted(set(ALLOWED) - set(self.labels))}, unknown {sorted(set(self.labels) - set(ALLOWED))}")
        if not 0 < self.strict_under < self.minor_under:
            raise ValueError("age limits must satisfy 0 < strict_under < minor_under")
        for label, entry in self.labels.items():
            for tier in ("default", *TIERS):
                rules = entry.get(tier, {})
                if tier == "default" and set(rules) != set(TECHNIQUES):
                    raise ValueError(f"{label}: the default must give an action for each of {list(TECHNIQUES)}")
                for technique, action in rules.items():
                    if technique not in TECHNIQUES:
                        raise ValueError(f"{label}: unknown technique {technique}")
                    if action not in ALLOWED[label]:
                        raise ValueError(f"{label}/{technique}/{tier}: action {action!r} is not allowed for this label (allowed: {sorted(ALLOWED[label])})")
            for technique in TECHNIQUES:
                if label in UNDER13_NO_IDENTIFIER and self.action(label, technique, "under13") in UNDER13_FORBIDDEN:
                    raise ValueError(f"{label}/{technique}: a child under 13 may not get a token or a year of birth")

    def action(self, label: str, technique: str, tier: str) -> str:
        entry = self.labels[label]
        tier = "under13" if tier in ("under13", "unknown") else tier
        return entry.get(tier, {}).get(technique) or entry["default"][technique]


def _canon(surface: str) -> str:
    return re.sub(r"[^0-9a-z]", "", surface.casefold())


def token(key: bytes, label: str, surface: str) -> str:
    return f"[{label}_{hmac.new(key, (label + chr(31) + _canon(surface)).encode(), hashlib.sha256).hexdigest()[:8]}]"


def _mask_last4(surface: str) -> str:
    idx = [i for i, ch in enumerate(surface) if ch.isalnum()]
    keep = set(idx[-4:])
    return "".join(ch if (not ch.isalnum() or i in keep) else "*" for i, ch in enumerate(surface))


def _school_stage(surface: str) -> str:
    low = surface.lower()
    m = re.search(r"\b(?:grade|gr\.?|year)\s*(\d{1,2})\b", low)
    if "elementary" in low or "primary" in low or (m and int(m.group(1)) <= 6):
        return "primary school"
    if "high" in low or "secondary" in low or (m and int(m.group(1)) >= 7):
        return "secondary school"
    return "school"


def _level_band(surface: str) -> str:
    m = re.search(r"\d", surface)
    if not m:
        return "swim level"
    n = int(m.group(0))
    return "beginner" if n <= 2 else "intermediate" if n <= 4 else "advanced"


def replacement(surface: str, label: str, action: str, *, key: bytes, bands: dict[str, str], age: str = "", strict_under: int = 13) -> str:
    if action == "drop":
        return f"[{label}]"
    if action == "mask_all":
        return "****"
    if action == "mask_last4":
        return _mask_last4(surface)
    if action == "token":
        return token(key, label, surface)
    if action == "year_only":
        try:
            parsed = _parse_date(surface)
        except ValueError:
            parsed = None
        return str(parsed[0].year) if parsed else f"[{label}]"
    if action == "age_band":
        return bands["13to17"] if age.isdigit() and int(age) >= strict_under else bands["under13"]
    if action == "school_stage":
        return _school_stage(surface)
    if action == "level_band":
        return _level_band(surface)
    raise ValueError(f"unknown action {action}")

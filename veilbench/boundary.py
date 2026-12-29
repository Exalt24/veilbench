"""The boundary: reversible aliases going out, a gate that refuses a leak, and a scrubber that works chunk by chunk.

A customer's text is scrubbed before it goes to an outside model and put back after. Three parts, one rule each.

scrub     every identifier becomes an alias like `[PERSON_3fa9c1d2]`. The alias is a keyed hash of the value, so the same
          value gets the same alias in every document and every run, and a different key gives different aliases. Another
          spelling of the same value (`Maria@x.com`, `maria@x.com`) keeps the alias and adds a variant number
          (`[EMAIL_9c01ab33.1]`) so the text comes back exactly as it was written. Inside one text, a first name or
          "Mrs Foster" takes the alias of the one full name it can stand for (`transform/convo.py`).
restore   an alias the vault issued goes back to the original. An alias nobody issued is reported and left alone. A
          secret (key, token, password, card) is never stored, so its placeholder stays a placeholder on the way back.
egress    a text may only leave if no value the vault holds and nothing the detectors can find is still readable in it.
          A violation raises and names the labels and offsets, never the value.

The stream scrubber does the same job on text that arrives in pieces: it holds back the tail until the next piece can no
longer change what is found there, so a name split across two pieces is still one name.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable

from veilbench.detect.base import merge_spans
from veilbench.detect.rules import NOT_NAMES, STOP_NAMES
from veilbench.schema import SECRET_TYPES, Span
from veilbench.transform import convo
from veilbench.transform.ops import canon_email
from veilbench.transform.xdoc import fold

_NEVER_A_NAME = frozenset(NOT_NAMES) | frozenset(STOP_NAMES)

Detect = Callable[[str], list[Span]]

ALIAS_RE = re.compile(r"\[([A-Za-z_]{3,16})_([0-9A-Fa-f]{8})(?:\.(\d{1,3}))?\]")
DIGIT_LABELS = {"PHONE", "CREDIT_CARD", "NATIONAL_ID", "IBAN"}
LITERAL = "ALIASLIKE"  # text that already looks like an alias: it is aliased too, so it can never be mistaken for one of ours
NAME_CAN_GROW = 32  # in a stream, a name that ends this close to the last character received may still be arriving


class BoundaryViolation(Exception):
    """Raised by the egress gate. `findings` holds (label, start, end, how) and never the value itself."""

    def __init__(self, findings: list[tuple[str, int, int, str]]) -> None:
        self.findings = findings
        super().__init__("; ".join(f"{label}@{a}-{b} ({how})" for label, a, b, how in findings[:8]))


def canonical(surface: str, label: str) -> str:
    """The form two spellings of one value share."""
    if label == "EMAIL":
        return canon_email(surface)
    if label in DIGIT_LABELS:
        return re.sub(r"[^0-9A-Za-z]", "", surface).upper()
    return fold(re.sub(r"\s+", " ", surface).strip())


@dataclass
class Entry:
    label: str
    canon: str
    forms: list[str] = field(default_factory=list)


class Vault:
    """Which alias stands for which value. It holds the originals, so it lives inside the customer's boundary."""

    def __init__(self, key: bytes) -> None:
        if len(key) < 16:
            raise ValueError("the vault key must be at least 16 bytes")
        self.key = key
        self.entries: dict[tuple[str, str], Entry] = {}      # (label, alias id) -> entry
        self._by_canon: dict[tuple[str, str], str] = {}      # (label, canon) -> alias id

    def _kept(self, label: str, canon: str) -> str:
        """What the vault writes down for a value. A secret is written down only as a keyed hash, so the dump holds no spelling of it, not even a case folded or digits only one."""
        if label in SECRET_TYPES:
            return "h:" + hmac.new(self.key, f"kept\x1f{label}\x1f{canon}".encode("utf-8"), hashlib.sha256).hexdigest()
        return canon

    def _alias_id(self, label: str, canon: str) -> str:
        salt = 0
        while True:
            digest = hmac.new(self.key, f"{label}\x1f{canon}\x1f{salt}".encode("utf-8"), hashlib.sha256).hexdigest()[:8]
            held = self.entries.get((label, digest))
            if held is None or held.canon == self._kept(label, canon):
                return digest
            salt += 1  # two values met on one id: the later one takes the next id, deterministically

    def alias_for(self, surface: str, label: str, same_as: str | None = None) -> str:
        """The alias for `surface`. `same_as` names the value it stands for, so a short form shares that value's alias."""
        canon = canonical(same_as or surface, label)
        kept = self._kept(label, canon)
        ident = self._by_canon.get((label, kept))
        if ident is None:
            ident = self._alias_id(label, canon)
            self._by_canon[(label, kept)] = ident
            self.entries[(label, ident)] = Entry(label, kept)
        if label in SECRET_TYPES:
            return f"[{label}_{ident}]"  # a secret is never kept: no form is stored, so there is nothing to restore
        forms = self.entries[(label, ident)].forms
        if surface not in forms:
            forms.append(surface)
        n = forms.index(surface)
        return f"[{label}_{ident}]" if n == 0 else f"[{label}_{ident}.{n}]"

    def original(self, label: str, ident: str, variant: int) -> str | None:
        e = self.entries.get((label, ident))
        if e is None or variant >= len(e.forms):
            return None
        return e.forms[variant]

    def known(self, label: str, ident: str) -> bool:
        return (label, ident) in self.entries

    def surfaces(self) -> list[tuple[str, str]]:
        """(label, original) for everything the vault can restore, longest first."""
        out = [(e.label, f) for e in self.entries.values() for f in e.forms]
        return sorted(out, key=lambda lf: -len(lf[1]))

    def dump(self) -> str:
        return json.dumps([{"label": e.label, "id": ident, "canon": e.canon, "forms": e.forms} for (_, ident), e in self.entries.items()])

    @classmethod
    def load(cls, key: bytes, data: str) -> "Vault":
        v = cls(key)
        for row in json.loads(data):
            v.entries[(row["label"], row["id"])] = Entry(row["label"], row["canon"], list(row["forms"]))
            v._by_canon[(row["label"], row["canon"])] = row["id"]
        return v


class LookupDetector:
    """Exact matches against a list of values the customer already knows (a client list, a project code name list)."""
    name = "lookup"

    def __init__(self, values: dict[str, Iterable[str]] | Iterable[tuple[str, str]]) -> None:
        pairs = [(lab, v) for lab, vs in values.items() for v in vs] if isinstance(values, dict) else list(values)
        pairs = sorted({(lab, v) for lab, v in pairs if v.strip()}, key=lambda lv: -len(lv[1]))
        self._label = {v.lower(): lab for lab, v in reversed(pairs)}
        self._rx = re.compile("(?<![\\w])(?:" + "|".join(re.escape(v) for _, v in pairs) + ")(?![\\w])", re.I) if pairs else None

    def detect(self, text: str) -> list[Span]:
        if self._rx is None:
            return []
        return [Span(m.start(), m.end(), self._label[m.group(0).lower()], "lookup") for m in self._rx.finditer(text)]


@dataclass
class Scrubbed:
    text: str
    issued: list[str]


@dataclass
class Restored:
    text: str
    unknown: list[str]        # alias-shaped, but this vault never issued it (a model made it up or changed it)
    dropped: list[str]        # issued for this text, absent from what came back
    unrestorable: list[str]   # a secret placeholder: it stays a placeholder


@dataclass
class Release:
    sha256: str
    chars: int
    aliases: int


class Boundary:
    def __init__(self, detect: Detect, vault: Vault, dictionary: dict[str, Iterable[str]] | None = None, link: bool = True) -> None:
        self.detect_base = detect
        self.vault = vault
        self.dictionary = {lab: list(vs) for lab, vs in (dictionary or {}).items()}
        self.link = link  # off gives each spelling of a name its own alias and looks for no bare first or family names

    # ------------------------------------------------------------------ detection
    def full_names(self, text: str, spans: list[Span], earlier: Iterable[str] = ()) -> list[str]:
        """The full names a short mention in this text may stand for: those found in it, those listed by the customer, `earlier` ones."""
        here = [text[s.start:s.end] for s in spans if s.label == "PERSON"]
        return [n for n in dict.fromkeys([*earlier, *self.dictionary.get("PERSON", []), *here]) if convo.is_full(n)]

    def spans(self, text: str, earlier: Iterable[str] = ()) -> list[Span]:
        """Detectors, the customer's own list and every value the vault already holds, merged by priority."""
        found = list(self.detect_base(text))
        known = [(lab, f) for lab, f in self.vault.surfaces() if lab not in SECRET_TYPES]
        pairs = [(lab, v) for lab, vs in self.dictionary.items() for v in vs] + known
        worded = {v for lab, v in pairs if lab == "PERSON" and fold(v) in convo.WORD_NAMES}  # "Will" must not catch "will"
        found += LookupDetector([(lab, v) for lab, v in pairs if v not in worded]).detect(text)
        found += [Span(a, b, "PERSON", "lookup") for a, b in convo.find_words(text, sorted(worded))]
        merged = merge_spans(found)
        if self.link:
            seen = [text[s.start:s.end] for s in merged if s.label == "PERSON"]
            words = convo.name_words([*self.full_names(text, merged, earlier), *seen], _NEVER_A_NAME)
            for a, b in convo.find_words(text, words):
                under = [s for s in merged if s.start < b and a < s.end]
                if any(s.label == "PERSON" and s.start <= a and b <= s.end for s in under):
                    continue  # one finding already covers the whole word
                # A rule or the caller's list keeps its place. A model's guess of another type inside a known name does not:
                # the statistical model reads some first names as a birth date.
                if any(s.label != "PERSON" and (s.source in ("rules", "lookup") or s.start < a or s.end > b) for s in under):
                    continue
                # a detector may have found half of it ("Ms. de" of "Ms. de Guzman"): the two become one finding
                start, end = min([a, *(s.start for s in under)]), max([b, *(s.end for s in under)])
                merged = [s for s in merged if s not in under] + [Span(start, end, "PERSON", "convo")]
        taken = [(s.start, s.end) for s in merged]
        for m in ALIAS_RE.finditer(text):
            if not any(a < m.end() and m.start() < b for a, b in taken):
                merged.append(Span(m.start(), m.end(), LITERAL, "literal"))
        return sorted(merged)

    # ------------------------------------------------------------------ out and back
    def _replace(self, text: str, spans: list[Span], issued: list[str], full: Iterable[str] = ()) -> str:
        out, pos = [], 0
        full = list(full)
        apart = convo.two_households([text[s.start:s.end] for s in spans if s.label == "PERSON"])
        for s in sorted(spans):
            if s.start < pos:
                continue
            out.append(text[pos:s.start])
            same_as = convo.owner(text[s.start:s.end], full, apart) if self.link and s.label == "PERSON" else None
            alias = self.vault.alias_for(text[s.start:s.end], s.label, same_as)
            issued.append(alias)
            out.append(alias)
            pos = s.end
        out.append(text[pos:])
        return "".join(out)

    def scrub(self, text: str) -> Scrubbed:
        issued: list[str] = []
        spans = self.spans(text)
        return Scrubbed(self._replace(text, spans, issued, self.full_names(text, spans)), issued)

    def restore(self, text: str, expect: Iterable[str] = ()) -> Restored:
        unknown, unrestorable = [], []

        def put_back(m: re.Match) -> str:
            label, ident, variant = m.group(1).upper(), m.group(2).lower(), int(m.group(3) or 0)
            if label in SECRET_TYPES and self.vault.known(label, ident):
                unrestorable.append(m.group(0))
                return m.group(0)
            original = self.vault.original(label, ident, variant)
            if original is None:
                unknown.append(m.group(0))
                return m.group(0)
            return original

        # one pass over the text: what was put back is never read again, so an original that looks like an alias stays text
        restored = ALIAS_RE.sub(put_back, text)
        have = {m.group(0).upper() for m in ALIAS_RE.finditer(text)}
        dropped = [a for a in dict.fromkeys(expect) if a.upper() not in have]
        return Restored(restored, unknown, dropped, unrestorable)

    # ------------------------------------------------------------------ the gate
    def findings(self, outbound: str) -> list[tuple[str, int, int, str]]:
        """What is still readable in `outbound`. A finding that is only an alias this vault issued (a detector that reads one as a phone number, or as the value after "password is") is not a leak."""
        issued = [(m.start(), m.end()) for m in ALIAS_RE.finditer(outbound) if self.vault.known(m.group(1).upper(), m.group(2).lower())]

        def only_alias(s: Span) -> bool:
            rest = "".join(outbound[i] for i in range(s.start, s.end) if not any(a <= i < b for a, b in issued))
            return any(a <= s.start and s.end <= b for a, b in issued) or (len(rest) < s.end - s.start and not re.search(r"\w", rest))

        return [(s.label, s.start, s.end, "detected") for s in self.spans(outbound) if s.label != LITERAL and not only_alias(s)]

    def egress(self, outbound: str) -> Release:
        """Return an audit record when `outbound` is clean, raise BoundaryViolation when it is not. The record holds a hash and counts, never content."""
        found = self.findings(outbound)
        if found:
            raise BoundaryViolation(found)
        return Release(hashlib.sha256(outbound.encode("utf-8")).hexdigest(), len(outbound), len(ALIAS_RE.findall(outbound)))


class StreamScrubber:
    """Scrub text that arrives in pieces. `feed` returns what is safe to send now, `flush` the rest at the end.

    The last `holdback` characters stay in the buffer: any identifier that starts earlier and ends there is already
    whole, and anything nearer the end can still grow with the next piece. The cut is moved back to a whitespace
    boundary and in front of any identifier it would split. `context` characters of already sent text stay in view so a
    cue just before the cut ("my name is") still counts. A stream can only look backwards: a short name takes a full
    name's alias once the full name has gone by.
    """

    def __init__(self, boundary: Boundary, holdback: int = 96, context: int = 64) -> None:
        self.b = boundary
        self.holdback = holdback
        self.context = context
        self._ctx = ""
        self._buf = ""
        self.issued: list[str] = []
        self.full: list[str] = []
        self.latencies_ms: list[float] = []

    def feed(self, chunk: str) -> str:
        t0 = time.perf_counter()
        self._buf += chunk
        out = self._emit(final=False)
        self.latencies_ms.append((time.perf_counter() - t0) * 1000)
        return out

    def flush(self) -> str:
        t0 = time.perf_counter()
        out = self._emit(final=True)
        self.latencies_ms.append((time.perf_counter() - t0) * 1000)
        return out

    def _emit(self, final: bool) -> str:
        base = len(self._ctx)
        text = self._ctx + self._buf
        if not text[base:]:
            return ""
        spans = self.b.spans(text, self.full)
        if final:
            cut = len(text)
        else:
            cut = self._safe_cut(text, spans, base)
            if cut <= base:
                return ""
        inside = [s for s in spans if s.start >= base and s.end <= cut]
        # A name with text after it can no longer grow. One at the very end may still be arriving ("Carlos Dol"), and
        # remembering that half would make it a second person with the same first name.
        whole = [s for s in spans if final or s.end <= max(cut, len(text) - NAME_CAN_GROW)]
        self.full = self.b.full_names(text, whole, self.full)
        shifted = [Span(s.start - base, s.end - base, s.label, s.source) for s in inside]
        piece = self._replace(text[base:cut], shifted)
        self._ctx = text[max(0, cut - self.context):cut]
        self._buf = text[cut:]
        return piece

    def _replace(self, raw: str, spans: list[Span]) -> str:
        return self.b._replace(raw, spans, self.issued, self.full)

    def _safe_cut(self, text: str, spans: list[Span], base: int) -> int:
        cut = len(text) - self.holdback
        while cut > base:
            while cut > base and not text[cut - 1].isspace():
                cut -= 1
            hit = next((s for s in spans if s.start < cut < s.end), None)
            if hit is None:
                return cut
            cut = hit.start
        return base


# an alias is at most `[` + 16 label characters + `_` + 8 hex digits + `.` + 3 digits + `]`: a tail that starts with `[` and is still shorter than that may be half of one
_PENDING_ALIAS = re.compile(r"\[[A-Za-z0-9_.]{0,30}\Z")


class StreamRestorer:
    """Put the originals back into text that arrives in pieces, such as a model's reply streamed to the customer.

    An alias can be cut in two by a piece boundary (`[PERSON_3fa` then `9c1d2]`). `feed` sends on everything before a
    trailing `[` that could still become an alias and keeps that tail until the next piece shows whether it closes, so
    the longest it ever holds back is one alias length. Whatever is held at the end is sent by `flush` as plain text.
    """

    def __init__(self, boundary: Boundary, expect: Iterable[str] = ()) -> None:
        self.b = boundary
        self.expect = list(dict.fromkeys(expect))
        self._buf = ""
        self._seen: set[str] = set()
        self.unknown: list[str] = []
        self.unrestorable: list[str] = []

    def _put_back(self, text: str) -> str:
        self._seen.update(m.group(0).upper() for m in ALIAS_RE.finditer(text))
        r = self.b.restore(text)
        self.unknown += r.unknown
        self.unrestorable += r.unrestorable
        return r.text

    def feed(self, chunk: str) -> str:
        self._buf += chunk
        m = _PENDING_ALIAS.search(self._buf)
        cut = m.start() if m else len(self._buf)
        ready, self._buf = self._buf[:cut], self._buf[cut:]
        return self._put_back(ready) if ready else ""

    def flush(self) -> str:
        ready, self._buf = self._buf, ""
        return self._put_back(ready) if ready else ""

    @property
    def dropped(self) -> list[str]:
        """Aliases issued for the text that never came back in the stream."""
        return [a for a in self.expect if a.upper() not in self._seen]

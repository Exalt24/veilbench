"""One conversation, one alias per person.

A support chat names a customer in full once, then writes "Megan" or "Mrs Foster". Aliased on their own, those become
three people, which is wrong for training data: the model sees three customers where there was one. Two things happen here,
both inside one text.

link   a short mention takes the full name it stands for, when exactly one full name in the text could own it. Two people
       called Megan stay apart, because a wrong link joins two people's records and a missed one does not. A text with both
       a "Mr Foster" and a "Mrs Foster" holds two people, so neither titled mention is linked there.
find   the first and family name of a full name are searched for on their own, capitalised as written, since a bare first
       name often has no cue the detectors can see.

Limits. A relative with the same family name ("Mr Foster" for Megan Foster's partner) is linked wrongly when the partner is
never named in full and no other title in the text shows there are two. A name that is also a word ("Will", "May") is replaced wherever it stands capitalised: this leans to
removing too much over leaking. A person never named in full is only found by the detectors' cues or the caller's own list.
"""
from __future__ import annotations

import re

from veilbench.transform.xdoc import PARTICLES, TITLES, Mention, fold, parse_mention


def _full(m: Mention) -> bool:
    if not (m.given and m.family and len(m.given[0]) > 1 and len(m.family[-1]) > 1):
        return False
    if m.given[0] in PARTICLES:  # "del Rosario" is a family name alone
        return False
    # "hurry. Mrs" is not a name. A single letter stays: the "G." of "Albert G. Baker" is an initial, not the title.
    return not any(t in TITLES and len(t) > 1 for t in m.given + m.family)


def is_full(surface: str) -> bool:
    """A mention with a given name and a family name, neither one an initial."""
    return _full(parse_mention(surface))


def _key(m: Mention) -> str:
    return " ".join([m.given[0], *m.family])


def _fits(short: Mention, person: Mention) -> bool:
    family = {" ".join(person.family), person.family[-1]}
    if short.only:
        return short.only in family or (short.form != "title_last" and short.only == person.given[0])
    if not (short.given and short.family):
        return False
    given, last = short.given[0], " ".join(short.family)
    if len(given) == 1:  # "M. Foster"
        return person.given[0].startswith(given) and last in family
    if len(last) == 1:  # "Megan F."
        return given == person.given[0] and person.family[-1].startswith(last)
    return False


def _untitled(surface: str) -> tuple[str, str]:
    """(title, the rest), both folded. The title is empty when there is none."""
    words = fold(surface).split()
    first = words[0].strip(".") if words else ""
    if first in TITLES and len(words) > 1:
        return first, " ".join(words[1:])
    return "", " ".join(words)


def two_households(mentions: list[str]) -> set[str]:
    """Family names that appear both with "Mr" and with "Mrs", "Ms" or "Miss": two different people in one text."""
    his, hers = set(), set()
    for text in mentions:
        title, rest = _untitled(text)
        if title in {"mr", "sr"}:
            his.add(rest)
        elif title in {"mrs", "ms", "miss", "sra"}:
            hers.add(rest)
    return his & hers


def owner(surface: str, full_names: list[str], apart: set[str] = frozenset()) -> str | None:
    """The one person in `full_names` that `surface` stands for, written "given family" in folded form, or None."""
    people = {_key(m): m for m in (parse_mention(n) for n in full_names) if _full(m)}
    title, rest = _untitled(surface)
    if title and rest in apart:
        return None
    by_family = [key for key, person in people.items() if rest == " ".join(person.family)]
    if by_family:  # "dela Cruz" on its own reads like a given and a family name, but it is a whole family name
        return by_family[0] if len(by_family) == 1 else None
    mention = parse_mention(surface)
    if _full(mention):
        return _key(mention)  # "Foster, Megan", "Mrs. Megan Foster" and "MEGAN FOSTER" are one spelling of one person
    hits = [key for key, person in people.items() if _fits(mention, person)]
    return hits[0] if len(hits) == 1 else None


def name_words(mentions: list[str], skip: frozenset[str] = frozenset()) -> list[str]:
    """What to search the rest of the text for, spelled as written: the first and the family name of each full name, and
    any other recognised name without its title ("Jose" seen after "Thanks" is also the "Jose" who "will call")."""
    words: dict[str, None] = {}
    for name in mentions:
        m = parse_mention(name)
        written = [w for w in re.split(r"[\s,]+", name) if w and fold(w).strip(".") not in TITLES]
        if not _full(m):
            alone = " ".join(written).strip(".")
            single = len(written) == 1 or (len(written) > 1 and fold(written[0]) in PARTICLES)
            if single and len(alone) >= 3 and fold(alone) not in skip and written[-1][:1].isupper():
                words[alone] = None
            continue
        wanted = {m.given[0], m.family[-1]}
        for word in written:
            key = fold(word).strip(".")
            short_form = word.endswith(".") and len(key) >= 2  # "Ma." for Maria is written with its full stop
            if key in wanted and (len(key) >= 3 or short_form) and key not in skip and word[:1].isupper():
                words[word.strip(".")] = None
        if len(m.family) > 1:  # "dela Cruz" is said as one name
            family = [w for w in written if fold(w).strip(".") in m.family]
            words[" ".join(family)] = None
    return list(words)


# First names that are also ordinary words. They are matched only with their capitals, so "I will call" is left alone.
WORD_NAMES = frozenset({"will", "may", "mark", "grace", "hope", "bill", "frank", "art", "chase", "rose", "joy", "faith", "summer", "angel", "june", "april"})


def find_words(text: str, words: list[str]) -> list[tuple[int, int]]:
    """Where each word stands on its own in the text. A name is found however it is typed ("thanks megan"), except one that
    is also an ordinary word, which is only found written as the name was."""
    found: list[tuple[int, int]] = []
    plain = [w for w in words if fold(w) not in WORD_NAMES]
    for group, flags in ((plain, re.IGNORECASE), ([w for w in words if w not in plain], 0)):
        if group:
            rx = re.compile(r"(?<![\w@.])(?:" + "|".join(re.escape(w) for w in sorted(group, key=len, reverse=True)) + r")(?![\w@])", flags)
            found += [(m.start(), m.end()) for m in rx.finditer(text)]
    return sorted(found)

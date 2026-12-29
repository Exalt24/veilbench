"""Does a scrubbed support chat still show a person, and is each person still one person?

The chats are written by seeded code from one template with a few wordings per turn: a customer gives their full name once
and is later called by first name and by title and family name; a member of staff is only ever called by first name. In one
chat in five a second customer household member with the same family name is mentioned as "Mr <family>", which linking by
name gets wrong, so the cost is counted. These are made-up chats from one template, not real conversations.
"""
from __future__ import annotations

import random

from veilbench.boundary import ALIAS_RE, Boundary, Vault
from veilbench.corpus.people import make_person

OPEN = ["Hi, this is {full}, my invoice is wrong.", "Hello, my name is {full} and I was charged twice.", "Good day, I am {full}. My booking did not go through."]
ASK = ["Sorry about that {first}. What email is on the account?", "No worries {first}, which email did you use?", "I can help with that, {first}. Can I get your email?"]
GIVE = ["{email}, and my mobile is {phone}.", "It is {email}. Call me on {phone}."]
HAND = ["Thanks. I'll check it with {staff} in accounts.", "Got it. {staff} handles refunds, I'll pass it on.", "Thank you. I have sent this to {staff} to look at."]
UPSET = ["Please hurry. {title} {last} is not happy.", "This is the second time {title} {last} has had to write.", "Note on the file that {title} {last} wants a call."]
CLOSE = ["I'll call {first} back today.", "{first} will hear from us by five.", "Done. I have asked {staff} to ring {first}."]
PARTNER = ["My partner paid it, so the receipt may say Mr. {last}."]
TITLES = ["Mrs.", "Ms.", "Dr."]


def make_chat(rng: random.Random, partner: bool) -> tuple[str, list[tuple[str, int, int]], str]:
    """(text, [(who, start, end)] for every name in it, the staff member's full name). `who` is customer, staff or partner."""
    customer = make_person(rng, ["en", "ph"], uid=1)
    staff = make_person(rng, ["en", "ph"], uid=2)
    while staff.first == customer.first:
        staff = make_person(rng, ["en", "ph"], uid=2)
    values = {"full": customer.full, "first": customer.first, "last": customer.last, "email": customer.email,
              "phone": f"0{rng.randint(400, 499)} {rng.randint(100, 999)} {rng.randint(100, 999)}", "staff": staff.first, "title": rng.choice(TITLES)}
    who = {"full": "customer", "first": "customer", "last": "customer", "staff": "staff"}
    turns = [("Customer", rng.choice(OPEN)), ("Agent", rng.choice(ASK)), ("Customer", rng.choice(GIVE)), ("Agent", rng.choice(HAND)),
             ("Customer", rng.choice(UPSET)), ("Agent", rng.choice(CLOSE))]
    if partner:
        turns.insert(4, ("Customer", PARTNER[0]))
    text, mentions = "", []
    for speaker, template in turns:
        text += f"{speaker}: "
        rest = template
        while "{" in rest:
            head, _, tail = rest.partition("{")
            slot, _, rest = tail.partition("}")
            text += head
            if slot in who:
                owner = "partner" if partner and template == PARTNER[0] else who[slot]
                mentions.append((owner, len(text), len(text) + len(values[slot])))
            text += values[slot]
        text += rest + "\n"
    return text, mentions, staff.full


def _aliases(boundary: Boundary, text: str) -> list[tuple[int, int, str | None]]:
    """(start, end, alias id) for every part of the text the scrubber would replace."""
    spans = boundary.spans(text)
    full = boundary.full_names(text, spans)
    issued: list[str] = []
    boundary._replace(text, spans, issued, full)  # noqa: SLF001 - the same pass scrub makes, keeping the positions
    ordered, pos = [], 0
    for span in sorted(spans):
        if span.start >= pos:
            ordered.append(span)
            pos = span.end
    return [(s.start, s.end, ALIAS_RE.match(a).group(2)) for s, a in zip(ordered, issued, strict=True)]


def score(chats, detect, link: bool, staff_list: bool) -> dict:
    mentions = {"customer": 0, "staff": 0, "partner": 0}
    readable = dict(mentions)
    one_alias = partner_merged = exact = staff_merged = 0
    partner_chats = 0
    for i, (text, names, staff_full) in enumerate(chats):
        dictionary = {"PERSON": [staff_full]} if staff_list else None
        boundary = Boundary(detect, Vault(f"chat-run-key-{i:08d}".encode()), dictionary, link=link)
        replaced = _aliases(boundary, text)
        ids: dict[str, set] = {"customer": set(), "staff": set(), "partner": set()}
        for who, a, b in names:
            mentions[who] += 1
            covering = [alias for start, end, alias in replaced if start <= a and b <= end]
            inside = [alias for start, end, alias in replaced if start < b and a < end]
            if not covering and not (inside and _covered(a, b, replaced, text)):
                readable[who] += 1
            ids[who].update(inside)
        one_alias += len(ids["customer"]) == 1
        staff_merged += bool(ids["customer"] & ids["staff"])
        if ids["partner"]:
            partner_chats += 1
            partner_merged += bool(ids["partner"] & ids["customer"])
        fresh = Boundary(detect, Vault(f"chat-run-key-{i:08d}".encode()), dictionary, link=link)
        exact += fresh.restore(fresh.scrub(text).text).text == text
    return {
        "customer_mentions": mentions["customer"],
        "customer_mentions_readable": readable["customer"],
        "staff_mentions": mentions["staff"],
        "staff_mentions_readable": readable["staff"],
        "chats_where_the_customer_has_one_alias": one_alias,
        "chats_where_customer_and_staff_share_an_alias": staff_merged,
        "partner_chats_with_a_replaced_partner": partner_chats,
        "partner_wrongly_given_the_customer_alias": partner_merged,
        "chats_restored_exactly": exact,
    }


def _covered(a: int, b: int, replaced: list[tuple[int, int, str | None]], text: str) -> bool:
    """Every letter of text[a:b] is inside some replaced part (a title can sit outside the part that holds the name)."""
    return all(not text[i].isalnum() or any(s <= i < e for s, e, _ in replaced) for i in range(a, b))


def run(n: int, seed: int, detect) -> dict:
    rng = random.Random(seed)
    chats = [make_chat(rng, partner=i % 5 == 0) for i in range(n)]
    return {
        "chats": n,
        "seed": seed,
        "what": "generated support chats from one template, rules and the statistical detector",
        "rows": {
            "each spelling on its own": score(chats, detect, link=False, staff_list=False),
            "linked in the conversation": score(chats, detect, link=True, staff_list=False),
            "linked, with the staff list": score(chats, detect, link=True, staff_list=True),
        },
    }

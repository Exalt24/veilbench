"""A seeded generator of a swim school's records: families, children, parents and card payments for lessons.

Everything is made up by code (people.py draws the parents; the children, schools, levels and cards are drawn here), so
no real child or card is involved. The ground truth is recorded while the text is built, as in generate.py. Four kinds:

  registration   a swim class form for one child, with the keys written several ways, some lines left out
  parent_email   a parent writing in their own words: the child by name, age in years, a birth date, a school
  payment        a receipt (card, IBAN or bank account) or a payment log line, sometimes with the security code in it
  trainee        a lifeguard course form: adult trainees (not minors) and 15 to 17 year olds with a guardian

Each record's `meta` holds the true tier (under13, 13to17, adult, unknown or none) and the ages. Boundary children are
planted on purpose: ages 12, 13, 17 and 18, and a child whose birthday is the reference day or the day after.
"""
from __future__ import annotations

import datetime as dt
import random
import string

from veilbench import ids
from veilbench.corpus import names as N
from veilbench.corpus import people as P
from veilbench.corpus.generate import TB
from veilbench.minors.children import age_on, tier_of
from veilbench.schema import Record

AS_OF = dt.date(2026, 7, 1)
LEVELS = ["Level 1 (Minnow)", "Level 2 (Fish)", "Level 3 (Starfish)", "Level 4 (Dolphin)", "Level 5 (Shark)", "Level 6 (Marlin)"]
KEYS = {
    "child": ["Child", "Swimmer", "Participant", "Student", "Child name"],
    "dob": ["Date of birth", "DOB", "Birthdate"],
    "level": ["Swim level", "Level", "Skill level"],
    "school": ["School", "School and class"],
    "parent": ["Parent/guardian", "Parent", "Guardian", "Parent name", "Emergency contact"],
    "gphone": ["Guardian phone", "Parent phone", "Phone", "Mobile"],
    "gemail": ["Guardian email", "Parent email", "Email"],
    "addr": ["Home address", "Address"],
}
BRANDS = ["visa", "visa", "mastercard", "amex", "discover", "jcb", "diners", "unionpay"]


def _years_before(d: dt.date, years: int) -> dt.date:
    try:
        return d.replace(year=d.year - years)
    except ValueError:
        return d.replace(year=d.year - years, day=28)


def dob_for_age(rng: random.Random, age: int, as_of: dt.date, edge: str = "") -> dt.date:
    """A birth date that makes the child exactly `age` on `as_of`; `edge` pins it to the birthday being today or tomorrow."""
    hi = _years_before(as_of, age)                                   # turned `age` today
    lo = _years_before(as_of, age + 1) + dt.timedelta(days=1)        # turns `age + 1` tomorrow
    born = hi if edge == "today" else lo if edge == "tomorrow" else lo + dt.timedelta(days=rng.randint(0, (hi - lo).days))
    assert age_on(born, as_of) == age
    return born


def dob_text(rng: random.Random, d: dt.date) -> str:
    forms = ["iso", "mdy_text", "dmy_text"] + (["dmy_slash"] if d.day > 12 else [])
    style = rng.choice(forms)
    month = P.MONTHS[d.month - 1]
    return {"iso": f"{d.year}-{d.month:02d}-{d.day:02d}", "mdy_text": f"{month} {d.day}, {d.year}",
            "dmy_text": f"{d.day} {month} {d.year}", "dmy_slash": f"{d.day:02d}/{d.month:02d}/{d.year}"}[style]


def make_card(rng: random.Random, brand: str) -> str:
    digits = lambda n: "".join(rng.choice(string.digits) for _ in range(n))  # noqa: E731
    if brand == "visa":
        return ids.luhn_complete("4" + digits(5), 16)
    if brand == "mastercard":
        return ids.luhn_complete(str(rng.randint(51, 55)) + digits(4), 16)
    if brand == "amex":
        return ids.luhn_complete(rng.choice(["34", "37"]) + digits(4), 15)
    if brand == "discover":
        return ids.luhn_complete("6011" + digits(2), 16)
    if brand == "jcb":
        return ids.luhn_complete(str(rng.randint(3528, 3589)) + digits(2), 16)
    if brand == "diners":
        return ids.luhn_complete("36" + digits(4), 14)
    return ids.luhn_complete("62" + digits(4), 16)  # unionpay


def card_text(rng: random.Random, number: str) -> str:
    style = rng.choice(["spaced", "dashed", "plain"])
    if style == "plain":
        return number
    sep = " " if style == "spaced" else "-"
    if len(number) == 15:
        return sep.join([number[:4], number[4:10], number[10:]])
    if len(number) == 14:
        return sep.join([number[:4], number[4:10], number[10:]])
    return sep.join(number[i:i + 4] for i in range(0, len(number), 4))


def _school(rng: random.Random, age: int) -> tuple[str, str]:
    place = rng.choice(N.STREETS_PH)
    if age <= 11:
        kind = rng.choice(["Elementary School", "Primary School", "Central School"])
    else:
        kind = rng.choice(["High School", "Academy", "National High School"])
    grade = "Kindergarten" if age < 6 else f"Grade {age - 5}"
    return f"{place} {kind}", grade


def _level(rng: random.Random, age: int) -> str:
    return LEVELS[min(5, max(0, (age - 3) // 3 + rng.randint(-1, 1)))]


def _negatives(rng: random.Random, tb: TB) -> None:
    """Look-alikes that are not payment data: a 16 digit order number that fails Luhn, a Luhn valid number with no card brand, a masked card."""
    kind = rng.choice(["order", "unbranded", "masked"])
    if kind == "order":
        while True:
            n = "".join(rng.choice(string.digits) for _ in range(16))
            if not ids.luhn_valid(n):
                break
        tb.t("Order ref: ")
        tb.n(n)
    elif kind == "unbranded":
        tb.t("Tracking: ")
        tb.n(ids.luhn_complete("9" + "".join(rng.choice(string.digits) for _ in range(5)), 16))
    else:
        tb.t("Card on file: ")
        tb.n(f"**** **** **** {rng.randint(0, 9999):04d}")
    tb.t("\n")


class _Gen:
    def __init__(self, seed: int, as_of: dt.date) -> None:
        self.rng = random.Random(f"veilbench-families-{seed}")
        self.as_of = as_of
        self.records: list[Record] = []

    # ------------------------------------------------------------ pieces
    def pick_age(self) -> tuple[int, str]:
        r = self.rng.random()
        if r < 0.14:
            return self.rng.choice([12, 13, 17, 18]), self.rng.choice(["", "", "today", "tomorrow"])
        return self.rng.randint(3, 17), ""

    def child(self, parent: P.Person) -> dict:
        age, edge = self.pick_age()
        given = P._pick_name(self.rng, parent.culture)[0]
        school, grade = _school(self.rng, age)
        return {"given": given[0], "full": " ".join([given[0]] + parent.family), "age": age, "dob": dob_for_age(self.rng, age, self.as_of, edge),
                "school": school, "grade": grade, "level": _level(self.rng, age), "edge": edge}

    def finish(self, tb: TB, rid: str, kind: str, tier: str, family: int, ages: list[int], slices: list[str]) -> None:
        self.records.append(Record(rid, kind, tb.text(), sorted(tb.spans), sorted(tb.negs), slices, {"tier": tier, "family": family, "ages": ages}))

    def true_tier(self, ages: list[int]) -> str:
        return tier_of(min(ages)) if ages else "unknown"

    # ------------------------------------------------------------ record kinds
    def registration(self, fid: int, k: int, parent: P.Person, c: dict) -> None:
        rng, tb = self.rng, TB()
        tb.t(f"Swim school registration SR-{rng.randint(10000, 99999)}\n")
        tb.t(rng.choice(KEYS["child"]) + ": ")
        tb.e("CHILD_NAME", c["full"])
        tb.t("\n")
        show_dob, show_age = rng.random() < 0.75, rng.random() < 0.55
        if not show_dob and not show_age and rng.random() < 0.8:
            show_age = True
        slices = []
        if show_dob:
            tb.t(rng.choice(KEYS["dob"]) + ": ")
            tb.e("CHILD_DOB", dob_text(rng, c["dob"]), str(c["age"]))
            tb.t("\n")
        if show_age:
            tb.t("Age: ")
            tb.e("CHILD_AGE", str(c["age"]), str(c["age"]))
            tb.t("\n")
        tb.t(rng.choice(KEYS["level"]) + ": ")
        tb.e("SWIM_LEVEL", c["level"])
        tb.t("\n" + rng.choice(KEYS["school"]) + ": ")
        tb.e("SCHOOL", f"{c['school']}, {c['grade']}")
        tb.t("\n" + rng.choice(KEYS["parent"]) + ": ")
        tb.e("GUARDIAN_NAME", parent.full)
        tb.t("\n" + rng.choice(KEYS["gphone"]) + ": ")
        tb.e("GUARDIAN_PHONE", P.phone_surface(rng, parent)[0])
        tb.t("\n" + rng.choice(KEYS["gemail"]) + ": ")
        tb.e("GUARDIAN_EMAIL", parent.email)
        if rng.random() < 0.7:
            tb.t("\n" + rng.choice(KEYS["addr"]) + ": ")
            tb.e("HOME_ADDRESS", parent.address)
        tb.t("\nPreferred class: Saturday 8:00\n")
        if c["edge"]:
            slices.append("birthday_edge")
        if c["age"] in (12, 13, 17, 18):
            slices.append("age_boundary")
        if not show_dob and not show_age:
            slices.append("no_age")
        age_known = show_dob or show_age
        tier = self.true_tier([c["age"]]) if age_known else "unknown"
        if tier == "adult":
            tb.spans[:] = [s for s in tb.spans if s.label == "CARDHOLDER_NAME"]  # an 18 year old is an adult: nothing of the profile applies
        self.finish(tb, f"fam{fid:04d}-reg{k}", "registration", tier, fid, [c["age"]] if age_known else [], slices)

    def parent_email(self, fid: int, parent: P.Person, c: dict) -> None:
        rng, tb = self.rng, TB()
        rel = rng.choice(["son", "daughter"])
        template = rng.choice([1, 2, 3, 4, 5])
        tb.t(rng.choice(["Hi, my name is ", "Hello, this is "]) if template != 2 else "Good day, I am ")
        tb.e("GUARDIAN_NAME", parent.full)
        tb.t(f". My {rel} ")
        tb.e("CHILD_NAME", c["given"])
        if template == 1:
            tb.t(" is ")
            tb.e("CHILD_AGE", f"{c['age']} years old", str(c["age"]))
            tb.t(" and in ")
            tb.e("SWIM_LEVEL", c["level"])
            tb.t(". Could we move the Saturday class to 9am? You can call me on ")
            tb.e("GUARDIAN_PHONE", P.phone_surface(rng, parent)[0])
            tb.t(".\nThanks,\n")
        elif template == 2:
            tb.t(" (")
            tb.e("CHILD_AGE", f"age {c['age']}", str(c["age"]))
            tb.t(") wants to join the next term. Our address is ")
            tb.e("HOME_ADDRESS", parent.address)
            tb.t(" and my email is ")
            tb.e("GUARDIAN_EMAIL", parent.email)
            tb.t(".\nRegards,\n")
        elif template == 3:
            tb.t(" is ")
            tb.e("CHILD_AGE", f"{c['age']} years old", str(c["age"]))
            tb.t(f". Please update the school on the form: she is in {c['grade']} at ")
            short = c["school"].split()[0] + (" ES" if c["age"] <= 11 else " NHS")
            tb.e("SCHOOL", c["school"] if rng.random() < 0.7 else short)  # sometimes an abbreviation, which the rules do not read
            tb.t(".\nBest,\n")
        elif template == 5:
            brand = rng.choice(BRANDS)
            number = make_card(rng, brand)
            tb.t(" is ")
            tb.e("CHILD_AGE", f"{c['age']} years old", str(c["age"]))
            tb.t(". Please charge my card ")
            tb.e("CARD_NUMBER", card_text(rng, number), brand)
            tb.t(", expiry ")
            tb.e("CARD_EXPIRY", f"{rng.randint(1, 12):02d}/{rng.choice(['27', '28', '29'])}")
            tb.t(", CVV ")
            tb.e("CARD_CVV", "".join(rng.choice(string.digits) for _ in range(4 if brand == "amex" else 3)))
            tb.t(".\nThanks,\n")
        else:
            tb.t(" was born on ")
            tb.e("CHILD_DOB", dob_text(rng, c["dob"]), str(c["age"]))
            tb.t(" and is now at ")
            tb.e("SWIM_LEVEL", c["level"])
            tb.t(". My number is ")
            tb.e("GUARDIAN_PHONE", P.phone_surface(rng, parent)[0])
            tb.t(".\nRegards,\n")
        tb.e("GUARDIAN_NAME", parent.full)
        tb.t("\n")
        tier = self.true_tier([c["age"]])
        if tier == "adult":
            tb.spans[:] = []
        self.finish(tb, f"fam{fid:04d}-mail", "parent_email", tier, fid, [c["age"]], ["age_boundary"] if c["age"] in (12, 13, 17, 18) else [])

    def payment(self, fid: int, parent: P.Person, c: dict) -> None:
        rng, tb = self.rng, TB()
        method = rng.choices(["card", "iban", "account"], [0.7, 0.15, 0.15])[0]
        brand = rng.choice(BRANDS)
        number = make_card(rng, brand)
        expiry = f"{rng.randint(1, 12):02d}/{rng.choice(['27', '28', '29', '30', '2028', '2029'])}"
        cvv = "".join(rng.choice(string.digits) for _ in range(4 if brand == "amex" else 3))
        with_cvv = rng.random() < 0.55
        slices = ["payment_" + (method if method != "card" else brand)]
        if method == "card" and rng.random() < 0.3:  # a payment log line: key=value in one line, no child
            tb.t(f"2026-06-{rng.randint(1, 28):02d} 12:01:44 payment ok invoice=INV-{rng.randint(1000, 9999)} card=")
            tb.e("CARD_NUMBER", number if rng.random() < 0.6 else card_text(rng, number), brand)
            tb.t(" exp=")
            tb.e("CARD_EXPIRY", expiry)
            if with_cvv:
                tb.t(" cvv=")
                tb.e("CARD_CVV", cvv)
            tb.t(f" amount={rng.randint(20, 90) * 100}\n")
            self.finish(tb, f"fam{fid:04d}-pay", "payment", "none", fid, [], slices + ["log"])
            return
        tb.t(f"Receipt R-{rng.randint(10000, 99999)}\nLessons for: ")
        tb.e("CHILD_NAME", c["full"])
        tb.t(" (")
        tb.e("SWIM_LEVEL", c["level"])
        tb.t(")\n")
        holder_key = "Cardholder" if method == "card" else "Account holder"
        tb.t(holder_key + ": ")
        tb.e("CARDHOLDER_NAME", parent.full)
        if method == "card":
            tb.t("\nCard: ")
            tb.e("CARD_NUMBER", card_text(rng, number), brand)
            tb.t("\nExp: ")
            tb.e("CARD_EXPIRY", expiry)
            if with_cvv:
                tb.t("\n" + rng.choice(["CVV", "CVC", "Security code"]) + ": ")
                tb.e("CARD_CVV", cvv)
        elif method == "iban":
            tb.t("\nDirect debit IBAN: ")
            tb.e("IBAN", parent.iban)
        else:
            tb.t("\nBank account number: ")
            tb.e("BANK_ACCOUNT", "".join(rng.choice(string.digits) for _ in range(rng.randint(10, 12))))
        tb.t(f"\nAmount: PHP {rng.randint(20, 90) * 100:,}.00\n")
        _negatives(rng, tb)
        self.finish(tb, f"fam{fid:04d}-pay", "payment", "unknown", fid, [], slices)

    def trainee(self, fid: int) -> None:
        rng, tb = self.rng, TB()
        parent = P.make_person(rng, ["en", "es", "ph", "de"], fid)
        teen = rng.random() < 0.4
        age = rng.randint(15, 17) if teen else rng.randint(19, 52)
        given = P._pick_name(rng, parent.culture)[0][0]
        full = " ".join([given] + parent.family)
        tb.t(f"Lifeguard course form LG-{rng.randint(1000, 9999)}\n")
        tb.t(rng.choice(["Trainee", "Applicant"]) + ": ")
        tb.e("CHILD_NAME", full)
        tb.t("\nDate of birth: ")
        tb.e("CHILD_DOB", dob_text(rng, dob_for_age(rng, age, self.as_of)), str(age))
        tb.t("\n")
        if teen:
            tb.t(rng.choice(KEYS["parent"]) + ": ")
            tb.e("GUARDIAN_NAME", parent.full)
            tb.t("\n" + rng.choice(KEYS["gphone"]) + ": ")
            tb.e("GUARDIAN_PHONE", P.phone_surface(rng, parent)[0])
            tb.t("\n")
            school, grade = _school(rng, age)
            tb.t("School: ")
            tb.e("SCHOOL", f"{school}, {grade}")
            tb.t("\n")
        else:
            tb.t(f"Phone: {P.phone_surface(rng, parent)[0]}\nEmail: {parent.email}\n")
            tb.spans[:] = [s for s in tb.spans if s.label not in ("CHILD_NAME", "CHILD_DOB")]  # an adult's name and birth date are for the general detectors
        if rng.random() < 0.5:
            brand = rng.choice(BRANDS)
            number = make_card(rng, brand)
            tb.t("Course fee paid by card: ")
            tb.e("CARD_NUMBER", card_text(rng, number), brand)
            tb.t("\nExp: ")
            tb.e("CARD_EXPIRY", f"{rng.randint(1, 12):02d}/{rng.choice(['27', '28', '29'])}")
            tb.t("\n")
        self.finish(tb, f"fam{fid:04d}-lg", "trainee", tier_of(age), fid, [age], ["teen_trainee" if teen else "adult_trainee"])


def generate_families(n_families: int, seed: int, as_of: dt.date = AS_OF) -> list[Record]:
    g = _Gen(seed, as_of)
    rng = g.rng
    for fid in range(n_families):
        parent = P.make_person(rng, ["en", "es", "ph", "de"], fid)
        kids = [g.child(parent) for _ in range(rng.choices([1, 2, 3], [0.5, 0.35, 0.15])[0])]
        for k, c in enumerate(kids):
            g.registration(fid, k, parent, c)
        if rng.random() < 0.6:
            g.parent_email(fid, parent, rng.choice(kids))
        g.payment(fid, parent, rng.choice(kids))
        if rng.random() < 0.2:
            g.trainee(fid)
    return g.records

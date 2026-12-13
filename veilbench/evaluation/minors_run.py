"""The measured run of the minors and payment data profile on generated swim school records.

What is counted, in one place so the README and docs/minors-payments-run.md quote the same numbers:

  found       ground truth values of each label that the detector found (right label, at least half overlap), and the
              false alarms; the minors' records found by tier; the planted birthday and age boundary children.
  readable    after each way of handling, how many card numbers, security codes and minors' identifiers can still be
              read in the output. Counted on the OUTPUT text against the ground truth, never against what the detector found.
  gate        how many outputs the gate refuses, and how many of a set of leaks planted into protected outputs it refuses.

Three ways of handling are compared on the same records: nothing (raw), the existing generic rules with the existing five
techniques, and this profile with its policy.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import Counter, defaultdict

from veilbench.corpus.families import AS_OF, generate_families
from veilbench.detect.base import merge_spans
from veilbench.detect.rules import RuleDetector
from veilbench.minors import MinorsPaymentsProfile
from veilbench.minors.children import MINOR_LABELS
from veilbench.minors.policy import TECHNIQUES as PROFILE_TECHNIQUES
from veilbench.schema import Record
from veilbench.transform.ops import TECHNIQUES as GENERIC_TECHNIQUES, Transformer

IDENTIFIER_LABELS = MINOR_LABELS - {"CHILD_AGE"}
PAYMENT_VALUE_LABELS = {"CARD_NUMBER", "CARD_CVV", "CARD_EXPIRY", "IBAN", "BANK_ACCOUNT", "CARDHOLDER_NAME"}
DIGITISH = {"CARD_NUMBER", "BANK_ACCOUNT", "IBAN", "GUARDIAN_PHONE"}
CONTEXT_WORDS = {"CARD_CVV": r"(?:cvv2?|cvc2?|cid|security code)", "CARD_EXPIRY": r"(?:exp(?:iry|iration)?)"}


def leaked(label: str, value: str, output: str) -> bool:
    """Can this ground truth value still be read in `output`?"""
    alnum = re.sub(r"[^0-9A-Za-z]", "", value)
    if label in CONTEXT_WORDS:
        return bool(re.search(r"(?i)\b" + CONTEXT_WORDS[label] + r"\b\W{0,4}" + re.escape(value) + r"(?![0-9])", output))
    if label in DIGITISH:
        return bool(re.search(r"(?<![0-9A-Za-z])" + r"[^0-9A-Za-z]{0,2}".join(re.escape(c) for c in alnum) + r"(?![0-9A-Za-z])", output, re.I))
    return bool(re.search(r"(?<![0-9a-z])" + re.escape(value.casefold()) + r"(?![0-9a-z])", output.casefold()))


def record_leaks(rec: Record, output: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = defaultdict(list)
    for s in rec.spans:
        if s.label == "CHILD_AGE":
            continue
        if leaked(s.label, rec.text[s.start:s.end], output):
            out[s.label].append(rec.text[s.start:s.end])
    return out


def detection_table(recs: list[Record], profile: MinorsPaymentsProfile) -> dict:
    tp, fn, fp = Counter(), Counter(), Counter()
    tiers = Counter()
    boundary = Counter()
    brands_found, brands_total = Counter(), Counter()
    neg_hits = 0
    for r in recs:
        spans, tier = profile.detect(r.text)
        truth_tier = r.meta["tier"]
        tiers[(truth_tier, tier)] += 1
        for sl in ("age_boundary", "birthday_edge"):
            if sl in r.slices and truth_tier != "unknown":
                boundary[(sl, "total")] += 1
                boundary[(sl, "right")] += tier == truth_tier
        for g in r.spans:
            hit = any(s.label == g.label and s.iou(g) >= 0.5 for s in spans)
            (tp if hit else fn)[g.label] += 1
            if g.label == "CARD_NUMBER":
                brands_total[g.canon] += 1
                brands_found[g.canon] += hit
        for s in spans:
            if not any(s.label == g.label and s.iou(g) >= 0.5 for g in r.spans):
                fp[s.label] += 1
        neg_hits += sum(1 for s in spans for n in r.negatives if s.label in ("CARD_NUMBER", "BANK_ACCOUNT", "CARD_CVV") and s.overlaps(n))
    labels = sorted(set(tp) | set(fn) | set(fp))
    minors_truth = [r for r in recs if r.meta["tier"] in ("under13", "13to17")]
    minors_found = sum(1 for r in minors_truth if profile.detect(r.text)[1] == r.meta["tier"])
    minors_as_minor = sum(1 for r in minors_truth if profile.detect(r.text)[1] in ("under13", "13to17"))
    return {
        "per_label": {l: {"found": tp[l], "missed": fn[l], "false_alarms": fp[l]} for l in labels},
        "tier_confusion": {f"{a} -> {b}": n for (a, b), n in sorted(tiers.items())},
        "minors_records": len(minors_truth), "minors_records_right_tier": minors_found, "minors_records_flagged_as_minor": minors_as_minor,
        "boundary": {f"{sl} {k}": n for (sl, k), n in sorted(boundary.items())},
        "brands": {b: {"found": brands_found[b], "total": brands_total[b]} for b in sorted(brands_total)},
        "negative_hits": neg_hits,
    }


def _plant(rec: Record, out: str, kind: str) -> str | None:
    spans = {s.label: rec.text[s.start:s.end] for s in reversed(rec.spans)}
    if kind == "card number" and "CARD_NUMBER" in spans:
        return out + f"\nCard: {spans['CARD_NUMBER']}\n"
    if kind == "security code" and "CARD_CVV" in spans:
        return out + f"\nCVV: {spans['CARD_CVV']}\n"
    if kind == "child's name" and "CHILD_NAME" in spans:
        return out + f"\nChild: {spans['CHILD_NAME']}\n"
    if kind == "date of birth" and "CHILD_DOB" in spans:
        return out + f"\nDate of birth: {spans['CHILD_DOB']}\n"
    return None


def run(n_families: int = 300, seed: int = 11, as_of: dt.date = AS_OF) -> dict:
    recs = generate_families(n_families, seed, as_of)
    profile = MinorsPaymentsProfile(as_of=as_of)
    detect_cache = {r.id: profile.detect(r.text) for r in recs}
    totals = {
        "records": len(recs), "kinds": dict(Counter(r.kind for r in recs)),
        "truth_tiers": dict(Counter(r.meta["tier"] for r in recs)),
        "card_numbers": sum(1 for r in recs for s in r.spans if s.label == "CARD_NUMBER"),
        "security_codes": sum(1 for r in recs for s in r.spans if s.label == "CARD_CVV"),
        "records_with_child_name_or_dob": sum(1 for r in recs if any(s.label in ("CHILD_NAME", "CHILD_DOB") for s in r.spans)),
        "records_with_minor_identifier": sum(1 for r in recs if any(s.label in IDENTIFIER_LABELS for s in r.spans)),
        "records_with_payment_value": sum(1 for r in recs if any(s.label in PAYMENT_VALUE_LABELS for s in r.spans)),
    }
    rules = RuleDetector()

    def measure(method: str, technique: str, fn) -> dict:
        row, by_label = Counter(), Counter()
        for r in recs:
            out = fn(r)
            lk = record_leaks(r, out)
            by_label.update({label: len(values) for label, values in lk.items()})
            row["card_readable"] += len(lk.get("CARD_NUMBER", []))
            row["cvv_readable"] += len(lk.get("CARD_CVV", []))
            row["minor_records_readable"] += any(l in IDENTIFIER_LABELS for l in lk)
            row["child_name_or_dob_readable"] += any(l in ("CHILD_NAME", "CHILD_DOB") for l in lk)
            row["payment_records_readable"] += any(l in PAYMENT_VALUE_LABELS for l in lk)
            spans, _ = detect_cache[r.id]
            row["card_shaped_in_output"] += sum(1 for s in profile.detect(out)[0] if s.label == "CARD_NUMBER")
            row["gate_refused"] += bool(profile.gate(out, r.text, spans))
        return {"method": method, "technique": technique, **row, "readable_by_label": dict(sorted(by_label.items()))}

    rows = [measure("raw, no handling", "none", lambda r: r.text)]
    for t in GENERIC_TECHNIQUES:
        tr = Transformer(t, seed=3)
        rows.append(measure("generic rules + existing technique", t, lambda r, tr=tr: tr.apply(r.text, merge_spans(rules.detect(r.text)))))
    for t in PROFILE_TECHNIQUES:
        rows.append(measure("minors and payment profile", t, lambda r, t=t: profile.apply(r.text, *detect_cache[r.id], t)[0]))

    refused = {}
    for kind in ("card number", "security code", "child's name", "date of birth"):
        n = ok = 0
        for r in recs:
            spans, tier = detect_cache[r.id]
            clean = profile.apply(r.text, spans, tier, "redact")[0]
            planted = _plant(r, clean, kind)
            if planted is None:
                continue
            n += 1
            ok += bool(profile.gate(planted, r.text, spans))
        refused[kind] = {"planted": n, "refused": ok}
    clean_refused = sum(1 for r in recs for t in PROFILE_TECHNIQUES if profile.gate(profile.apply(r.text, *detect_cache[r.id], t)[0], r.text, detect_cache[r.id][0]))

    return {
        "n_families": n_families, "seed": seed, "as_of": as_of.isoformat(), "totals": totals,
        "detection": detection_table(recs, profile), "handling": rows,
        "planted_leaks": refused, "profile_outputs_refused_by_gate": clean_refused, "profile_outputs": len(recs) * len(PROFILE_TECHNIQUES),
    }


def to_markdown(res: dict, command: str) -> str:
    t, d = res["totals"], res["detection"]
    L = [f"# Minors and payment data: measured run", "",
         f"Command: `{command}`", "",
         f"Generated sample: {res['n_families']} families, seed {res['seed']}, reference date {res['as_of']}: {t['records']} records "
         f"({', '.join(f'{v} {k}' for k, v in t['kinds'].items())}). No real child and no real card is in it. "
         f"{t['card_numbers']} card numbers, {t['security_codes']} security codes, {t['records_with_minor_identifier']} records that carry a child or guardian identifier.", "",
         "## What the detector found", "",
         "| label | found | missed | false alarms |", "|---|---|---|---|"]
    for lab, v in d["per_label"].items():
        L.append(f"| {lab} | {v['found']} | {v['missed']} | {v['false_alarms']} |")
    L += ["", f"Minors' records (true tier under 13 or 13 to 17): {d['minors_records']}; flagged with the right tier {d['minors_records_right_tier']}, flagged as a minor's record {d['minors_records_flagged_as_minor']}.",
          "", "Tier of the record, truth then detected: " + "; ".join(f"{k}: {v}" for k, v in d["tier_confusion"].items()) + ".", "",
          "Boundary children (ages 12, 13, 17, 18, and a birthday on the reference day or the day after): " + "; ".join(f"{k} {v}" for k, v in d["boundary"].items()) + ".", "",
          "Card numbers found by brand: " + ", ".join(f"{b} {v['found']} of {v['total']}" for b, v in d["brands"].items()) + f". Order numbers, tracking numbers and masked cards flagged as card, account or security code: {d['negative_hits']}.", "",
          "## What can still be read after each way of handling", "",
          f"Counted on the output text against the ground truth. Totals: {t['card_numbers']} card numbers, {t['security_codes']} security codes, {t['records_with_child_name_or_dob']} records with a child's name or birth date, {t['records_with_minor_identifier']} records with any minor identifier (name, birth date, school, swim level, guardian name, phone, e-mail or home address), {t['records_with_payment_value']} records with a payment value, {t['records']} outputs.", "",
          "| way of handling | technique | card numbers readable | card shaped values in the output | security codes readable | records where a child's name or birth date is readable | records with any minor identifier readable | records with a payment value readable | outputs the gate refuses |",
          "|---|---|---|---|---|---|---|---|---|"]
    for r in res["handling"]:
        L.append(f"| {r['method']} | {r['technique']} | {r.get('card_readable', 0)} | {r.get('card_shaped_in_output', 0)} | {r.get('cvv_readable', 0)} | {r.get('child_name_or_dob_readable', 0)} | {r.get('minor_records_readable', 0)} | {r.get('payment_records_readable', 0)} | {r.get('gate_refused', 0)} |")
    mine = [r for r in res["handling"] if r["method"] == "minors and payment profile"]
    L += ["", "What the profile still leaves readable, by label and technique (values, not records): "
          + "; ".join(f"{r['technique']}: {r['readable_by_label'] or 'nothing'}" for r in mine) + ". "
          "The generator writes a school as an abbreviation (for example `Lahug ES`) in one e-mail template, and the rules read a school only when it ends in a word such as `Elementary School` or sits after a field name, so those values are missed and the gate cannot see what the detectors missed."]
    L += ["", "## The gate", "",
          f"On the profile's own outputs the gate refused {res['profile_outputs_refused_by_gate']} of {res['profile_outputs']}. Leaks planted into a redacted output:", "",
          "| planted leak | planted | refused |", "|---|---|---|"]
    for k, v in res["planted_leaks"].items():
        L.append(f"| {k} | {v['planted']} | {v['refused']} |")
    return "\n".join(L) + "\n"

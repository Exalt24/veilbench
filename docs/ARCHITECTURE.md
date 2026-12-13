# How it fits together

```mermaid
flowchart LR
  raw["raw text, JSON, CSV, logs"] --> struct["structured.py<br/>walk every leaf and key,<br/>open nested JSON, fail closed"]
  struct --> det
  subgraph det["detectors, merged by priority"]
    rules["rules + validators"] --> merge
    stat["statistical model"] --> merge
    spacy["spaCy"] --> merge
    gliner["GLiNER PII"] --> merge
    llm["LLM second pass<br/>sees only what is left"] --> merge
  end
  merge["merge_spans"] --> ops["transform/ops.py<br/>redact, mask, pseudonymize,<br/>anonymize, synthesize"]
  ops --> out["cleaned output"]
  out --> eval["leak count, utility,<br/>linkage attack"]
  merge --> bound["boundary.py<br/>keyed aliases, vault, restore,<br/>egress gate, stream scrubber"]
```

Source files: `veilbench/structured.py`, `veilbench/detect/`, `veilbench/transform/ops.py`, `veilbench/boundary.py`. The boundary reuses the same detectors and the same merge; its design is in [BOUNDARY.md](BOUNDARY.md).

The minors and payment data profile (`veilbench/minors/`) sits beside the detectors: `payments.py` (card numbers by Luhn plus brand prefix, security codes, expiry, IBAN, bank accounts) and `children.py` (age tiers and child fields) produce spans, `policy.json` maps each label to an action per technique, and `profile.py` applies it and runs the gate, which checks the output against the values found in the input and then runs the detectors on the output. It reuses `detect/rules.py` for names, e-mail, phones, addresses and birth dates. The sources for its rules are in [minors-and-payments-sources.md](minors-and-payments-sources.md).

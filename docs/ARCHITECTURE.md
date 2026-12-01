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

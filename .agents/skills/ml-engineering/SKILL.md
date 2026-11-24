---
name: ml-engineering
description: Frame a PrivacyGuard detection problem and decide whether a model is justified. Use before proposing, comparing, accepting, or rejecting a statistical recognizer, NLP model, training run, or new ML dependency; when scoping a ROADMAP ML item; or when choosing between rules, validators, Presidio components, and models under quality, latency, memory, size, and maintenance limits.
---

# ML Engineering

## Activate when

- A task proposes a model, training, or ML dependency, or asks whether ML can close a measured miss pattern.
- Data work: `dataset-engineering`. Measurement: `ml-evaluation-error-analysis`.

## Procedure

1. State the product failure: category, language, document type, measured gap from [quality/README.md](../../../docs/quality/README.md). No measured gap: stop.
2. Route by target. Formal identifier: rule plus validator. Labeled field or column: context rule or `PR-11`. Names and organizations in free text: statistical candidate.
3. Measure the current detector on the admitted `development` split first. This is the baseline.
4. Climb the ladder one step at a time, only when evidence shows the lower step cannot close the gap: rule or validator fix; existing Presidio component; existing model admissible under `QR-02`; fine-tune a small model on admitted data; custom architecture.
5. Estimate cost before work: installed size, cold start, CPU time per 100k characters, peak RAM, new locked packages, retraining burden. Compare with [ARCHITECTURE.md §6](../../../docs/ARCHITECTURE.md#6-resource-limits).
6. Judge product effect: fully protected rate and false masks a reviewer must undo, per language. F1 alone does not decide.

## Decision criteria

- Accept only when `QR-07` holds on admitted sets and cost fits the limits.
- No admissible data: data problem. Do not add model capacity.
- Rejection is a valid outcome. Record it with measurements (`QR-07`, ROADMAP, STATE).

## Critical failure modes

- Choosing a model because it is popular, larger, or leads an unrelated benchmark.
- Extending a gain from one language or domain to others (see D-12).
- Replacing a checksum or structure validator with a model.
- Any model path outside `RecognizerRegistry`, policy, or review (D-09, `PR-03`).

## Done when

Problem, baseline, ladder step, cost estimate, and decision with evidence are recorded.

Sources: Zinkevich, *Rules of ML* #1–#3; Kapoor & Narayanan, *Patterns* 2023; NIST AI RMF 1.0, MEASURE 2.5.

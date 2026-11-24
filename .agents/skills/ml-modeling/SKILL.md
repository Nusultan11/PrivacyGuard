---
name: ml-modeling
description: Decide whether PrivacyGuard needs a model, then train, package, integrate, and maintain the local name and organization recognizer. Use when proposing ML, changing detection_ner.py, evaluation/train_ner.py, evaluation/ner, or src/privacyguard/models, choosing a base model, training or tuning, handling Kazakh, Russian, English, or mixed-language NER, optimizing inference, or replacing, recording, or rolling back a model.
---

# ML Modeling

## Activate when

- A task proposes, trains, ships, or changes a model. Data and measurement: `ml-data-evaluation`. Procedure: [api.md §5](../../../docs/developer/api.md#nameorganization-model-detection_nerpy-d-12).

## Decide

1. State the measured product gap (category, language, document type). None: stop.
2. Route: formal identifier → rule and validator; labeled field → context rule or `PR-11`; names and organizations in free text → model candidate.
3. Climb one step only when the lower one fails: rule fix → Presidio component → admissible existing model → fine-tuned small model → custom. No admissible data is a data problem, not a capacity problem.
4. Estimate size, cold start, CPU time, RAM, and new packages first. Accept only under `QR-07` and [limits](../../../docs/ARCHITECTURE.md#6-resource-limits); rejection with measurements is a valid result.

## Train

5. Base model licence permits redistribution; training data documented; no auto-labeled components (`QR-02`, D-02).
6. Train on `training`; select checkpoints, epochs, thresholds on `development`; fix seeds. Add seeds or runs only while the decision margin is below seed variance.
7. Rare classes: report per class, contrast class; no template oversampling, name substitution, or distillation from model output.
8. Diagnose before tuning: overfit and memorized names, label noise, then capacity.

## Integrate (D-12)

9. `EntityRecognizer` in `RecognizerRegistry` through `SpacyNlpEngine`; never `SpacyNlpEngine.load()`, hub IDs, or any download. Findings stay unconfirmed (`PR-03`).
10. Verify the combined SHA-256 before load; missing, altered, extra files or inference error block (`NER_MODEL_UNAVAILABLE`, `PR-07`). Load once; cap threads.
11. Offsets on the original string; cover the whole inflected token; trim blanks; overlapping windows for long text, union merge. Disclose any language gate.
12. Compress only for a measured size or latency problem, then re-measure `QR-07`.

## Record and replace

13. Receipt: data hashes, config hash, seed, commit, digest, results (`QR-11`). Git and JSON only.
14. Before shipping, scan vocabulary, string store, and metadata for training text. Delete work folders and unselected checkpoints.
15. Replacement: new digest, `POLICY_VERSION` bump, `detection_snapshot.py --rules-only` unchanged, full quality re-run. Rollback restores the previous artifact and digest.

## Critical failure modes

- Model chosen for popularity or unrelated benchmarks; one language's gain generalized.
- Model replacing a checksum validator.

## Done when

Decision recorded with evidence; model failure paths tested; installed program passes `QR-09`.

Sources: Zinkevich, Rules of ML; Sculley et al., NeurIPS 2015; Dodge et al., arXiv:2002.06305; Yeshpanov et al., KazNERD, LREC 2022; Conneau et al., ACL 2020; Carlini et al., USENIX Security 2019; Presidio NLP engine docs.

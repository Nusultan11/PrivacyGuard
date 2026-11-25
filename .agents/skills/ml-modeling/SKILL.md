---
name: ml-modeling
description: Decide whether PrivacyGuard needs a model, then train, tune, package, integrate, and maintain local name and organization recognizers. Use when proposing ML, changing detection_ner.py, evaluation/train_ner.py, train_transformer.py, onnx_ner.py, evaluation/ner, or src/privacyguard/models, choosing a base model, training or tuning with Optuna, running Kaggle jobs, handling Kazakh, Russian, English, or mixed-language NER, optimizing inference, or replacing, recording, or rolling back a model.
---

# ML Modeling

## Activate when

- A task proposes, trains, ships, or changes a model. Data: `ml-data-evaluation`. Procedure: [api.md §5](../../../docs/developer/api.md#name-model-detection_nerpy-d-12-and-ml-candidates-d-13). Gates: `QR-07`, `QR-13`, `QR-14`.

## Decide

1. State the measured gap and its task in the [ML architecture](../../../docs/ARCHITECTURE.md#9-ml-architecture) (contract: `SR-17`). None: stop.
2. Route: formal identifier → rule and validator; labeled field → context rule or `PR-11`; names and organizations in free text → model candidate.
3. Climb one step only when the lower one fails: rule fix → Presidio component → admissible model → fine-tuned compact encoder. Missing data is not a capacity problem.
4. Estimate size, cold start, CPU time, RAM, and packages against the `QR-07` budget first.

## Train (Kaggle only)

5. Base model: redistributable licence, documented pretraining, no silver-label NER supervision (`QR-02`); note benchmark contamination.
6. Screen candidates with one fixed recipe; tune the chosen one with Optuna (TPE, median pruning, bounded budget) on development parts; retrain the best with three seeds.
7. Rare classes: per-class metrics, contrast classes; no template oversampling, name substitution, or distillation.
8. Diagnose before tuning: train/development gap, memorized versus unseen names, label noise, then capacity.

## Integrate (D-12)

9. Presidio `RecognizerRegistry` recognizer fed by `NlpArtifacts`. No `SpacyNlpEngine.load()`, hub ID, or download; verify the digest before loading.
10. Inference without training packages (ONNX Runtime + `tokenizers`, or spaCy); cap threads against the job executor.
11. Offsets on the original string; whole inflected words; trim blanks; overlapping windows, union merge; decoding shared with training. Disclose any language gate.
12. Quantize or compress only for a measured size or latency need; the result is a new candidate (parity check, `QR-07`).

## Record and replace

13. Receipt per experiment in `docs/quality/`; studies and artifacts in persistent storage, never in Git except the shipped model.
14. Before shipping, scan vocabulary, string store, and metadata for training text; ship no optimizer state.
15. Replacement and rollback follow `QR-14`. A rejected candidate is a valid result: record it and leave no code in `src/`.

## Critical failure modes

- Model chosen for popularity or unrelated benchmarks; one language's gain generalized.
- Model replacing a checksum validator.

Sources: Zinkevich, Rules of ML; Sculley et al., NeurIPS 2015; Dodge et al., arXiv:2002.06305; Akiba et al., Optuna, KDD 2019; Yeshpanov et al., KazNERD, LREC 2022; Conneau et al., ACL 2020; Carlini et al., USENIX Security 2019; Presidio NLP engine docs; ONNX Runtime quantization docs.

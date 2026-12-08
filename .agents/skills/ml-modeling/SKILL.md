---
name: ml-modeling
description: Design, reuse, train, tune, export, package, integrate, and maintain local name and organization recognizers. Use when proposing ML, changing detection_ner.py, evaluation/train_ner.py, train_transformer.py, onnx_ner.py, evaluation/ner, evaluation/models.json, or src/privacyguard/models, choosing a base model or checkpoint, training or tuning, handling Kazakh, Russian, English, or mixed-language NER, optimizing inference, or replacing, recording, or rolling back a model.
---

# ML Modeling

## Purpose
Deliver strong, compact, offline local recognizers that improve real privacy protection within their operational scope.

## Activate when
- Training, evaluating, integrating, optimizing, or replacing a statistical recognizer. Data: `ml-data-evaluation`. Design: [ARCHITECTURE §7](../../../docs/ARCHITECTURE.md#7-statistical-recognition-hybrid-architecture). Gates: `QR-07`, `QR-13`, `QR-14`. Register: [models.json](../../../evaluation/models.json).

## Decision rules
1. Target open-vocabulary gaps (personal and organization names in free text); keep formal identifiers and checksum validators deterministic (`SR-17`).
2. Agents have full autonomy over architecture, base model, checkpoint reuse, preprocessing, training recipe, tuning, and routing — choose the most effective approach backed by evidence.
3. Scope models deterministically (by script/category) to where they deliver a clear net improvement; do not require universal gains across unrelated out-of-domain benchmarks.
4. Prefer compact, fast ONNX models (`onnxruntime` + `tokenizers`) or spaCy pipelines that fit the desktop resource budget (`QR-07` criterion 4).
5. Evaluate integrated behavior on the application path (`--pipeline document`) using E1, calibrated E1-AI, and/or zero-leakage R2 reference evidence alongside full regression checks.
6. Check ONNX/runtime parity (≥ 99% identical on development lines) and local AppContainer load (`evaluation/load_app.py`) before integrating.

## Requirements
- Deployable lineage only: base models, teachers, and training datasets must be registered with deployable licences and pass `evaluation/provenance.py check`.
- Presidio integration: feed `NlpArtifacts`, verify SHA-256 digest before loading, never download at runtime, fail closed (`SR-12`, `SR-17`), cap inference threads.
- Keep offsets on the original string, trim edge blanks/separators, and share decoding logic with training.
- Register every trained or shipped model in `evaluation/models.json` with digests, exposure, evidence, and obligations.

## Prohibited
- Models replacing checksum validators or setting security/policy actions (`SR-17`).
- Synthetic source text (`QR-02`) or training on protected evaluation/reference parts (`QR-04`).
- Training text in shipped vocabularies/metadata; rejected candidate code left in `src/`.

## Verification
- Meet `QR-07` criteria on the integrated detector, bump `POLICY_VERSION`, pass `provenance.py check` and `tests/test_ner.py`, and run installed verification (`QR-09`).

---
name: ml-modeling
description: ML Modeling. Use for statistical recognizer training, export, inference or replacement.
---

# ML Modeling

## Purpose
Deliver strong, compact, offline local recognizers that improve real privacy protection within their operational scope.

## Activate when
- Training, evaluating, integrating, optimizing, or replacing a statistical recognizer. Data: `ml-data-evaluation`. Design: [ARCHITECTURE §7](../../../docs/ARCHITECTURE.md#7-statistical-recognition-hybrid-architecture). Gates: `QR-07`, `QR-13`, `QR-14`. Register: [models.json](../../../evaluation/models.json).

## Decision rules
Follow QR-13 for the hypothesis, frozen baselines, controlled ablations, calibration and stopping rule. Use `research-operations` for compute. Before replacement enforce QR-07.7 independently of development gains.
1. Target open-vocabulary gaps (personal and organization names in free text); keep formal identifiers and checksum validators deterministic (`SR-17`).
2. Scope models deterministically (by script/category) to where they deliver a clear net improvement; do not require universal gains across unrelated out-of-domain benchmarks.
3. Prefer compact, fast ONNX models (`onnxruntime` + `tokenizers`) or spaCy pipelines that fit the desktop resource budget (`QR-07` criterion 4).
4. Evaluate integrated behavior on the application path (`--pipeline document`) under [QR-07](../../../docs/QUALITY.md#qr-07-local-product-statistical-model-qualification).
5. Check ONNX/runtime parity (QR-07 criterion 5) and local AppContainer load (`evaluation/load_app.py`) before integrating.

## Requirements
- Deployable lineage only: base models, teachers, and training datasets must be registered with deployable licences and pass `evaluation/provenance.py check`.
- Presidio integration: feed `NlpArtifacts`, verify SHA-256 digest before loading, never download at runtime, fail closed (`SR-12`, `SR-17`), cap inference threads.
- Keep offsets on the original string, trim edge blanks/separators, and share decoding logic with training.
- Register every trained or shipped model in `evaluation/models.json` with digests, exposure, evidence, and obligations.

## Prohibited
- Models replacing checksum validators or setting security/policy actions (`SR-17`).
- Training text in shipped vocabularies/metadata; rejected candidate code left in `src/`.

## Verification
- Run `tests/test_ner.py` and provenance checks. For integration or rollback follow [QR-14](../../../docs/QUALITY.md#qr-14-model-lifecycle).

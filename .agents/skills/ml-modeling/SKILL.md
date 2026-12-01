---
name: ml-modeling
description: Decide whether PrivacyGuard needs a model, then reuse, train, tune, specialize, package, integrate, and maintain local name and organization recognizers. Use when proposing ML, changing detection_ner.py, evaluation/train_ner.py, train_transformer.py, onnx_ner.py, evaluation/ner, evaluation/models.json, or src/privacyguard/models, choosing a base model or checkpoint, training or tuning with Optuna, running Kaggle jobs, handling Kazakh, Russian, English, or mixed-language NER, optimizing inference, or replacing, recording, or rolling back a model.
---

# ML Modeling

## Purpose
The smallest qualified set of recognizers closes the measured T1 gap, reusing earlier work.

## Activate when
- A task proposes, trains, ships, or changes a model. Data: `ml-data-evaluation`. Design: [ARCHITECTURE §7](../../../docs/ARCHITECTURE.md#7-statistical-recognition-hybrid-architecture). Gates: `QR-07`, `QR-13`, `QR-14`. Register: [models.json](../../../evaluation/models.json).

## Decision rules
1. State the measured gap within T1 (names, organizations in free text). Identifiers and labeled fields stay deterministic. No gap: stop.
2. Climb one step only when the lower fails: rule fix → Presidio component → existing checkpoint → continued training → new training from pretrained weights.
3. Read the register first: reuse a checkpoint whose exposure and licence fit; target its recorded rejection reason.
4. Compare on the same parts: the checkpoint unchanged, continued training, and training from pretrained weights; report regressions the parent passed.
5. Shared first: extend the shared recognizer; add a specialized one only when error analysis and a controlled experiment show the shared one cannot pass there.
6. Estimate size, load time, CPU time, and RAM against `QR-07` criterion 4 before training.
7. Baseline first; Optuna and repeated seeds under `QR-13`; record data rights, label coverage and lineage.
8. Never repeat a rejected experiment without new data, method, or deployment condition.

## Requirements
- Base and teacher models: listed licence and exposure (`base_models`, `teacher_models`, `annotation_models`); deploy only a lineage passing `evaluation/provenance.py` (D-19); report reference results sharing a teacher as teacher-correlated (`QR-15`).
- Integration: a Presidio recognizer fed by `NlpArtifacts`; digest verified before loading; no `SpacyNlpEngine.load()` or hub ID; ONNX Runtime and `tokenizers` or spaCy only; threads capped.
- Offsets on the original string; blanks trimmed; windows merged; decoding shared with training.
- Quantization or pruning only for a measured need; the result is a new candidate with parity proof.
- Register parent, exposure, artifacts, SHA-256 and result; archive eligible checkpoints and studies.

## Prohibited
- A model replacing a checksum validator or deciding an action (`SR-17`).
- Generated source text, template oversampling or name substitution (`QR-02`); test text in teacher inference whose output trains or selects a model (`QR-15` calibration only measures annotators).
- Scoring a descendant on its ancestors' learning parts; promoting a model for its cost or promise.
- Training text in a shipped vocabulary, string store, or metadata; candidate code left in `src/` after rejection.

## Verification
- `QR-07` criteria on the integrated detector, then `QR-14` replacement and installed verification; the shipped model stays until then.

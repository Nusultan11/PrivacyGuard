---
name: ml-data-evaluation
description: ML Data and Evaluation. Use for dataset intake, annotation, leakage, scoring or error analysis.
---

# ML Data and Evaluation

## Purpose
Quality evidence comes from admitted real data, through leakage-safe parts, measured reproducibly and reported honestly with its evidence class.

## Activate when
- Dataset admission, AI annotation, leakage checks, or recognition evaluation (`QR-01`–`QR-05`, `QR-11`, `QR-15`). Commands: [api.md §5](../../../docs/developer/api.md#5-extending-detection-and-ml).

## Decision rules
1. Record [admission and coverage](../../../docs/QUALITY.md#3-data-governance) in [datasets.json](../../../evaluation/datasets.json) before scoring.
2. Validate split roles and source groups before sampling (QR-03). Never treat absent labels in partial data as negatives.
3. Keep `contamination-scan.v3` clean: pin `parsed_samples`, run leakage checks (`real_data.py --scan-only` when protected parts change), and verify `train_ner.py prepare` removes overlaps with evaluation/reference parts.
4. Follow [QR-15](../../../docs/QUALITY.md#qr-15-ai-assisted-annotation) for AI labels and self-review. Validate offsets, links and hashes with `annotation.py` and bind the calibration receipt.
5. Measure on the application path (`real_data.py --pipeline document`) against rules-only and shipped baselines on the same host/cohorts.
6. Analyze errors on development or diagnostic parts to guide the next iteration (misses, boundaries, false positives, domain gaps, seen vs unseen).

## Requirements
- Before admission or corpus changes follow QR-01 EDA. Bind the audit and grouped role manifest to immutable releases. Quantify annotation gaps and bias, compare approved aggregates and document decisions. Keep sealed labels out of exploration.
- Report exact/overlap precision, recall, F1, gold support, fully protected rate, and document-level privacy metrics per dataset, language, and category.
- Always distinguish evidence classes (`E1` human-verified, `E1-AI` calibrated AI-verified, `R2` self-verified) and disclose shared teachers or known exposure (`models.json`).
- Record licence obligations and rights accurately.

## Prohibited
- Dataset text or mention surfaces in any committed file (`QR-04`).

## Verification
- Receipts in `docs/quality/` meet `QR-11`; register and provenance tests pass (`tests/test_ml_pipeline.py`, `tests/test_provenance.py`, `tests/test_ai_annotation.py`).

---
name: ml-data-evaluation
description: Admit, audit, split, prepare, and measure real data for PrivacyGuard recognition quality, and analyze errors. Use when finding, adding, converting, splitting, or storing a dataset, running evaluation/data_audit.py or train_ner.py prepare, checking annotation quality, leakage, or offsets, running evaluation/real_data.py, comparing detectors, interpreting precision, recall, F1, or fully protected rate, or reporting quality.
---

# ML Data and Evaluation

## Purpose
Quality evidence comes from admitted real data, through leakage-safe parts, measured reproducibly and reported honestly with its evidence class.

## Activate when
- Dataset admission, AI annotation, leakage checks, or recognition evaluation (`QR-01`–`QR-05`, `QR-11`, `QR-15`). Commands: [api.md §5](../../../docs/developer/api.md#5-extending-detection-and-ml).

## Decision rules
1. Admission: pin URL (or `private_release` storage path) and SHA-256; record provenance, licence, obligations, `deployable_training`, roles, label mapping, annotation method/coverage, and known exposure.
2. Preserve official splits; otherwise partition 70/15/15 grouped by source and near duplicates.
3. Keep `contamination-scan.v3` clean: pin `parsed_samples`, run leakage checks (`real_data.py --scan-only` when protected parts change), and verify `train_ner.py prepare` removes overlaps with evaluation/reference parts.
4. AI-assisted annotation (`QR-15`): use calibrated AI workflows (`ai_documents_v1`, evidence E1-AI) for training, development, and isolated evaluation, or two-pass self-verification (`agent_documents_v1`, evidence R2) for diagnostic references. Validate offsets and hashes with `annotation.py` and attach a benchmark calibration receipt (`quality_report`).
5. Measure on the application path (`real_data.py --pipeline document`) against rules-only and shipped baselines on the same host/cohorts.
6. Analyze errors on development or diagnostic parts to guide the next iteration (misses, boundaries, false positives, domain gaps, seen vs unseen).

## Requirements
- Report exact/overlap precision, recall, F1, gold support, fully protected rate, and document-level privacy metrics per dataset, language, and category.
- Always distinguish evidence classes (`E1` human-verified, `E1-AI` calibrated AI-verified, `R2` self-verified) and disclose shared teachers or known exposure (`models.json`).
- Record licence obligations and rights accurately.

## Prohibited
- Synthetic, generated, or machine-translated source text for learning or quality evidence (`QR-02`).
- Training on evaluation/reference parts, bypassing leakage checks, or misrepresenting AI/self-verified evidence as human-verified E1.
- Dataset text or mention surfaces in any committed file (`QR-04`).

## Verification
- Receipts in `docs/quality/` meet `QR-11`; register and provenance tests pass (`tests/test_ml_pipeline.py`, `tests/test_provenance.py`, `tests/test_ai_annotation.py`).

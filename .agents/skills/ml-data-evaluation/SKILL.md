---
name: ml-data-evaluation
description: Admit, audit, explore, split, prepare, and measure real data for PrivacyGuard recognition quality, and analyze errors. Use when finding, adding, converting, splitting, or storing a dataset, running evaluation/data_audit.py or train_ner.py prepare, checking annotation quality, leakage, budgets, or offsets, running evaluation/real_data.py, comparing detectors, interpreting precision, recall, F1, or fully protected rate, or reporting quality.
---

# ML Data and Evaluation

## Purpose
Quality evidence comes only from admitted real data, through leakage-safe parts, measured once and reported honestly.

## Activate when
- A task touches datasets or produces, compares, or interprets recognition quality. Rules: `QR-01`–`QR-05`, `QR-11`, `QR-13`. Every computation runs on Kaggle through `evaluation/kaggle_run.py`; commands: [api.md §5](../../../docs/developer/api.md#5-extending-detection-and-ml).

## Decision rules
1. Admission: search public catalogues by public names; pin URL and SHA-256; record applicable rights, provenance, annotation method and coverage, roles, label mapping and known exposure. A definition that differs from a PrivacyGuard category narrows the claim.
2. Assign roles before any result; keep official splits; otherwise `split` 70/15/15 by near-duplicate group.
3. Audit before preprocessing: integrity and leakage on every part; exploration on learning parts only (`data_audit.py`). Check offsets against gold; padded, empty, nested, line-crossing spans; NFC, homoglyphs (Kazakh `і`/Latin `i`), invisible and no-break characters; duplicates and conflicting labels; seen versus unseen mentions; lengths that need windows.
4. Each preprocessing step cites an audit count. Correct gold only through a versioned patch fixed before measurement.
5. Validate after preprocessing: `data_audit.py --corpus` on the prepared corpus; the receipt shows each step's effect and the realized dataset and language mix.
6. Use fixed development cohorts, learning curves and resource measurements to decide scale and mix.
7. Measurement: freeze commit, rules, model digest, threshold, and policy; fix `QR-07` criteria first; run the test parts once; baselines are rules-only and the shipped configuration on the same parts and host.
8. Error analysis on development parts after every experiment: miss, boundary, type, annotation, offset, integration, domain, seen versus unseen; misses before false masks; per language and category.

## Requirements
- Fully protected rate is the privacy metric; report exact and overlap per dataset, language, category, with Wilson intervals; paired bootstrap for system differences.
- Exposure of every measured model is in `evaluation/models.json` (`QR-14`), corrected splits as `historical_exposure`.
- Rights: `obligations` and `rights_review` from actual text and annotation terms.

## Prohibited
- Generated or machine-translated source text for learning or evidence. Automatic labels can support training under `QR-02`. Development and test require complete human verification.
- Reading test texts, labels, or errors to design anything; tuning or selecting on a test part.
- Random sentence splits; best-of-N runs; a macro average hiding a failing language.
- Dataset text or mention surfaces in any committed file (`QR-04`).

## Verification
- Receipts in `docs/quality/` meet `QR-11` and `QR-13`; register tests pass (`tests/test_ml_pipeline.py`).

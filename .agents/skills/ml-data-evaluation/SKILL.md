---
name: ml-data-evaluation
description: Admit, audit, explore, split, prepare, and measure real data for PrivacyGuard recognition quality, and analyze errors. Use when finding, adding, converting, splitting, or storing a dataset, running evaluation/data_audit.py or train_ner.py prepare, checking annotation quality, leakage, or offsets, running evaluation/real_data.py, comparing detectors, interpreting precision, recall, F1, or fully protected rate, or reporting quality.
---

# ML Data and Evaluation

## Activate when

- Any task touches datasets or produces, compares, or interprets recognition quality. Rules: `QR-01`–`QR-05`, `QR-11`, `QR-13`. Every computation below runs on Kaggle through `evaluation/kaggle_run.py`.

## Admission

1. Search public catalogues (Hugging Face, ACL Anthology, original repositories) by public names; pin URL and SHA-256.
2. Licence must also allow shipping weights trained on the data: NC and ND exclude training; SA corpora stay test or development only.
3. `QR-02` also excludes machine-translated, auto-labeled (silver), and model-corrected annotation. Mixed corpus: only a metadata-separable human part.
4. Assign roles before results: keep official splits; otherwise role `split` (70/15/15, grouped near duplicates). Mark earlier models in `contaminated_for`. Respect `sample_budget`.

## Audit and exploration

5. `data_audit.py`: integrity and leakage for every part; exploration for learning parts only. Never read test texts, labels, or errors to design anything.
6. Check `text[start:end]` against gold, padded, empty, nested, and line-crossing spans; NFC, homoglyphs (Kazakh `і`/Latin `i`), invisible and no-break characters; duplicates and conflicting labels; seen versus unseen mentions; lengths needing windows.
7. Map every corpus label to a PrivacyGuard category and write the mapping into the register; a corpus whose definition differs narrows the claim.
8. Each preparation step cites an audit count; never lowercase, strip punctuation, normalize names, or drop hard samples or minority classes. Fit nothing on test or development data. Correct gold only through a versioned patch fixed before measurement.

## Measurement

9. Freeze commit, rules, model digest, threshold, and policy version; fix `QR-07` criteria before the first test run; run the test once.
10. Fully protected rate is the privacy metric. Report exact and overlap, per dataset, language, and category, with Wilson intervals; system difference: paired bootstrap over samples.
11. Baseline: rules-only and the shipped configuration on the same parts and host, one changed component.
12. Error analysis on development parts only: miss, boundary, type, annotation, offset, integration, domain, seen versus unseen. Prioritize misses before false masks.
13. Looking at test errors to change anything ends `held_out`: re-role `reported_before` and disclose.

## Critical failure modes

- Random sentence split; best-of-N runs; tuning on a test part.
- Macro average hiding a failing language.

Sources: Gebru et al., Datasheets for Datasets, CACM 2021; Northcutt et al., NeurIPS 2021; Gorman & Bedrick, ACL 2019; Søgaard et al., EACL 2021; Dror et al., ACL 2018; Kapoor & Narayanan, Patterns 2023 (leakage); NIST AI RMF 1.0 MEASURE.

---
name: ml-data-evaluation
description: Admit, audit, split, and measure real data for PrivacyGuard recognition quality, and analyze errors. Use when finding, adding, converting, splitting, or storing a dataset, checking annotation quality, leakage, or offsets, running evaluation/real_data.py, comparing detectors, interpreting precision, recall, F1, or fully protected rate, or reporting quality.
---

# ML Data and Evaluation

## Activate when

- Any task touches datasets or produces, compares, or interprets recognition quality.

## Admission (`QR-01`–`QR-04`)

1. Search public catalogues (Hugging Face, ACL Anthology, LDC, ELRA) by public names only.
2. Admit only natural text written outside the project, human-annotated with published guidelines, licence allowing the use (including shipped weights: check NC, ND, SA), pinned URL, SHA-256. Otherwise `excluded` with the reason.
3. Reject synthetic, template, generated, machine-translated, auto-labeled, or model-corrected annotation. Mixed corpus: only a metadata-separable human part.
4. Assign roles before results. Keep official splits; otherwise split by document hash, grouped by document and source.
5. Exclude and count 8-word shingle overlap with test splits and repository text, plus exact and normalized duplicates across partitions.
6. Caches outside the repository via `privacyguard.storage` (`SR-15`); the repository holds aggregate counts only.

## Data quality (counts per dataset, language, category)

7. `text[start:end]` equals the gold surface; no empty or padded spans; strict decoding; NFC/NFD, homoglyphs (Kazakh `і`/Latin `i`), zero-width and no-break characters counted, never silently fixed.
8. Audit nesting, label consistency, sampled completeness, and category-definition fit; state domain mismatch with product inputs.
9. Correct gold only through a versioned patch fixed before measurement. A set that cannot test a claim narrows the claim.

## Measurement

10. Freeze commit, rules, model digest, policy version; confirm the test split was unused since the last decision.
11. `evaluation/real_data.py` per dataset, language, category: precision, recall, F1, support, predictions, exact and overlap separately, fully protected rate (the privacy metric). Never pool. Small `n`: Wilson 95 %; system difference: paired bootstrap over documents.
12. Baseline: previous commit, same data and host, one changed component.
13. Analyze errors on `development` only: miss, boundary, type, annotation, offset, integration, domain; seen versus unseen mentions. Prioritize misses before false masks.
14. Looking at test errors to design a fix ends `held_out`: re-role `reported_before` and disclose.

## Critical failure modes

- Random sentence split; tuning or thresholds on test; best-of-N.
- Macro average hiding a failing language; omitted `NOT_EVALUATED`.

## Done when

Receipt with `QR-11` metadata in `docs/quality/`, quality report and STATE updated, published numbers untouched.

Sources: Gebru et al., Datasheets for Datasets, CACM 2021; Northcutt et al., NeurIPS 2021; Gorman & Bedrick, ACL 2019; Søgaard et al., EACL 2021; Dror et al., ACL 2018; Segura-Bedmar et al., SemEval-2013; NIST AI RMF 1.0 MEASURE.

---
name: ml-data-evaluation
description: Admit, audit, split, and measure real data for PrivacyGuard recognition quality, and analyze errors. Use when finding, adding, converting, splitting, or storing a dataset, checking annotation quality, leakage, or offsets, running evaluation/real_data.py, comparing detectors, interpreting precision, recall, F1, or fully protected rate, or reporting quality.
---

# ML Data and Evaluation

## Activate when

- Any task touches datasets or produces, compares, or interprets recognition quality. Rules: `QR-01`–`QR-05`, `QR-11`.

## Admission

1. Search public catalogues (Hugging Face, ACL Anthology, LDC, ELRA) by public names only.
2. Licence must also allow shipping weights trained on the data: check NC, ND, SA terms.
3. `QR-02` also excludes machine-translated, auto-labeled, and model-corrected annotation. Mixed corpus: only a metadata-separable human part.
4. Assign roles before results. Keep official splits; otherwise split by document hash, grouped by document and source.
5. Beyond shingle leakage, exclude and count exact and normalized duplicates across partitions.

## Data quality (counts per dataset, language, category)

6. `text[start:end]` equals the gold surface; no empty or padded spans; strict decoding; NFC/NFD, homoglyphs (Kazakh `і`/Latin `i`), zero-width and no-break characters counted, never silently fixed.
7. Audit nesting, label consistency, sampled completeness, and category-definition fit; state domain mismatch with product inputs.
8. Correct gold only through a versioned patch fixed before measurement. A set that cannot test a claim narrows the claim.

## Measurement

9. Freeze commit, rules, model digest, policy version; confirm the test split was unused since the last decision.
10. Fully protected rate is the privacy metric. Report exact and overlap separately. System difference: paired bootstrap over documents.
11. Baseline: previous commit, same data and host, one changed component.
12. Analyze errors on `development` only: miss, boundary, type, annotation, offset, integration, domain; seen versus unseen mentions. Prioritize misses before false masks.
13. Looking at test errors to design a fix ends `held_out`: re-role `reported_before` and disclose.

## Critical failure modes

- Random sentence split; best-of-N runs.
- Macro average hiding a failing language.

Sources: Gebru et al., Datasheets for Datasets, CACM 2021; Northcutt et al., NeurIPS 2021; Gorman & Bedrick, ACL 2019; Søgaard et al., EACL 2021; Dror et al., ACL 2018; Segura-Bedmar et al., SemEval-2013; NIST AI RMF 1.0 MEASURE.

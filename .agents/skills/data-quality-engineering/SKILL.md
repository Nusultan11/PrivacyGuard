---
name: data-quality-engineering
description: Audit annotation and data quality of PrivacyGuard training or evaluation sets. Use before training or measuring on a new or changed dataset, when error analysis suspects gold errors, when changing normalization or preprocessing, or when judging whether a dataset represents product documents in Kazakh, Russian, English, and mixed text.
---

# Data Quality Engineering

## Activate when

- A dataset is new or changed, gold errors are suspected, or preprocessing touches text or offsets.

## Checks (report counts per dataset, language, category)

1. Schema: `0 <= start < end <= len(text)`, span text equals the source surface form, label mapped, no empty or whitespace-padded spans.
2. Encoding: strict decoding; NFC versus NFD; Cyrillic and Latin homoglyphs (Kazakh `і` versus Latin `i`); no-break, zero-width, and soft-hyphen characters. Count them; never silently fix gold.
3. Overlap and nesting: count nested or crossing gold spans; resolve them as `PR-05` does.
4. Consistency: same surface form with different labels in similar context.
5. Completeness: manually review a random sample for unannotated persons and organizations; estimate annotation recall.
6. Definition fit: compare the guideline's category definition with the project category. Disclose mismatches (for example, locations versus postal addresses).
7. Duplicates: exact and near-duplicate texts within and across splits.
8. Representativeness: language, domain, length, and entity frequency versus product inputs (contracts, HR tables, statements). State the mismatch.
9. Preprocessing: every transformation keeps a source map (the `DetectionText` pattern); verify the round trip over the whole set.

## Decision criteria

- Classify each disagreement: guideline difference, genuine ambiguity, or annotator error.
- Correct gold only through a versioned, recorded patch fixed before any measurement. Never adjust it after seeing results.
- A set that cannot measure the claim is excluded or the claim is narrowed. Never compensate with model complexity.

## Critical failure modes

- Cleaning test gold to agree with model output.
- Aggregates that hide a weak category or language.
- Normalization that shifts offsets.

## Done when

An aggregate quality receipt (counts only, no text) exists and the limitations reach the quality report.

Sources: Northcutt et al., NeurIPS 2021; KazNERD guidelines and agreement (Yeshpanov et al., LREC 2022); Unicode UAX #15.

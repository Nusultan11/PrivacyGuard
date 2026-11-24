---
name: ml-evaluation-error-analysis
description: Measure PrivacyGuard recognition quality and analyze errors on admitted real data. Use when running evaluation/real_data.py, comparing detectors, rules, or models, reporting precision, recall, F1, or fully protected rate, setting thresholds, diagnosing false negatives or false positives, or writing quality claims for STATE, README, or the quality report.
---

# ML Evaluation and Error Analysis

## Activate when

- Any task produces, compares, or interprets recognition quality.

## Procedure

1. Freeze before measuring: commit, rules, model digest, policy version. Confirm the test split was not used since the last decision.
2. Measure with `evaluation/real_data.py` per dataset, language, and category (`QR-05`): precision, recall, F1, support, predictions, match rule, fully protected rate. Report exact span and overlap separately. Fully protected rate is the privacy metric; a gold span overlapped but not covered is a partial exposure.
3. Never pool across languages or categories. Empty denominator: `N/A`. Small `n`: Wilson 95% interval. Difference between systems: paired bootstrap over documents.
4. Baseline: previous commit in a detached worktree, same data, same host, one changed component.
5. Analyze errors on `development` only. Classify each sampled error: not found, boundary, type confusion, annotation defect, offset or preprocessing defect, integration (policy, overlap merge, language gate), domain mismatch. Split seen and unseen mentions.
6. Inspecting test examples to design a fix ends its `held_out` role. Re-role it `reported_before` and disclose.
7. Prioritize fixes by privacy impact (misses before false masks), frequency, then cost.
8. Set thresholds on `development`. Presidio scores are not probabilities; calibrate before reading them as such.
9. Run an ablation only when its result changes a decision.

## Critical failure modes

- E2 fixtures or synthetic text presented as quality (`QR-02`).
- Overlap results labeled exact; best-of-N runs; omitted `NOT_EVALUATED` categories.
- Macro averages hiding a failing language.

## Done when

Machine-readable receipt with `QR-11` metadata is committed in `docs/quality/`, the report and STATE are updated, published measurements stay unedited.

Sources: Segura-Bedmar et al., SemEval-2013 Task 9 (strict, exact, partial, type); Dror et al., ACL 2018; Gorman & Bedrick, ACL 2019; Søgaard et al., EACL 2021; Wilson 1927.

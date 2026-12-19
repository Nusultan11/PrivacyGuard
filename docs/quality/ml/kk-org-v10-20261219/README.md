# Kazakh ORGANIZATION out-of-fold error replay, 2026-12-19

**Decision. Keep V6f and detection.v34.** No arm reduced residual organizations without losing precision on at least two development cohorts. No arm was scored on the confirmation reserve. [Training](training.json), [development](development.json), [error taxonomy](errors.json) and [model register](../../../../evaluation/models.json).

## Method

The [driver](../../../../evaluation/kk_org_oof.py) and the [taxonomy](../../../../evaluation/kk_org_errors.py) run from the repository root with the [V8](../kk-org-v8-20261218/) workspace (corpus D), a V10 output path and a score cache. Corpus D passed fresh leakage and file verification.

- **Cross-fitting.** The first 16,000 complete, human-verified KazNERD training rows without unknown regions form two source-grouped folds (`real_data.partition`). Training rows near-duplicating the held fold are purged. Fold models start from `intfloat/multilingual-e5-small` at the pinned revision, not from V6f or C4, so every held prediction comes from weights that never saw its fold. One epoch produced no proposal at 0.70. Four epochs with labelled rows replayed three times produced 261 false positives on 244 lines, 110 boundary errors and 134 misses over all 16,000 rows. The private index of 452 error rows stays in research storage.
- **Supervision.** Hard negatives come only from complete human labels. Boundary hits never count as negatives. AI-consensus rows enter only as partial positives, so absent names never become `O`. `focus` masks every token outside the erroneous spans.
- **Arms.** `repair` continues C4 on a quarter of the rows plus negatives ×6 and positives ×2. `focus` continues V6f on error spans only. `transfer` adds 1,200 consensus positives to `repair` and starts from V6f. `cascade` adds `repair` proposals at ≥ 0.90 that overlap no V6f proposal. `guarded` additionally drops one-word proposals and proposals overlapping any 1.31.1 finding. `offline` reproduces `guarded` with the INT8 ONNX export.
- **Scoring.** The same 1.31.1 application replay as [V9](../kk-org-v9-20261219/): 10,980 E1 KazNERD validation lines and 2,779 filtered E1-AI lines that share KazNERD teachers with consensus training. No other protected category changed on any line.

## Results

Residual ORGANIZATION mentions and overlap precision.

| Arm | E1 KazNERD /737 | E1-AI all /328 | Official news /150 | Business acts /73 |
| --- | --- | --- | --- | --- |
| V6f | 104 / .8416 | 124 / .7097 | 44 / .8760 | 39 / .5909 |
| repair | 104 / .8398 | 116 / .6588 | 42 / .8029 | 36 / .4713 |
| transfer | 104 / .8318 | 108 / .3069 | 40 / .7793 | 33 / .1485 |
| focus | 93 / .8438 | 124 / .6728 | 45 / .8682 | 38 / .5195 |
| cascade | 98 / .8378 | 120 / .6957 | 41 / .8722 | 38 / .5556 |
| guarded | 100 / .8372 | 120 / .7000 | 41 / .8788 | 38 / .5634 |
| offline | 100 / .8372 | 120 / .7022 | 41 / .8788 | 38 / .5714 |

PERSON residuals stayed at 30/1,191 (E1) and 23/126 (E1-AI) for `focus`, `guarded` and `offline`. `repair` and `cascade` added one on each cohort. `transfer` added one on E1 and two on E1-AI.

Positive-only transfer from consensus collapses precision, so partial positives without trusted negatives are not usable at this weight. `focus` is the only arm that improves E1 on both residuals and precision (104 → 93, .8416 → .8438), but it adds an official-news residual and loses 3.7 points of E1-AI precision. `guarded` keeps official-news precision and saves three mentions. Its additions are 4 correct and 0 false on official news, 5 and 5 on KazNERD, and 1 and 9 on business acts. It would also double ORGANIZATION inference. A three-mention gain on 150 cannot pass QR-07 criterion 1 even before confirmation.

## Error mechanism

[errors.json](errors.json) classifies V6f application errors. The kinds overlap.

- **False positives.** On KazNERD, 31 of 121 are one word and 12 are Latin-only. Most of the rest end in generic organization heads such as department, centre, company, university or government. These heads are unlabelled in KazNERD, often because the mention is generic or a facility. On E1-AI, 19 of 26 maslikhat predictions are false. The most frequent final word is the maslikhat head. Other false positives name districts, okrugs, lakes and taxes. Business acts contribute 27 of 90.
- **Misses.** On E1-AI, 52 of 94 complete misses are one word and 27 begin with an abbreviation. Twelve are quoted names. On KazNERD, 35 of 91 are one word and 35 have three or more words. Partial cover concentrates on names of four or more words (22 of 30 on E1-AI).
- **Domains.** Business acts (39 residual, 27 FP) and other administrative text (14 of 17 residual) remain the weakest strata. Their training data is AI consensus without trusted negatives. Administrative strata have only 5–17 gold each.
- **Forgetting.** Continuing C4 or V6f did not remove PERSON or other-category capability on these cohorts. Coverage gains on one cohort repeatedly cost precision on another, which is the observed trade-off.

## Confirmation reserve and calibration

The `v10-reserve` inventory holds 20 gov.kz official-news documents (31,282 characters). The sample scan provisionally keeps 19. It is unannotated and no model has scored it. Keep it out of learning, mining and selection.

A blind agent calibration on 120 KazNERD validation lines found 3 gold organizations, with overlap F1 0.50 (Wilson recall 0.21–0.94). This cannot calibrate R2 organization annotation. Organization calibration needs a sample selected by gold organization density.

Baseline checks on unchanged 1.31.1 source: full suite 1,060 passed. Fresh scratch install with `tests/test_product.py`: 87 passed and 1 skipped (`PRIVACYGUARD_TEST_IMAGE`), plus the Docker sandbox test passed. These checks do not cover any candidate. No export was packaged, installed or released.

## Next resource

Precision is limited by unlabelled generic heads, place names and maslikhat mentions. Recall is limited by single-word and abbreviated names. Neither can be learned from KazNERD-only negatives or teacher positives. The next study needs complete E1-AI or human labels for business and administrative text, including trusted negatives for generic heads. It also needs an organization-dense R2 calibration before annotating the reserve.

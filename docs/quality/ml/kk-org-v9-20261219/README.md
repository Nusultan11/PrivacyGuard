# Kazakh ORGANIZATION error-driven fusion, 2026-12-19

**Decision. Keep V6f and detection.v34.** No arm retained C4 coverage with baseline precision on official news. No independent qualification. [Development receipt](development.json) and [model register](../../../../evaluation/models.json).

## Evidence and method

Run from the repository root with the V8 research workspace (corpus-d and local exports), the configured private storage root and a fresh output path. The [driver](../../../../evaluation/kk_org_fusion.py) records the measured source hash (Windows CRLF in this run), runtime, corpus provenance, input digests and parameters. This run staged the same extraction, application baseline and replay in separate processes with temporary local arrays. The reported Git dirty flag covers src. Research code was uncommitted.

~~~powershell
$env:PYTHONPATH="src;evaluation"
.venv\Scripts\python.exe evaluation/kk_org_fusion.py $v8 $out $storage
~~~

- Pinned [V8](../kk-org-v8-20261218/) corpus D passed fresh leakage and file verification. Use only the first 16,000 complete, human-verified KazNERD training rows without unknown regions. No AI negatives or confirmation mining. V6f, C4 and C4r1 are frozen registered ONNX encoders at 0.70. Their prior exposures, including the V8 teacher and C4 test exposure, carry forward. No updates to encoder weights.
- E1 development uses 10,980 prepared validation lines (737 organizations), a different denominator from the full V8 evaluation. E1-AI development shares KazNERD teachers with consensus training. Rejoin 3,773 prepared lines to the digest-checked release by exact segment line. Exclude 994 with uncertain segments or ambiguous/missing domain attribution. Treat the remaining 2,779 lines as correlated diagnostics. These are filtered samples. The teacher can omit valid organizations.
- Score one line per text document with the 1.31.1 mixed-language financial profile, packaged PERSON and multilingual ORGANIZATION models. Replay changed Kazakh proposals through Presidio and policy, reuse identical inputs. Raw scores precede policy. Application metrics use same-category overlap and full containment, with any-category coverage separate. Document leakage is the share of gold-bearing lines with residual mentions. Wilson intervals are marginal, without source-cluster adjustment. No file extraction, restoration, full-document repeat or installed parity claims.
- Exact features exclude lexical identity. Joint logistic regression uses exact positives and nonoverlaps, skipping partial hits. Additive fits only proposals disjoint from V6f. Boundary learns exact versus inexact among overlapping gold proposals and permits only non-bridging expansions. Coefficient digests use little-endian float64. The pilot used a question mark in place of the opening guillemet and was superseded. Endings learns high-precision final words and six-character suffixes (support at least five, frequency at least 90%) from complete training lines. Its 33 keys stay out of Git. The digest covers sorted JSON keys.

## Results

Each entry gives residual ORGANIZATION mentions and overlap precision. The receipt also reports exact and overlap P/R/F1, false positives per 1,000 words, Wilson intervals, PERSON, leakage and per-domain metrics.

| Method | E1 television /737 | E1-AI mixed domains /328 | Official subset /150 |
| --- | --- | --- | --- |
| V6f | 104 / .8416 | 124 / .7097 | 44 / .8760 |
| C4 | 101 / .8295 | 114 / .6589 | 39 / .7917 |
| C4r1 | 102 / .8159 | 118 / .6706 | 40 / .8169 |
| Joint | 91 / .8168 | 116 / .6532 | 41 / .7917 |
| Additive | 83 / .8082 | 115 / .6085 | 40 / .8138 |
| Boundary | 101 / .8416 | 123 / .7083 | 44 / .8760 |

Endings changed three E1 lines and one E1-AI line with no coverage gain. Boundary reduced E1 partial misses from 13 to 10 and left 91 complete misses. Full protection rose from 85.89% (95% CI 83.19–88.22%) to 86.30% (83.62–88.59%). Exact F1 rose from .7502 to .7515. Official exact F1 fell from .4588 to .4516. No reliable gain established. C4, C4r1, joint and additive each added one PERSON residual on each development cohort versus 30/1,191 and 23/126. Other protected categories had no changed lines.

## Error mechanism

The three bits in the error counts denote full raw coverage by V6f, C4 and C4r1 in order. Of 83 E1 names missed or cut by all three, 80 had no exact case-folded match in the mining subset, 33 had at least three words and eight had hyphens. These are overlapping indicators. Hyphens do not establish grammatical case. V6f alone covered eight, while both C4 seeds alone covered 15. This local loss is evidence of regression, insufficient to establish catastrophic forgetting.

The additive fit found only four hard negatives against 35 positives on rows already familiar to the encoders. Of 30 extra unmatched C4 predictions on E1, 22 recurred across seeds. The corresponding AI figures were 86 of 109. A second seed cannot reliably arbitrate these disagreements. C4 cut encyclopedia residuals from 17 to 14 of 54 with higher precision, but business-subject acts went from 39 to 37 of 73 at .5909 to .4824 precision. Official FP density rose from 1.00 to 1.87. Administrative strata have only 5–17 gold each. Actual contracts, correspondence and independent mixed-language quality remain NOT_EVALUATED.

The next learning resource needs out-of-fold encoder errors on complete labels from publishers reserved for learning. The 23 consumed V8 news documents and all protected parts remain excluded. No QR-07 promotion, standalone export, installed verification or new release.

## Independent intake

The [new gov.kz scan](intake.json) checked 1,550 RSS items, including 54 IDs absent from the previous collection. Only five new IDs carried the Kazakh authoring tag. The full collection yielded 52 eligible pool documents across seven groups, all assigned to development. No confirmation group survived. The scan included the quarantined legal source up to its last readable record. Pool membership is provisional and does not establish release admission.

During this study the development preparation path was found to drop AI uncertainty labels before the incomplete-line check. The corrected preparation keeps those lines in the development leakage indexes while excluding them from scoring. Corpus D was preserved. The separate digest-checked source join above is required for its AI slice.

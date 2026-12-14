# Routing study and installed cost

## Decision

**Reject consolidation under QR-07 criteria 2 and 3.** Keep v5c for PERSON on
all text, v6 for additional PERSON evidence on Kazakh-letter segments, and the
separate ner-kk and ner-org organization encoders. All four pinned directories
remain installed. Quantization and tokenizer settings are unchanged.

[The development plan](plan.json) was amended after seeing the first development
results to isolate Kazakh reuse. [Selection](selection.json) contains ten complete
comparisons, a stopped precision failure and an incomplete out-of-memory run.
The executed grid was incomplete. The result is the only passing measured arm,
without a claim of optimality. Cyrillic-only v3 failed the FactRuEval PERSON
overlap F1 limit (94.99% to 94.47%) at both thresholds. The other broad substitutions
lost protection or precision in English or multilingual development data.

On KazNERD development, using the Kazakh PERSON encoder for organizations at 0.70
raised full coverage from 83.53% to 85.90%, with lower precision (86.70% to
85.60%). Gating the arm on news alone missed the following legal failure.

## Paired confirmation

Both arms ran from clean 9dd549d with v19 rules to isolate the routing change.
Use `python evaluation/real_data.py --ner packaged --lineup-threshold 0.7 --split
test --pipeline document --language-mode mixed --per-sample --output OUT`
with `--ner-lineup shipped` and then
`--ner-lineup '{"kazakh":"kk-person","cyrillic":"ner-org","latin":"ner-org"}'`.
Repeat with `--split reference`. Use `python evaluation/paired_bootstrap.py
BASE SELECTED --output PAIRED` before dropping per-sample arrays. The paired
check validates dataset and scored-position hashes, document counts, evidence
and pipeline. The 2,000 resamples use seed zero. No threshold or route was
selected on confirmation data. Counts below show baseline → substitution.

| Part | ORG overlap P/R/F1 (%) | ORG exact F1 (%) | ORG residual | Documents clear across measured categories | False positives / 1k words | Excess characters (%) |
| --- | --- | --- | --- | --- | --- | --- |
| KazNERD test, E1, 682 ORG | 89.10/87.98/88.54 → 86.58/89.59/88.06 | 77.00 → 77.55 | 101 → 83 | 1289 → 1307 of 1417 | 0.898 → 1.109 | 0.25 → 0.24 |
| KazNERD reported partition, E1, 696 ORG | 88.87/89.80/89.33 → 88.45/93.39/90.85 | 76.39 → 78.35 | 94 → 60 | 1396 → 1426 of 1504 | 0.974 → 1.032 | 0.28 → 0.30 |
| Kazakh legal reserve, correlated E1-AI, 41 ORG | 50.00/58.54/53.93 → 26.12/97.56/41.21 | 12.90 → 2.29 | 19 → 2 | 3 → 6 of 9 | 19.313 → 58.476 | 8.93 → 72.72 |

The [paired test](confirm/test-paired.json) estimates a +0.58 to +4.84 percentage
point interval for the full-coverage difference on KazNERD test. Its precision
difference interval is −4.55 to −0.48 points. PERSON remained at 31 residual
mentions out of 1,032. The legal sample is small and shares teachers. Its precision
difference interval is −45.20 to −3.00 points. Organization predictions rose from
52 to 134. Full protection can reward a prediction that covers much of a paragraph.
An extra 73 false positives across nine acts is unacceptable for a review tool.
The Russian AI part dated 20261209 had one fewer false positive, unchanged residual
counts. The other 17 test parts had identical metrics and document outcomes.

The planned fresh Russian organization check cannot be counted as independent.
The lineage and prior scoring history apply even when the category changes.
The Russian and Kazakh AI cohorts and MAPA are already reported. Training and
development exposure and the exclusions recorded in each result take precedence
over a split name. These comparisons do not qualify an external route.

The [paired reference](confirm/reference-paired.json) corroborates the concern.
On 24 eligible Kazakh acts (R2, self-verified), fully protected organizations
increased from 128 to 168 of 183, yet overlap precision fell from 99.33% to
46.54% and exact F1 from 70.48% to 8.94%. Excess character rate increased
from 0.40% to 66.97%, with 1 → 201 false positives. PERSON overlap recall
fell from 81.48% to 75.93%. On the Russian reference, measured metrics did
not change. R2 is a diagnostic, not an independent human annotation.

This is a domain mismatch between the Kazakh news development set and the
learner's partial legal supervision. The training objective gave priority to
PERSON. No complete untouched Kazakh legal development set supports calibrating
the other head for this use. The repeated legal evidence stays out of tuning.

## Preprocessing

[Isolated map sharing](maps.json) left 30,424 full E2 snapshots byte-identical.
Installed median analysis on mixed prose moved from 14.77 to 14.71 seconds,
and on Kazakh CSV from 11.82 to 11.70. These differences are too small for
a speed claim. The map is now built once per distinct original within a part.
The lower-cost three-model build never passed the quality conditions.

## Installed four-encoder release

[Scale runs](scale.json) compare the original 1.17.0 install with the four-encoder
1.18.0 source later committed as 70a4d3d. The candidate was installed from
the 9dd549d working tree. All installed application files matched the final
sources. The [1.16.1 fixtures](../../load-1.16.1-scale.json) matched by SHA-256.
Median analysis, CPU seconds and peak MiB use three interleaved runs per build.

| Workload | Analysis s | Process CPU s | Peak MiB |
| --- | ---: | ---: | ---: |
| CSV, 28,000 rows | 135.27 → 136.55 | 911.1 → 911.0 | 1302 → 1304 |
| Kazakh CSV, 28,000 rows | 149.84 → 151.43 | 1041.5 → 1044.0 | 1375 → 1375 |
| Mixed text, 3,000 paragraphs | 306.42 → 304.83 | 2446.4 → 2430.6 | 1506 → 1520 |
| XLSX, 4,096 rows with formulas | 71.33 → 63.90 | 500.2 → 445.8 | 928 → 927 |

All 24 runs used AppContainer, completed and restored exactly. Decision hashes
matched within and across builds for each workload. The largest median time
ratio was 1.011. Peak RSS medians grew by at most 14 MiB. The slowest model
load in 1.18.0 was 1.42 s. Installation grew by 4,576 bytes excluding bytecode.
The QR-07 resource budget holds. No general speed claim follows from XLSX.

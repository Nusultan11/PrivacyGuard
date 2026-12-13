# Kazakh PERSON expansion

## Baseline and decision

The [v5c reference receipt](../person-v5-20261209/v5c-test/v5c-r070-ref.json) measures 52 eligible PERSON mentions in 23 acts with names. The older 54-mention diagnostic is a different denominator. At 0.70, the reference has 38 predictions, 27 exact matches and 31 fully protected mentions. Of the 21 residual mentions, 10 are partial and 11 missed. Eight of 23 acts have no residual name. Only one has no residual across both categories. This is R2, unsuitable for threshold selection.

Preserve the production baseline, D-42 execution path and all thresholds. Use development data alone for candidate selection. Require a paired document-path gain in full protection and exact boundaries, report false positives, overprotection and unseen surfaces, and check multilingual and organization regressions under QR-07. Compare the same document groups, including negative documents, with the production lineup at integration time.

## Training audit

[Private Kaggle CPU version 1](audit3/kaggle-receipt.json) verified the v2 release and source hashes against the reproduced selection. The [inventory](audit3/inventory.json) covers all 69 training acts, 1,975 segments and 230 PERSON annotations. A heuristic found 181 initial-like sequences, of which 125 were contained in one PERSON span, 17 overlapped partially and 39 were absent. Of five patronymic signals, one was absent. Of 16 glued signals, five were covered, seven partial and four absent. Of four all-uppercase signals, one was covered. Flags affected 34 acts. These sets overlap. The patterns can also match abbreviations and common nouns. They measure review workload, not precision, recall or confirmed omissions.

The [first submission](audit/kaggle-receipt.json) lost the output argument to PowerShell splatting. The [second](audit2/kaggle-receipt.json) passed Segment objects to a string matcher. Both failed. Quote `'@OUT'` in PowerShell and read `Segment.text`.

The expansion uses the existing licensed training selection and excludes all previous 40, 50 and 120 selected acts, including withdrawals and incomplete rows. It skips acts repeating more than half their distinct normalized lines. The frozen pool contains 681 acts, 16,769 segments and 2,027 heuristic matches. It has no evaluation role. No new split of this already exposed learning source is eligible. The consensus workflow uses three pinned KazNERD encoders, the unglued input view, document-local linking and uncertain regions for unresolved votes and uncovered name signals. Disputed boundaries suppress conflicting spans. Incomplete documents are withheld. Calibration uses the original KazNERD development gate, with no access to the official test split.

## Evaluation isolation

The [original extension](../fresh-eval-20261204/kk-select/selection.json) contains 16 akimat resolutions, 11 departmental orders and 16 maslikhat decisions. All 43 tier B acts were reproduced separately. The reserve shares the upstream publication with training but its records are excluded from the learning parser. This alone does not establish text independence. Require a new register-wide contamination scan, including both languages of the parallel legal corpus, before admission. The reserve workflow shares the three encoders with training and uses Qwen and Phi for adjudication and verification. Any admitted evidence would be correlated E1-AI. No reserve label may be used for model selection.

The [Kazakhstan Legal Corpus](https://huggingface.co/datasets/kurumikz/kazakhstan_legal_corpus) is already represented by `kz-legal-corpus-kk` and `kz-legal-corpus-ru`. It does not supply a fresh source by renaming the dataset. [KazNERD](https://aclanthology.org/2022.lrec-1.44/) remains the news calibration benchmark. Business correspondence and independent cross-domain performance remain NOT_EVALUATED.

[QazCorpus](https://qazcorpus.kz/_oqu-ishorpus/header/jalpyMalimeten.php) describes business-style material, but no pinned release with verified training rights was established. [MDBKD](https://huggingface.co/datasets/kz-transformers/multidomain-kazakh-dataset) mixes crawled content, news and books without verified document-level rights for this use. [SIST](https://huggingface.co/datasets/Arailym-tleubayeva/sist-kazakh-corpus) covers scientific articles. None was added as formal correspondence.

## Frozen extension results

The [GPU calibration](reserve/calibrate/report.json) on 1,600 KazNERD development sentences had two incomplete packs out of 160. PERSON exact P/R/F1 was 94.12/96.70/95.39% and overlap P/R/F1 was 97.86/98.90/98.38% on 182 mentions. The [initial release](reserve/kk-reserve/report.json) retained 29 complete acts, 75 segments, 39 PERSON and 245 ORGANIZATION annotations. The first [full scan](scan-initial/scan-audit.json) excluded 16 acts and reduced prior R2 eligibility from 23 to 14. Reject this version. Its private bytes remain at `datasets/processed/kk-reserve/private/kk-reserve-eval.jsonl`.

[Selection](filter/selection.json) ran `kk_person_disjoint.py` in source order. It rejected any insertion that added a document-level conflict with existing Kazakh document releases. No production detector was run. Fifteen acts remained (44 segments, 25 PERSON and 71 ORGANIZATION annotations). No departmental orders survived. The [second full scan](scan/scan-audit.json) left **9 of 15** eligible, retained 23 of 24 old R2 acts and preserved every previous eligible count. All nine retained acts share permissible boilerplate. The mention counts describe the full release, not eligible scoring support. The first paired test below consumed this reserve. The registered partition remains frozen for reproducibility. Treat subsequent measurements as reported before. The 15-act release is stored privately at `datasets/processed/kkp6-reserve-20261212/disjoint.jsonl`.


## Training release and exclusions

The private Kaggle [vote](vote/report.json) used XLM-R large and the morph-BPE and unigram KazNERD BERT models. On the human news development reference, [calibration](vote/calibration.json) yielded exact PERSON P/R/F1 of 95.70/97.80/96.74% and overlap 97.85/98.90/98.37%. This does not measure legal completeness. The [review](vote/review.json) counted 1,636 annotations with 1,066 distinct case-folded surfaces (873 singletons), 1,234 initial forms, 260 uppercase, 346 glued and 81 Latin. Shapes can overlap. The 901 uncovered initial signals, 36 patronymic and 124 glued signals are potential omissions. These cues cannot establish positives. Unknown regions (11,336) and unlabeled tokens supply no negative supervision. Only complete replay provides negatives. Map unknown intervals through the same Unicode offset transform as positive spans.

The [unfiltered scan](scan-unfiltered/scan-audit.json) reduced support on KazNERD and both legal cohorts (17 R2, 7 reserve). Preserve this rejected input privately at `datasets/processed/kkp6-training-20261212/kk-training.jsonl`. [Whole-act filtering](trim/selection.json) removed 23 protected/development conflicts and 53 further conflicts. The resulting `kk-legal-person-ai-v3` has 605 acts, 15,294 segments, 1,432 PERSON and 7,931 ORGANIZATION mentions. This is partial auxiliary supervision. The 69 complete v2 acts remain separate. These acts come from an existing training partition, so resplitting them cannot create an independent test.

The [final register scan](scan-final/scan-audit.json) retained 9 reserve acts and 24 R2 acts. Boilerplate document frequencies depend on the learning collection. Recompute both sides on identical eligible positions. The earlier 52-name baseline is inapplicable to the 54-name comparison. The [final preparation](prep/prepare-receipt.json) uses ru-ai-complete-v2 without mixing versions of that release. After filtering and span resolution, the [auxiliary input](expanded/ablation.json) contains 4,334 segments with 1,295 PERSON and 7,113 ORGANIZATION mentions.

## Controlled continuation and application test

Private Kaggle CPU runs continued v5c seed 0 for one epoch at 8e-6, batch 32, unglue-v1 and fixed 0.70 threshold. [Replay alone](control/train.json) versus [replay plus auxiliary data](expanded/train.json) at weight 0.35 scored 0.8473 versus 0.8461 on the multilingual development objective. On 1,191 KazNERD development names overlap P/R/F1 changed from 98.64/97.15/97.88% to 97.89/97.48/97.69%, full protection from 96.98% to 97.31%. This single-seed ablation does not establish a learning curve or a reliable optimum. [Export](expanded/export.json) agreed on 34,084/34,215 lines, with [identical prefetch routes](expanded/parity.json).

[Reference](replacement/reference-paired.json) and [test](replacement/test-paired.json) compare the complete document pipeline with both shipped organization routes enabled. Each cell gives v5c followed by replacement. Full protection includes coverage by other categories.

| Measure | Legal R2 | Legal E1-AI | KazNERD E1 reported before |
| --- | --- | --- | --- |
| PERSON support | 54 | 15 | 1,032 |
| Overlap precision (%) | 100 → 100 | 55.56 → 57.89 | 98.24 → 98.81 |
| Overlap recall (%) | 74.07 → 68.52 | 66.67 → 73.33 | 97.38 → 97.09 |
| Exact F1 (%) | 59.57 → 68.13 | 54.55 → 52.94 | 94.12 → 94.03 |
| Fully protected names | 32 → 43 | 11 → 13 | 998 → 995 |
| Documents without residual PERSON | 8 → 14 of 24 | 3 → 5 of 6 | 96.41 → 96.06% |
| Documents without any residual | 1 → 2 of 24 | 2 → 3 of 9 | 1,286 → 1,283 |
| All-category false positives | 1 → 1 | 34 → 34 | 92 → 86 |
| Excess masked characters (%) | 0.32 → 0.40 | 8.89 → 8.92 | 0.25 → 0.25 |

Paired 95% intervals for the change in full PERSON protection are +6.00 to +35.19 percentage points on R2 and −18.18 to +41.67 on E1-AI. R2 partial leaks fell from 11 to zero, but 11 misses remained and other-category coverage rose from three to six. Among unseen normalized surfaces, R2 protection rose from 21 to 23 of 24 while exact recall fell from 19 to 15 of 24. Reserve protection rose from five to six of six. Inflection can create unseen surfaces. Shared teachers, boilerplate, tiny support and the shared upstream source limit inference. Human legal evaluation and formal business correspondence remain NOT_EVALUATED.

Reject replacement under QR-07. PERSON overlap recall dropped on FactRuEval (90.36% to 83.84%), MAPA (75.41% to 63.93%) and UNER Russian PUD (89.83% to 84.50%). KazNERD also gained three residual mentions. No test-based threshold adjustment is admissible.

## Additional Kazakh route

Keep all three shipped encoders and add the same export on the Kazakh route at 0.70. The development screen in `kk_person_pair.py` withholds test and reference scoring if KazNERD validation overlap precision loses more than 0.5 percentage points or full protection declines. The route follows the failed multilingual replacement. Repeated protected results cannot serve as independent confirmation.

### Local resource comparison

[24 E4 runs](load/) on the [1.16.1 workstation and fixtures](../../load-1.16.1-scale.json), AppContainer, fresh processes, one document each. Use the same four workload arguments with the scratch runtime on PYTHONPATH and PRIVACYGUARD_RUNTIME, alternating base/add, add/base, base/add. Add `--candidate DIR --beside-packaged --add-kazakh-person e1ab29bc575abafda84e79fdb7392d4198f630e6e29159819f71ad6ce325cb09 --labels '{"PERSON":"PERSON"}' --threshold 0.70` to evaluation/load_app.py. The external candidate has its own tokenizer and executor. D-42 resources for the installed models are unchanged. These measurements precede packaging. The additional directory occupies 106,331,144 bytes. Every fixture digest matched, all runs completed and restoration matched. Maximum measured load was 2.59 s.

| Fixture | Median analysis s | Process CPU s | Peak RSS MiB | Model load s |
| --- | --- | --- | --- | --- |
| CSV 28,000 rows | 117.93 → 119.71 | 796.1 → 804.5 | 1207 → 1426 | 1.15 → 1.86 |
| Kazakh CSV 28,000 rows | 127.07 → 153.64 | 827.0 → 1269.4 | 1249 → 1477 | 1.24 → 2.14 |
| Mixed prose 3,000 paragraphs | 217.94 → 311.38 | 1718.6 → 3067.2 | 1319 → 1610 | 1.39 → 2.19 |
| XLSX 4,096 rows with formulas | 58.80 → 58.72 | 407.5 → 409.1 | 828 → 1048 | 1.45 → 2.48 |

### Qualification of the combined configuration

[Version 1](additive/kaggle-receipt.json) completed with the expected archive, command and zero exit status. The [development screen](additive/development-paired.json) passed. KazNERD overlap precision changed from 98.22% to 97.93% and full protection from 97.86% to 98.15%. The same four runtime digests, PERSON threshold, character scope and category mapping apply in 1.17.0. All 31 paired parts (8 development, 2 reference, 21 test) use matching scored positions. Every non-Kazakh part retained its category and document metrics.

| PERSON, baseline → combined | [Legal R2](additive/reference-paired.json) | [Legal E1-AI, repeated](additive/test-paired.json) | KazNERD E1 reported before |
| --- | --- | --- | --- |
| Gold / predictions | 54 / 40 → 44 | 15 / 18 → 22 | 1,032 / 1,025 → 1,026 |
| Overlap precision (%) | 100 → 100 | 55.56 → 54.55 | 98.24 → 98.05 |
| Overlap recall (%) | 74.07 → 81.48 | 66.67 → 80.00 | 97.38 → 97.67 |
| Overlap F1 (%) | 85.11 → 89.80 | 60.61 → 64.86 | 97.81 → 97.86 |
| Exact recall (%) | 51.85 → 59.26 | 60 → 66.67 | 93.80 → 93.51 |
| Exact F1 (%) | 59.57 → 65.31 | 54.55 → 54.05 | 94.12 → 93.78 |
| Fully protected names | 32 → 44 | 11 → 14 | 998 → 1,001 |
| Documents without residual PERSON | 8 → 14 of 24 | 3 → 5 of 6 | 96.41 → 96.76% |
| Documents without any residual | 1 → 2 of 24 | 2 → 3 of 9 | 1,286 → 1,289 |
| All-category false positives | 1 → 1 | 34 → 36 | 92 → 94 |
| Excess masked characters (%) | 0.32 → 0.40 | 8.89 → 8.93 | 0.25 → 0.25 |

The paired 95% interval for full protection gain is +8.33 to +36.24 points on R2 and 0 to +42.86 on E1-AI (2,000 resamples). R2 retains six partial and four missed names. Six are covered by another category. Full protection on unseen surfaces rose from 21 to 23 of 24 and five to six of six respectively. Unseen R2 exact recall fell from 19 to 15 of 24. The second sample has ten unmatched predictions versus eight previously. Neither set establishes independent business performance.

The organization encoders are unchanged. Merged boundaries lower R2 ORGANIZATION exact F1 from 72.29% to 70.48% on 183 mentions and news overlap F1 from 88.62% to 88.54% on 682 mentions. Full organization protection and zero-leakage document rates hold on both. Accept this cost for the reduction in residual names and documents, including on human-labeled news. The two small legal cohorts provide supporting evidence only. Reports are for local review and protection. External dispatch remains blocked.

Reproduce the historical comparison against the three-model source archived by the Kaggle job. Running the additive experiment against an already upgraded package would include the candidate twice. The packaged four-model configuration is now the baseline for subsequent work.

### Installed gate

Both builds used `installer/install.ps1 -NoShortcuts -NoLaunch`, AppContainer and the same per-build runtime and site-packages environment as the [previous scale runs](../../load-1.16.1-scale.json). [24 installed runs](installed/) use the same fixtures, host, process isolation, order and three repetitions per arm as above, without candidate switches. Here base is installed 1.16.1 and add is installed 1.17.0. All fixture hashes match the scale baseline, every restoration matched and all decision hashes match the corresponding pre-packaging arm. Single document per run. Sizes 682.48 and 784.07 MiB. Maximum load 2.55 s, maximum median RSS increase 184 MiB, maximum analysis ratio 1.40. QR-07 resource gate passes. Mixed prose costs an extra 84.86 seconds.

| Fixture | Median analysis s | Process CPU s | Peak RSS MiB | Model load s |
| --- | --- | --- | --- | --- |
| CSV 28,000 rows | 116.38 → 117.39 | 795.7 → 801.8 | 1207 → 1303 | 1.17 → 1.41 |
| Kazakh CSV 28,000 rows | 125.41 → 145.64 | 828.8 → 1022.6 | 1246 → 1374 | 1.27 → 1.56 |
| Mixed prose 3,000 paragraphs | 212.96 → 297.82 | 1679.4 → 2378.7 | 1340 → 1524 | 1.35 → 1.62 |
| XLSX 4,096 rows with formulas | 58.79 → 58.78 | 407.9 → 408.1 | 829 → 926 | 1.45 → 1.69 |

The same frozen E2 corpus run through `detection_snapshot.py --rules-only` against both installed libraries produced 30,136 identical results (SHA-256 `c0ed27be615c4729b5c80e93c4ce2801ded85e10151ba7c3c6f68b54379fcc11`). Statistical evidence changes by design. The installed Edge flow used an isolated test home and an in-memory clipboard substitute.

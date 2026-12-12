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

[Selection](filter/selection.json) ran `kk_person_disjoint.py` in source order. It rejected any insertion that added a document-level conflict with existing Kazakh document releases. No production detector was run. Fifteen acts remained (44 segments, 25 PERSON and 71 ORGANIZATION annotations). No departmental orders survived. The [second full scan](scan/scan-audit.json) left **9 of 15** eligible, retained 23 of 24 old R2 acts and preserved every previous eligible count. All nine retained acts share permissible boilerplate. The mention counts describe the full release, not eligible scoring support. The frozen subset has not been scored. The 15-act release is stored privately at `datasets/processed/kkp6-reserve-20261212/disjoint.jsonl`.

# V31 · Independent Original-File ML Qualification Readiness & Unified Multilingual Model Evaluation (1.41.0)

**Decision: Retain V20 (`detection.v40`, 4 statistical encoders).** Independent human original-file confirmation (`QR-07` criterion 7) remains **`NOT_EVALUATED`** because mandatory external prerequisites (independent human double-reviewers + third adjudicator + human custodian approval, rights-cleared post-cutoff original binary corpus at required statistical power, pretraining clearance, and clean candidate recipe packaging) are unavailable. External dispatch remains **`BLOCK`**. No sealed evaluation claims were consumed, and `v21-human-reserve-20261226` remains untouched and blind.

## 1. Frozen Unified Candidate & Provenance Verification

Using authorized V30 development evidence ([V30 README](../v30-20261230/README.md), [export.json](../v30-20261230/export.json)) and fresh installed `1.41.0` `QR-10` load measurements ([load.json](load.json)), V31 freezes the strongest defensible unified candidate prior to any independent confirmation access:

- **Frozen primary candidate:** `xlmr-base-l12-span-v30-partial-pruned-fp16-20261230` (`xlmr-12l-v30-partial`, `pruned_int8_fp16`, SHA-256 `0b808059cdb86255fd5a5d4064aa40c94f33f33a68763f53e12ef943e804d105`, 279.05 MB).
- **Operational scope:** unified `PERSON` + `ORGANIZATION` across `kk`, `ru`, `en`, and `mixed` text (thresholds `[0.25, 0.25, 0.25]`, temperature `1.75`), replacing all four shipped encoders (`ner-person`, `ner-kk-person`, `ner-kk`, `ner-org`; 622.32 MB total) while preserving every deterministic rule and checksum validator (`SR-17`).
- **Provenance & Drive recovery:** Recovered by SHA-256 from private Google Drive via `evaluation/research_store.py recover` (`evaluation/research_models.json`, 9 pinned releases), verified offline with `provenance.require_parent_integrity(..., allow_research=False)` and `provenance.assess` (`deployable: true`, `ancestry_status: "unverifiable_external_pretraining"`, 29 licence/attribution obligations). `evaluation/provenance.py check` passed (`PASS`).
- **Deterministic-rule preservation:** `evaluation/detection_snapshot.py --rules-only` produced 39,156 cases (SHA-256 `9de279fb09f1afa1d9030207592d0cd9584d7266ecefca7c738e179541c0bcf2`).
- **Frontier runner-up (not selected as primary):** `e5-small-l12-span-v30-xlmrkd-pruned-fp16-20261230` (`fb8cfba83220…`, 102.25 MB) is faster (`0.69×` V20 analyze time, −622.63 MB peak RSS), but trails V20/XLM-R by 6–11 Russian `ORGANIZATION` mentions (paired 95% CI `[-5.99, +0.00]` pp) due to 384-dim hidden width.

## 2. Installed 1.41.0 E4 Resource Budget (`QR-07.4` / `QR-10`)

Three interleaved fresh-host AppContainer runs on `load_app._prose(40)` ([load.json](load.json), installed `1.41.0`, commit `1a2b61a`, run concurrently with background leakage scan so absolute times reflect shared host load while interleaved ratios remain matched):

| Arm | Bundle (MB) | Size Δ vs 4-encoder V20 | Median Analyze (s) | Time Ratio (`≤ 2.0×`) | Load (`≤ 5.0 s`) | Peak RSS (MB) | RSS Δ (`≤ +600 MB`) | `QR-07.4` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Shipped V20 (4 encoders, `1.41.0`) | 622.32 | 0.00 | 12.653 | 1.000× | 4.134 | 1,269.57 | 0.00 | baseline |
| **`xlmr-12l-v30-partial`** (frozen) | **279.05** | **−343.26 MB** | 24.843 | **1.9635×** | **4.6535** | **1,126.75** | **−142.82 MB** | **PASS** |
| `e5-12l-v30-xlmrkd` (runner-up) | 102.25 | −520.07 MB | 8.747 | 0.6913× | 4.0734 | 646.94 | −622.63 MB | PASS |

## 3. Installed 1.41.0 3-Arm File Privacy Comparison (R2 Diagnostic, 54 Files)

Evaluated on fresh installed `1.41.0` AppContainer (`evaluation/v31_qual.py files`, [files-3arm.json](files-3arm.json)) across all 54 registered R2 TXT projections (`48` historical + `6` extension across EN `cap-us-court`, KK `kk-fresh`, RU `ru-admin`, 938 gold mentions, 53 positive + 1 negative document). **R2 diagnostic only; not independent E1 confirmation.**

> **Harness note (`1.40.1` `_default_engine()` cache):** Because `src/privacyguard/ingestion.py` caches `_DEFAULT_ENGINE` keyed by `detection.packaged_model`, the `rules` arm patches `detection.packaged_model` to return `None` rather than patching `Detector.__init__`, preventing cross-arm cache contamination.

| Panel / Category | Arm | Full / Gold | Exact F1 | Overlap F1 | Precision | Recall | FP (`/1k chars`) | Clean Docs | Residual | Boundary | Incons. Repeats | Restore |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| **All 54 / ALL** | Rules-only | 334/938 | 0.4882 | 0.5965 | 0.9809 | 0.4286 | 8 (0.062) | 3/53 | 540 | 71 | 0/140 | 53/53 (+1 NA) |
| | Shipped V20 (4 enc) | 813/938 | 0.8181 | 0.8985 | 0.8838 | 0.9136 | 114 (0.882) | 18/53 | 82 | 72 | 3/140 | 53/53 (+1 NA) |
| | **V30 `xlmr-12l-partial`** | **816/938** | **0.8223** | **0.9027** | **0.8899** | **0.9158** | **108 (0.835)** | **18/53** | **81** | **70** | **2/140** | **54/54** |
| **All 54 / ORG** | Rules-only | 169/618 | 0.3962 | 0.5150 | 0.9911 | 0.3479 | 2 (0.015) | 7/53 | 401 | 48 | 0/106 | — |
| | Shipped V20 (4 enc) | 507/618 | 0.7723 | 0.8709 | 0.8541 | 0.8883 | 95 (0.735) | 20/53 | 74 | 59 | 2/106 | — |
| | **V30 `xlmr-12l-partial`** | **508/618** | **0.7758** | **0.8753** | **0.8703** | 0.8803 | **83 (0.642)** | **22/53** | 77 | **56** | **1/106** | — |
| **All 54 / PERSON** | Rules-only | 165/320 | 0.6394 | 0.7290 | 0.9689 | 0.5844 | 6 (0.046) | 26/48 | 139 | 23 | 0/34 | — |
| | Shipped V20 (4 enc) | 306/320 | 0.9077 | 0.9524 | 0.9424 | 0.9625 | **19 (0.147)** | **41/48** | 8 | **13** | 1/34 | — |
| | **V30 `xlmr-12l-partial`** | **308/320** | **0.9107** | **0.9547** | 0.9267 | **0.9844** | 25 (0.193) | 39/48 | **4** | 14 | 1/34 | — |
| **Extension 6 / ALL** | Rules-only | 35/79 | 0.5691 | 0.6724 | 0.9545 | 0.5190 | 2 (0.189) | 0/6 | 38 | 6 | 0/6 | 6/6 |
| | Shipped V20 (4 enc) | 62/79 | 0.8258 | 0.9224 | 0.9474 | 0.8987 | 4 (0.378) | 1/6 | 11 | 7 | 0/6 | 6/6 |
| | **V30 `xlmr-12l-partial`** | **68/79** | **0.8790** | **0.9362** | **0.9487** | **0.9241** | 4 (0.378) | **2/6** | **8** | **4** | 0/6 | **6/6** |

- **Paired 95% source-group bootstrap (`all_54`, `candidate − V20`, 2,000 PCG64 seed-0 draws):** `ALL` full `[-1.62, +2.62]` pp, exact F1 `[-2.14, +2.94]` pp, overlap F1 `[-1.37, +2.35]` pp (`newly_clean=3`, `newly_leaking=3`).
- **Per-language diagnostic breakdown (`all_54` ALL):**
  - Russian (`ru-admin-reselect-20261202`): **`365/416`** vs V20 `359/416` (`+6` mentions) and FP **`57`** vs `70` (`−13` FPs).
  - Kazakh (`kk-fresh-dev-r2-20261217`): **`136/165`** vs V20 `135/165` (`+1` mention) and FP **`17`** vs `19` (`−2` FPs).
  - English (`cap-us-court-r2-dev-20261214`): `315/357` vs V20 `319/357` (`−4` mentions) and FP `34` vs `25` (`+9` FPs); `PERSON` shows `2` newly leaking documents on `all_54` despite cutting `PERSON` residuals in half (`8 → 4`).

## 4. Installed 1.41.0 Multi-Format AppContainer Worker Verification (`E2/E3`)

Exercised all six supported formats (`.txt`, `.csv`, `.docx`, `.xlsx`, `.pptx`, `.pdf`), including complete-coverage multilingual files, a verified negative file, a partial-coverage `.docx` with embedded PNG media (`SR-05`), and a corrupt `.pdf` (`SR-02`/`SR-03`), across all three arms (`rules`, `base`, `candidate`) via installed `1.41.0` `Workspace` and actual AppContainer workers ([formats.json](formats.json)). **Functional `E2/E3` verification only; not `E1` recognition evidence.**

- **Extraction, writing & verification parity:** `candidate` (`xlmr-12l-v30-partial`) matched 4-encoder `base` on 100% of category counts across all 9 fixtures, exported all 7 complete fixtures in their original formats (`EXPORTED_ORIGINAL`), gated `docx_partial_media` to verified TXT only (`PARTIAL_TXT`, `SR-05`), rejected `pdf_corrupt_reject` fail-closed at extraction (`EXTRACTION_REJECTED:FORMAT_INVALID`), and produced 0 false positives on `txt_negative_complete`.
- **Restoration:** `Workspace.restore` passed `SR-04` verification on all applicable reversible formats; on Office containers (`.docx`, `.xlsx`, `.pptx`), re-extracted element lists differ from raw input only on intentionally cleared author metadata and removed stored formula results (`SR-04`).

## 5. Blind Confirmation Kit & Unresolved Qualification Blockers

Prepared the private custodian kit outside Git (`C:\Users\nurs\.pg-v31-20270102\confirmation-kit\`: `base-build.json`, `manifest.template.json`, `operations.draft.json`, `custodian-checklist.json`, empty `raw/`) and committed the aggregate readiness audit in [readiness.json](readiness.json). Promotion remains blocked until all five prerequisites are resolved by the maintainer/custodian:

1. **`B1_INDEPENDENT_HUMAN_REVIEWERS` (`QR-07.7` / `confirmation.py`):** Two distinct human reviewers (`first`, `second`), a third human adjudicator for disputes, and human custodian identity verification + sealed `approved.json`.
2. **`B2_RIGHTS_CLEARED_POST_CUTOFF_ORIGINALS` (`QR-01` / `QR-02`):** Rights-cleared (`approved_public_redistribution`), source-disjoint, complete-coverage original binary documents across KK/RU/EN/mixed finance, legal, administrative, and business domains, including verified negatives.
3. **`B3_STATISTICAL_POWER` (`privacy_report.required_groups`):** At least **408** independent positive source groups per category for 1 stratum (`m = 3`) and **608** per category for 4 strata (`m = 12`) under the 1% zero-event risk budget (`α = 0.05`).
4. **`B4_EXTERNAL_PRETRAINING_CLEARANCE` (`confirmation.py` / `QR-14`):** Custodian clearance that confirmation originals were published strictly after `xlm-roberta-base` / `multilingual-e5-small` pretraining cutoffs (`ancestry_status: "unverifiable_external_pretraining"`).
5. **`B5_CLEAN_CANDIDATE_BUILD_AND_RECIPE_SCHEMA` (`confirmation.py freeze`):** Clean candidate build (`src_modified: false`) and trainer provenance recording `effective_sources` per-source draw manifests required by `confirmation.verify_training`.

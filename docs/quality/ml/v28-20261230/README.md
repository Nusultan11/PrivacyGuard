# V28 · Unified Multilingual Contextual Span Recognition

**Reject replacement. Retain V20 (`detection.v40`) under human review.** Whole-span decoding and joint PERSON + ORGANIZATION + LOCATION supervision substantially outperformed BIO and ORG-only controls on identical draws, and unfreezing the top three encoder layers closed much of the gap to production while cutting E4 analysis latency by 2.05× and peak memory by 40%. However, a single 8-layer E5-small span model still trailed the four-encoder V20 stack in recall, exact F1, and document-level zero-leakage rate on installed exports. Independent quality **NOT_EVALUATED**. External dispatch **BLOCK**.

## 1. Root-Cause Analysis of V27

Paired replay of V27 Joint (`evaluation/v28_errors.py`, [errors.json](errors.json)) on the 3,321 historical development lines (`v27`) and 588 extension lines (`extension`) isolated the exact failure mechanism of V27's additive union:

| Cohort | ORG gained | ORG lost | ORG lost via CRF overlap | PERSON lost | PERSON lost via CRF overlap | Added ORG FP | From raw CRF | On ORG-neg line | Overlaps gold PERSON | Overlaps aux LOCATION |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `v27` (3,321 lines) | 41 | 41 | 41 (100%) | 14 | 14 (100%) | 100 | 100 (100%) | 48 | 15 | 21 |
| `extension` (588 lines) | 8 | 13 | 13 (100%) | 13 | 13 (100%) | 52 | 51 (98%) | 37 | 7 | 21 |
| `kk-v16-biz-dev` (159) | 2 | 9 | 9 (100%) | 3 | 3 (100%) | 8 | 8 (100%) | 3 | 1 | 0 |
| `tab-echr-dev` (1,010) | 38 | 27 | 27 (100%) | 8 | 8 (100%) | 57 | 57 (100%) | 16 | 11 | 15 |
| `kaznerd-valid` (2,048) | 1 | 4 | 4 (100%) | 3 | 3 (100%) | 17 | 17 (100%) | 15 | 3 | 5 |

- **Demonstrated causes:** 100% of PERSON regressions (14/14 on `v27`, 13/13 on `extension`) and 100% of ORGANIZATION exact losses (41/41 and 13/13) occurred where a raw CRF `ORGANIZATION` span overlapped and overwrote a previously exact V20 finding during additive resolution. Nearly every added ORG false positive (100/100 on `v27`, 51/52 on `extension`) originated directly from raw CRF spans, with 36% on `v27` and 54% on `extension` colliding with gold PERSON or auxiliary LOCATION mentions.
- **Supervision gap:** Auditing the verified V24 training corpus ([audit.json](audit.json)) showed that dropping unknown-bearing rows excluded 878 of 1,412 Kazakh business lines (`kk-v16-biz-train-ai-v2`), discarding 1,658 known spans (984 ORG, 191 PERSON, 483 LOCATION) even though only 20,242 of 262,428 characters (7.7%) were marked uncertain.

## 2. Unified Training Corpus

`evaluation/v28.py` consolidated all 14 complete, admissible real-data sources from the verified V24 corpus (`6846837e…`, `contamination-scan.v3` clean, zero CAP rows, zero overlap with any development or protected split). Lines were deterministically sorted by text SHA-256, filtered to 1–128 tokens with representable non-overlapping boundaries (width ≤ 20 tokens), deduplicated across sources, and capped per source ([train.json](train.json), [audit.json](audit.json)):

| Source | Evidence | Pool | Used | Unknown dropped | ORG | ORG ≥4w | PERSON | LOCATION | Negative lines |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `kaznerd-train` | E1 | 72,073 | 5,000 | 1,198 | 372 | 52 | 432 | 800 | 3,771 |
| `kk-v15-train-ai-v2` | E1-AI | 2,740 | 1,060 | 1,678 | 403 | 98 | 148 | 313 | 549 |
| `kk-v16-biz-train-ai-v2` | E1-AI | 1,412 | 532 | 878 | 339 | 84 | 80 | 101 | 283 |
| `ru-ai-complete-v4` | E1-AI | 97,706 | 5,000 | 31,971 | 1,283 | 241 | 1,137 | 1,686 | 2,742 |
| `tab-echr-train` | E1 | 14,473 | 2,400 | 108 | 2,070 | 439 | 668 | 416 | 807 |
| `mapa-en-train` | E1 | 830 | 759 | 0 | 52 | 3 | 245 | 83 | 571 |
| `factrueval-2016` | E1 | 481 | 389 | 84 | 350 | 22 | 380 | 462 | 65 |
| `fewnerd-train` | E1 | 116,521 | 1,250 | 0 | 606 | 96 | 655 | 1,006 | 366 |
| `uner-en-ewt-train` | E1 | 11,407 | 1,250 | 0 | 136 | 5 | 265 | 282 | 838 |
| `btc-twitter` | E1 | 6,404 | 1,250 | 0 | 499 | 7 | 991 | 363 | 437 |
| `wnut17-train` | E1 | 3,256 | 1,250 | 0 | 157 | 5 | 251 | 205 | 871 |
| `masc-3.0.0-train` | E1-AI | 36,545 | 1,250 | 834 | 108 | 12 | 245 | 144 | 890 |
| `cuad-contracts-ai-v2` | E1-AI | 1,453 | 991 | 441 | 295 | 41 | 60 | 136 | 777 |
| `enron-business-ai-v2` | E1-AI | 2,122 | 1,250 | 446 | 162 | 10 | 466 | 78 | 771 |
| **Total (distinct)** | **E1 + E1-AI** | **367,423** | **23,631** | **37,638** | **6,832** | **1,115** | **6,023** | **6,075** | **13,738** |

- **Effective draws:** Kazakh official (`kk-v15-train-ai-v2`, ×2) and business (`kk-v16-biz-train-ai-v2`, ×4) were upsampled to 26,287 draws/epoch (`core`: 17,407; `kk`: 9,248). Independent replay in [audit.json](audit.json) verified every per-epoch draw count and row-order SHA-256.
- **Ambiguity:** Across 12,202 distinct case-folded entity surfaces in training, 86 carried more than one category.
- **Stage 2 unknown-region recovery ([tune.json](tune.json)):** 602 of the 878 dropped `kk-v16-biz-train-ai-v2` lines had valid positive spans (944 ORG, 191 PERSON, 465 LOCATION) disjoint from their `unknown` character intervals. In the `masked` arm, any candidate span `(i, j)` overlapping an `unknown` interval received target `-100` (ignored in cross-entropy) rather than negative `0`.

## 3. Controlled Contextual Model Experiments

All models used the first 8 layers of pinned `intfloat/multilingual-e5-small` (revision `614241f622f53c4eeff9890bdc4f31cfecc418b3`, SHA-256 verified weights/config/tokenizer) with a biaffine whole-span classifier (width ≤ 20 tokens, exact dynamic-programming decoding maximizing positive log-odds over non-overlapping spans) or a BIO linear-head control. `LOCATION` was trained jointly as an auxiliary contrast category and excluded from product entity emission.

### Stage 1: Frozen-Encoder Ablations (6 epochs, [probes.json](probes.json))

| Arm | Design change (vs `span`) | `v27` ORG exF1 (FP / Miss) | `v27` PER exF1 | `v27` LOC exF1 | `kk-v16-biz` ORG exF1 | `extension` ORG exF1 | `mixed_script` ORG exF1 |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| `span` | Unified 14-source whole-span (P+O+L) | **0.5995** (204 / 380) | 0.5690 | 0.7246 | **0.5831** | **0.4731** | **0.5672** |
| `bio` | BIO tagging on identical draws | 0.4407 (1,254 / 80) | 0.5759 | 0.7005 | 0.3758 | 0.3158 | 0.3871 |
| `static` | Word embeddings only (no context) | 0.3127 (93 / 741) | 0.3324 | 0.5667 | 0.2162 | 0.2039 | 0.2530 |
| `org` | ORG-only supervision (no PER/LOC) | 0.5288 (210 / 480) | — | — | 0.5245 | 0.4199 | 0.5263 |
| `core` | 6 core sources only (no 8 extras) | 0.5501 (252 / 431) | **0.7194** | **0.7268** | 0.5119 | 0.3804 | 0.4969 |
| `kk` | 3 Kazakh sources only | 0.3388 (311 / 675) | 0.4765 | 0.6980 | 0.4479 | 0.2345 | 0.4336 |

- **Whole-span vs BIO:** On identical draws, whole-span decoding improved `v27` ORG exact F1 by **+15.88 pp** (`0.4407 → 0.5995`) and cut ORG false positives by **83.7%** (`1,254 → 204`).
- **Contextual representation:** Removing transformer layers (`static`) collapsed `v27` ORG exact F1 by **−28.68 pp** (`0.5995 → 0.3127`).
- **Multi-entity supervision:** Joint PERSON + ORGANIZATION + LOCATION supervision beat ORG-only supervision by **+7.07 pp** on `v27` (`0.5288 → 0.5995`) and **+5.86 pp** on `kk-v16-biz` (`0.5245 → 0.5831`).
- **Corpus consolidation:** Adding the 8 extra sources improved ORG exact F1 by **+4.94 pp** on `v27` and **+9.27 pp** on `extension`, while revealing negative transfer on `tab-echr-dev` PERSON (`core` `0.6395` → `span` `0.3928`).

### Stage 2: Controlled Continuation, Top-3 Layer Unfreezing, and Unknown Masking (3 epochs, 26,889 rows/epoch, [tune.json](tune.json), [follow-probes.json](follow-probes.json))

| Arm | Unfrozen encoder | Extra 602 rows/epoch | `v27` ORG exF1 (FP / Miss) | `v27` PER exF1 | `kk-v16-biz` ORG exF1 | `kaznerd-valid` ORG exF1 | `extension` ORG exF1 | `mixed_script` ORG exF1 |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| `continued` | None (frozen) | Repeated complete KK biz | 0.6388 (236 / 325) | **0.7003** | 0.6345 | 0.5861 | 0.5097 | 0.6140 |
| `tuned` | Layers 5–7 | Repeated complete KK biz | **0.6881** (272 / 248) | 0.6915 | **0.7315** | **0.6504** | **0.5963** | **0.7104** |
| `masked` | Layers 5–7 | 602 unknown-masked KK biz | 0.6756 (262 / 266) | 0.6494 | 0.7255 | 0.6291 | 0.5859 | 0.7059 |

Unfreezing the top three encoder layers (`tuned` vs `continued` at identical step count) delivered **+4.93 pp** on `v27` ORG, **+9.70 pp** on `kk-v16-biz`, **+8.66 pp** on `extension`, and **+9.64 pp** on `mixed_script`. Replacing repeated complete Kazakh business rows with 602 unknown-region-masked rows (`masked`) recovered usable supervision without boundary collapse and gained on `uner-en-ewt-dev` (`0.5600` vs `0.5333`) and `mapa-en-dev` (`0.2373` vs `0.2154`), but trailed `tuned` by 1.25 pp on `v27` and 2.12 pp on `kaznerd-valid`.

## 4. Verifiable Model Ancestry & ONNX Parity

Unlike V27's standalone CRFs (`unverifiable_ancestry`), every V28 checkpoint and export carries a complete `privacyguard.provenance.v1` chain from the pinned `intfloat/multilingual-e5-small` revision and verified V24 corpus through training, continuation, FP32 ONNX export (opset 17), and per-row INT8 embedding quantization ([export.json](export.json), [follow-export.json](follow-export.json)). Recomputed ancestry is `unverifiable_external_pretraining` (matching shipped E5/XLM-R models).

- **Stage 1 `span` ONNX:** FP32 `459.87 MB` (`9cd2c65c…`, 100.00% parity `3,321/3,321` v27, `588/588` extension); INT8 `172.83 MB` (`427062af…`, 99.88% parity `3,317/3,321` v27, `582/588` extension, `137/137` mixed-script).
- **Stage 2 `masked` ONNX:** FP32 `459.89 MB` (`baa52e1f…`, 100.00% parity `3,321/3,321` v27, `588/588` extension); INT8 `172.85 MB` (`5879ba8c…`, 99.85% parity `3,316/3,321` v27, `586/588` extension, `137/137` mixed-script).

## 5. Installed Application Path & End-to-End Document Privacy

Both exported INT8 single-encoder models were evaluated inside fresh installed PrivacyGuard 1.40.0 (`AppContainer`, re-extraction, literal residual checks, and same-account restoration) substituting all four shipped encoders (`v28_dev.py`, `v28_files.py`, `v28_compare.py`). Replay of V26 (`bridge`, `multi`) and V27 (`learned`) matched published shards byte-for-byte ([results.json](results.json), [follow-results.json](follow-results.json), [installed.json](installed.json), [follow-installed.json](follow-installed.json)).

### Installed Development Lines (3,321 `v27` / 588 `extension`)

| Arm | `v27` ORG exF1 (full / 1,387, FP) | `v27` PER exF1 (full / 663, FP) | `extension` ORG exF1 | `kk-v16-biz` ORG exF1 | `mixed_script` ORG exF1 |
| --- | --- | --- | ---: | ---: | ---: |
| V20 (`base`, 4 encoders) | **0.7650** (1,050, 95) | **0.8427** (589, 69) | **0.7371** | **0.9477** | **0.9395** |
| V27 Joint (`learned`) | 0.7310 (1,106, 191) | 0.8331 (591, 66) | 0.6108 | 0.8818 | 0.8814 |
| V28 Frozen (`int8`, 1 encoder) | 0.6453 (905, 211) | 0.5768 (393, 85) | 0.4912 | 0.7973 | 0.7530 |
| V28 Masked (`follow/int8`, 1 encoder) | 0.6874 (1,007, 266) | 0.6548 (478, 108) | 0.5885 | 0.8411 | 0.8036 |

### End-to-End File Privacy: 48 Historical R2 TXT Projections (38 Source Groups) + 6 Extension Files

| Arm | History ORG full / 571 (exF1, FP) | History PER full / 288 (exF1, FP) | History ALL full / 859 | History clean pos / 47 | Extension ALL full / 79 (ORG / 47, PER / 32) | Restore PASS |
| --- | --- | --- | ---: | ---: | --- | --- |
| V20 (`base`) | **477** (**0.7750**, 95) | **274** (**0.9038**, 15) | 751 | 17 | 62 (30, 32) | 47/47 + 6/6 |
| V26 Multi | 483 (0.7898, 95) | 274 (0.9038, 15) | 757 | 19 | 62 (30, 32) | 47/47 + 6/6 |
| V27 Joint | 490 (0.6629, 174) | 275 (0.8759, 13) | 765 | 20 | 66 (34, 32) | 48/48 + 6/6 |
| V28 Frozen (`int8`) | 355 (0.6085, 71) | 231 (0.8185, 21) | 586 | 6 | 54 (25, 29) | 48/48 + 6/6 |
| V28 Masked (`follow/int8`) | 422 (0.6672, 118) | 257 (0.8418, 29) | 679 | 8 | 62 (30, 32) | 48/48 + 6/6 |

- **Paired 95% bootstrap intervals (2,000 source-group resamples, V28 Masked vs V20 on 48 historical files):** ALL fully protected `−12.67` to `−4.72 pp`, ORG exact F1 `−16.44` to `−5.64 pp`, document zero-leakage rate `−30.61` to `−9.09 pp`, ORG precision `−7.91` to `−0.10 pp`.
- **Per-language breakdown (V28 Masked vs V20 on 48 history files):** KK ORG `95` vs `101/124` (FP `16` vs `14`), RU ORG `223` vs `261/313` (FP `73` vs `69`), EN ORG `104` vs `115/134` (FP `29` vs `12`); RU PERSON matched V20 at `88/88` with `0` vs `1` FP (`exact_f1` `0.9080` vs `0.9017`), while EN PERSON trailed `153` vs `170/183`.

## 6. Operational Performance & Qualification

Alternating E4 AppContainer load benchmark (`evaluation/v28_load.py`, [load.json](load.json), 3 fresh hosts per arm on the 26,871-character prose fixture):

| Metric (median of 3 runs) | V20 (4 packaged encoders) | V28 Unified INT8 (1 encoder) | Change |
| --- | ---: | ---: | ---: |
| Analysis time | 8.194 s | **4.002 s** | **−51.2% (2.05× faster)** |
| Throughput | 3,279 chars/s | **6,714 chars/s** | **+104.7%** |
| Model load time | 2.077 s | **1.563 s** | **−24.7%** |
| Peak host working set | 1,322.0 MB | **789.2 MB** | **−40.3% (−532.8 MB)** |
| Exported model bundle | 4 encoders | **172.85 MB** | Single encoder |

- **Qualification decision:** **`QR-07` FAIL** on recall, precision, and document-level protection relative to V20. V20 (`detection.v40`) is retained unchanged. All V28 models are registered as `rejected` research artifacts in `evaluation/models.json`.

## 7. Independent Blind Intake

[intake.json](intake.json) prepares one additional English finance original from [HM Treasury spending over £25,000 (April 2025)](https://www.gov.uk/government/publications/hm-treasury-spending-over-25000-april-2025) (`fin04`, OGL v3.0, SHA-256 `400063d1…`, 954 extracted elements, two blank double-annotation packets with matching inventory SHA-256 `cd8a825e…`). No human annotations exist yet; it remains unmeasured and out of training (`NOT_EVALUATED`). `evaluation/datasets.json` was left untouched because modifying the dataset register changes its SHA-256 and invalidates the four production models' provenance receipts.

## 8. Limitations & Next Research Objective

- **Remaining limitations:** Only 8 layers of E5-small were used, with layers 0–4 permanently frozen and only 3 epochs of partial unfreezing; the unified span head used an untuned `0.0` log-odds threshold and uniform positive class weight (`4.0`), leaving `tab-echr-dev` PERSON and RU/EN ORG recall below the specialized 12-layer XLM-R + E5 V20 stack. Independent human E1 evaluation of original documents remains `NOT_EVALUATED`.
- **Next evidence-driven objective:** Validate full-encoder fine-tuning (all 12 layers of `intfloat/multilingual-e5-small` or `xlm-roberta-base`) with the verified V28 whole-span objective, per-category threshold calibration on development data, and unknown-region masking (tested against complete-only control) on GPU compute with sufficient capacity (e.g., Kaggle T4), paired with independent human double-annotation of the prepared DBT (`fin03`) and HMT (`fin04`) finance packets.

## 9. Reproduction

```text
python evaluation/v28_train.py P
python evaluation/v28_export.py P
python evaluation/v28_audit.py P
python evaluation/v28_dev.py P
python evaluation/v28_dev.py P R
python evaluation/v28_files.py P R
python evaluation/v28_load.py P R
python evaluation/v28_report.py P docs/quality/ml/v28-20261230
python evaluation/v28_errors.py P R
python evaluation/v28_tune.py P
python evaluation/v28_follow.py P
python evaluation/v28_compare.py P R
```

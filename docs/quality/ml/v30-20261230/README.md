# V30 · Quality–Efficiency Frontier Optimization, Cross-Architecture Span Distillation, Calibration, and Provenance Resolution for Unified Multilingual Contextual NER

**Retain V20 (`detection.v40`) under human review.** Independent human original-file confirmation remains **`NOT_EVALUATED`** (`QR-07` criterion 7), so no production replacement is authorized. External dispatch remains **`BLOCK`**.

V30 resolved V29's PERSON recognition regression, ORGANIZATION false-positive inflation, score miscalibration, artifact bloat, and register `unverifiable_ancestry` status while establishing a verified three-point **quality–efficiency Pareto frontier** with single unified contextual span encoders (all passing `QR-07` ≥ 99% ONNX parity on 3,909 dev lines and 48/48 + 6/6 installed restorations):

- **High-accuracy unified flagship (`xlmr-12l-v30-partial`, `pruned_int8_fp16`, 279.05 MB, 99.95% parity):** Cut artifact size **−46.4%** vs V29 XLM-R (`520.95 → 279.05 MB`, smaller than shipped V20 `ner-org` alone), reduced peak host RSS **−195.6 MB below V20** (`1,321.9 → 1,126.3 MB`), **beat 4-encoder V20 on PERSON** (`276` vs `274/288`, `exF1 0.9042` vs `0.9038`, EN PERSON `172` vs `170/183`), cut **ORGANIZATION false positives −14.7% below V20** (`81` vs `95`) and **−26.4% below V29 XLM-R** (`110`), achieved a statistically significant paired gain in ORG exact F1 over V29 XLM-R (`0.7543 → 0.7729`, 95% CI `[+0.07, +3.59]` pp), and jumped to **`68/79`** on the 6 extension files (`36/47` ORG vs V20's `30/47`, `32/32` PER).
- **Compact 12-layer distilled flagship (`e5-12l-v30-xlmrkd`, `pruned_int8_fp16`, 102.25 MB, 99.87% parity):** Pure gold-guarded XLM-R-12L soft-logit distillation (without noisy V20 hard labels) delivered **1.64× faster E4 analysis** (`4.719` vs `7.731 s`), **15% faster model load** (`1.724` vs `2.028 s`), **−51.1% peak host RSS** (`646.6` vs `1,321.6 MB`), and **−80.4% smaller bundle** (`102.25` vs `520.95 MB`), while jumping **+9 PERSON mentions** over V29 `e5-12l-distill` (`269` vs `260/288`, beating V29 XLM-R's `268`, matching V20's `15` PERSON FPs) and matching V20 on Kazakh ORG (`101/124`, `exF1 0.7809` vs `0.7729`).
- **Ultra-compact 8-layer frontier (`e5-8l-v30-kd`, `pruned_int8_fp16`, 88.63 MB, 99.95% parity):** Delivered **2.18× faster E4 analysis** (`3.554` vs `7.746 s`) and **−53.3% peak RSS** (`617.1` vs `1,322.0 MB`), matching V29 XLM-R on PERSON (`268/288`) and beating V20 on 6 extension files (`64/79`), while empirically quantifying the 8-layer depth floor on ORGANIZATION (`451/571`, paired 95% CI `[-6.85, -2.51]` pp vs V20).

## 1. Verified V29 Failure Mechanisms & Runtime Bottleneck Profiling

`evaluation/v30_diag.py` ([diag.json](diag.json)) audited V29's `xlmr-12l-scale`, `e5-12l-distill`, and `e5-12l-partial` on all 3,909 dev lines and profiled ONNX Runtime CPU operators on the E4 `_prose(40)` fixture:

1. **PERSON misses (ALL-CAPS + high threshold):** On 3,909 dev lines, **39.7%** (`29/73`) of `xlmr-12l-scale` and **45.4%** (`54/119`) of `e5-12l-distill` complete PERSON misses were **ALL-CAPS** mentions (V29 used `uppercase_prob=0.0`), and **35.6%–38.7%** (`26/73`, `46/119`) actually had **positive log-odds (`> 0`)** suppressed solely by V29's over-high `tau_PER` (`0.75` / `1.0`).
2. **ORGANIZATION false positives & miscalibration:** `xlmr-12l-scale` (`ECE ORG = 0.0963`) and `e5-12l-distill` (`ECE ORG = 0.1095`) suffered severe over-confidence from `pos_weight=1.5` + `tau_ORG=0.25`. Of non-exact ORG predictions, **37.7%–41.2%** (`123/326`, `134/325`) were boundary errors (predominantly right-truncation `43–49` and over-extension `41–42`), **6.1%–8.0%** (`20–26`) were `LOCATION → ORGANIZATION` confusions, and `e5-12l-distill` inherited `+31` extra pure ORG FPs (`153` vs `122` in `e5-12l-partial`) from V20 hard-teacher spans.
3. **Actual sources of XLM-R latency, memory, and size (vocabulary pruning falsification test):**
   - **Op-level ORT CPU profile (`_prose(40)`, 2 threads):** For `xlmr-12l-scale`, **90.75%** of ONNX compute time is spent in the 12×768 transformer `MatMul`/`Gemm` layers (`14.47 s`), while `embedding_gather` accounts for only **0.05%** (`0.0005`), `span_head` for **0.39%**, `tokenize` for `0.013 s`, and `DP decode` for `0.161 s`.
   - **Controlled vocabulary pruning (`250,002 → 147,272` Latin+Cyrillic, −41.1%):** Produced **`0 → 0` `<unk>`** tokens across all 3,909 KK/RU/EN/mixed dev lines and saved **78.92 MB** on XLM-R (`520.93 → 442.01 MB`) and **48.93 MB** on E5 (`192.27 → 143.33 MB`), with faster load time (`0.607 → 0.558 s` XLM-R; `0.283 → 0.230 s` E5), **but did NOT accelerate XLM-R inference** (`14.64 → 14.84 s`). This empirically refutes the assumption that vocabulary pruning solves XLM-R's runtime latency and establishes that achieving both XLM-R quality and E5 speed requires **cross-architecture distillation** into the 384-dim E5 backbone.

## 2. Controlled Contextual Learning & Cross-Architecture Distillation Experiments

All seven V30 arms (`evaluation/v30_train.py`, [train.json](train.json), [dev.json](dev.json)) trained on the verified V24 corpus (`6846837e…`, `contamination-scan.v3` clean) via the balanced `v30_continue` profile (`152,351` distinct rows including `4,378` offset-preserving ALL-CAPS views `upper_pos=2,443` / `upper_neg=1,935`, all `40,725` masked partial auxiliaries, `164,725` draws/epoch, `pos_weight=1.25`), running on local RTX 3050 CUDA and private Kaggle NVIDIA T4 (`SR-16`). Soft-logit extraction (`evaluation/v30_soft_teacher.py`, [soft_teacher.json](soft_teacher.json)) extracted `823,986` gold+boundary-aligned span distributions from `xlmr-12l-v30-partial`; our gold-guard filter (`v30.filter_soft_teacher_spans`) blocked **`62,006`** conflicting/FP teacher spans while transferring **`761,980`** gold-consistent and boundary-neighbor distributions:

| Arm | Backbone / Layers | Setup (1 ep `v30_continue`, 6% CAPS, `pw=1.25`) | `v27` ORG exF1 (FP / full) | `v27` PER exF1 (FP / full) | `kk-biz` ORG | `kaznerd` ORG | `tab` PER | `mixed` ORG | `extra_dev` (3,371) ORG / PER | Calib ECE ORG / PER |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| V29 `xlmr-12l-scale` | XLM-R 12L | `v29_complete` (ref) | 0.7569 (159 / 1,059) | 0.8261 (78 / —) | 0.7987 | 0.7852 | 0.7581 | 0.8107 | — | 0.0963 / 0.0383 |
| V29 `e5-12l-distill` | E5 12L | `v29_partial` + V20 (ref) | 0.7522 (154 / 1,055) | 0.7920 (76 / —) | 0.8039 | 0.7885 | 0.7175 | 0.7989 | — | 0.1095 / 0.0461 |
| **Arm 1 `xlmr-12l-v30-partial`** | XLM-R 12L | Gold-only partial (local GPU) | **0.7652** (132 / **1,060**) | **0.8316** (86 / **598**) | **0.8629** | **0.8015** | **0.7769** | **0.8571** | **0.4939 / 0.7476** | **0.0521 / 0.0213** |
| **Arm 2 `xlmr-12l-v30-distill`** | XLM-R 12L | + V20 hard teacher (Kaggle T4) | 0.7583 (**121** / 1,000) | 0.8315 (85 / 579) | 0.8456 | 0.7557 | 0.7698 | 0.8487 | 0.4741 / 0.6572 | 0.0514 / **0.0169** |
| **Arm 3 `e5-12l-v30-cal`** | E5 12L | Control: V20 hard only (Kaggle T4) | 0.7508 (134 / 1,036) | 0.7921 (85 / 539) | 0.8170 | 0.7849 | 0.7157 | 0.8080 | 0.4794 / 0.7246 | **0.0518** / 0.0220 |
| **Arm 4 `e5-12l-v30-kd`** | E5 12L | + XLM-R soft KD (`kd_alpha=0.35`, over-weighted) | 0.7470 (141 / 1,026) | 0.7948 (79 / 542) | 0.8146 | 0.7601 | 0.7182 | 0.8081 | 0.4310 / 0.5722 | 0.0845 / 0.0459 |
| **Arm 4b `e5-12l-v30-kd2`** | E5 12L | + XLM-R soft KD (`kd_alpha=0.04`, balanced) | 0.7487 (**125** / 1,015) | 0.8028 (**78** / 546) | 0.8173 | 0.7681 | 0.7300 | 0.8116 | 0.4587 / 0.6536 | 0.0620 / 0.0317 |
| **Arm 6 `e5-12l-v30-xlmrkd`** | E5 12L | Pure XLM-R soft KD (no V20, `lr=3e-5`) | **0.7551** (140 / **1,043**) | 0.8091 (83 / 556) | **0.8311** | 0.7630 | 0.7390 | **0.8211** | **0.4927** / 0.6819 | 0.0611 / 0.0284 |
| **Arm 5 `e5-8l-v30-kd`** | E5 **8L** | Depth-pruned 8L dual KD (`lr=3e-5`) | 0.7476 (128 / 1,007) | **0.8224** (84 / **572**) | 0.8255 | 0.7416 | **0.7580** | 0.8176 | 0.4728 / **0.6907** | 0.0668 / 0.0280 |

Key controlled scientific findings:
1. **Partial supervision + ALL-CAPS + `pos_weight=1.25` on XLM-R (Arm 1 vs V29 `xlmr-12l-scale`):** `+0.83 pp` `v27` ORG (`−17.0%` FPs `159 → 132`), **`+6.42 pp`** `kk-biz` ORG (`0.7987 → 0.8629`), **`+4.64 pp`** `mixed_script` ORG (`0.8107 → 0.8571`), **`+1.88 pp`** `tab-echr` PER (`0.7581 → 0.7769`), and **−45.9% ORG ECE** (`0.0963 → 0.0521`).
2. **Reverse-distillation degradation from weaker hard teacher (Arm 2 vs Arm 1):** Adding V20 hard spans onto already-stronger XLM-R degraded `kaznerd` (`−4.58 pp`), `kk-biz` (`−1.73 pp`), `v27` ORG full (`1,060 → 1,000`), and `extra_dev` PER (`0.7476 → 0.6572`).
3. **Loss-scale sensitivity in span-level KD (Arm 4 vs Arm 4b):** Because `ce_loss` averages over the entire `(n, n)` span lattice (`~0.007`) while `kd_loss` averages over selected candidate/boundary spans (`~0.10`), `kd_alpha=0.35` over-weighted KL 5:1 over gold CE; scaling to `kd_alpha=0.04` restored balance (`extra_dev` PER `+8.14 pp`, `v27` PER `+0.80 pp`, `v27` ORG FP `141 → 125`).
4. **Pure XLM-R soft-logit KD beats dual-teacher with V20 noise (Arm 6 vs Arm 3 & Arm 4b):** Removing V20 hard-teacher noise and distilling purely from gold-guarded `xlmr-12l-v30-partial` soft logits lifted compact E5-12L to `v27` ORG `0.7551`, `v27` PER `0.8091` (`+1.70 pp` over Arm 3 control), `kk-biz` `0.8311`, `mixed_script` `0.8211`, and `extra_dev` ORG `0.4927` (matching XLM-R's `0.4939`).
5. **Temperature scaling (`T = 1.70–1.80`) + precision-guarded threshold search (`evaluation/v30_dev.py`):** Cut ECE by **31%–46%** across all arms and eliminated V29's `tau_PER` over-suppression.

## 3. Compression, ONNX Parity & Provenance Resolution

`evaluation/v30_export.py` ([export.json](export.json)) exported all three Pareto finalists with **Latin+Cyrillic vocabulary pruning (`250,002 → 147,272`)**, **per-row INT8 embeddings**, and **FP16 linear weights** (cast to FP32 on load, preserving exact FP32 CPU compute). All variants exceeded the `QR-07` ≥ 99% parity gate on all 3,909 dev lines with **zero parity drop from FP16**:

| Candidate | FP32 ONNX (MB) | `pruned_int8` (MB) | **`pruned_int8_fp16` (MB)** | Parity (3,909 dev) | `pruned_int8_fp16` SHA-256 | Register Ancestry (`provenance.inventory`) |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| `xlmr-12l-v30-partial` | 1,069.33 | 442.05 | **279.05** (−46.4% vs V29) | 3,907/3,909 (**99.95%**) | `0b808059cdb8…` | **`unverifiable_external_pretraining`** (`deployable=True`) |
| `e5-12l-v30-xlmrkd` | 466.04 | 143.37 | **102.25** (−80.4% vs V29) | 3,904/3,909 (**99.87%**) | `fb8cfba83220…` | **`unverifiable_external_pretraining`** (`deployable=True`) |
| `e5-8l-v30-kd` | 438.93 | 116.25 | **88.63** (−83.0% vs V29) | 3,907/3,909 (**99.95%**) | `b5a71f7dc826…` | **`unverifiable_external_pretraining`** (`deployable=True`) |

**Provenance root cause & resolution:** Historical V28/V29 entries in `evaluation/models.json` reported `ancestry_status: "unverifiable_ancestry"` because they set `ancestry_evidence: "register"` without embedding their `privacyguard.provenance.v1` record in `models.json`. All three V30 entries embed their full bound `provenance.json` lineage (from pinned HuggingFace revisions and verified V24 corpus through training, export, and quantization), so `provenance.inventory(None)` independently recomputes `unverifiable_external_pretraining` and `deployable=True` directly from the register while preserving all historical V28/V29 classifications untouched.

## 4. Installed File Privacy (48+6 Files) & E4 Quality–Efficiency Frontier

All three `pruned_int8_fp16` models were evaluated inside installed PrivacyGuard 1.40.0 (`detection.v40`, `AppContainer`, re-extraction, literal residual checks, same-account restoration, and alternating 3-run E4 load benchmarks; `evaluation/v30_eval.py`, [installed.json](installed.json), [results.json](results.json), [load.json](load.json)):

| Arm (`pruned_int8_fp16`) | Bundle (MB) | E4 Analyze (s) | E4 Load (s) | E4 Peak RSS (MB) | Hist ORG full / 571 (exF1, FP) | Hist PER full / 288 (exF1, FP) | Hist ALL / 859 (clean / 47) | Ext ALL / 79 (ORG, PER) | Restore |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| V20 (4 encoders, ref) | 4 models | 7.73–7.81 | 2.01–2.03 | 1,322 | 477 (**0.7750**, 95) | 274 (0.9038, **15**) | 751 (**17**) | 62 (30, 32) | 47/47 + 6/6 |
| V29 `xlmr-12l-scale` | 520.95 | 14.340 | 2.718 | 1,344 | **485** (0.7543, 110) | 268 (0.8862, 24) | **753** (**17**) | 64 (32, 32) | 48/48 + 6/6 |
| V29 `e5-12l-distill` | 192.32 | 4.840 | 2.157 | 822 | 475 (0.7475, 121) | 260 (0.8696, 16) | 735 (12) | 65 (33, 32) | 48/48 + 6/6 |
| **V30 `xlmr-12l-v30-partial`** | **279.05** | 13.877 (1.78×) | 2.349 | **1,126** (−14.8%) | 472 (0.7729, **81**) | **276** (**0.9042**, 23) | 748 (16) | **68** (**36**, **32**) | **48/48 + 6/6** |
| **V30 `e5-12l-v30-xlmrkd`** | **102.25** | **4.719 (1.64× faster)** | **1.724** | **647** (**−51.1%**) | 466 (0.7521, 108) | 269 (0.8877, **15**) | 735 (13) | 63 (32, 31) | **48/48 + 6/6** |
| **V30 `e5-8l-v30-kd`** | **88.63** | **3.554 (2.18× faster)** | **1.954** | **617** (**−53.3%**) | 451 (0.7371, 104) | 268 (0.8810, 23) | 719 (11) | 64 (32, 32) | **48/48 + 6/6** |

- **Paired 95% source-group bootstrap (2,000 draws, 48 historical files):**
  - `xlmr-12l-v30-partial` vs V29 `xlmr-12l-scale`: **ORG exF1 `[+0.07, +3.59]` pp** (statistically significant precision/boundary gain), **PER full `[+0.00, +4.98]` pp**; vs V20: ALL full `[-2.27, +1.67]` pp, ALL exF1 `[-2.78, +2.39]` pp, PER full `[-1.45, +3.85]` pp (statistically indistinguishable from 4-encoder V20 while using one 279 MB encoder and −196 MB peak RSS).
  - `e5-12l-v30-xlmrkd` vs V28 `masked`: ALL full `[+2.89, +10.74]` pp, ORG exF1 `[+3.38, +14.14]` pp, PER full `[+0.42, +7.87]` pp; vs V29 `e5-12l-distill`: PER full `[-0.89, +7.21]` pp (`+9` mentions, `269` vs `260`, matching V20's `15` FP) with **−175 MB lower peak RSS** (`647` vs `822 MB`) and **−90 MB smaller bundle** (`102.25` vs `192.32 MB`).

## 5. Qualification Decision, Remaining Limitations & Next Research Objective

- **Decision:** **Retain V20 (`detection.v40`).** Independent human double-annotated original-file confirmation (`QR-07` criterion 7) remains **`NOT_EVALUATED`**, and all protected reserves (`v21-human-reserve-20261226`, `fin03`, `fin04`) remain untouched and blind. All three V30 finalists are registered as `rejected` research artifacts in `evaluation/models.json` with full embedded `provenance.json` chains (`unverifiable_external_pretraining`, `deployable=True`).
- **Remaining limitations:** (1) `xlmr-12l-v30-partial` still runs at `1.78×` V20 CPU latency due to 12×768 transformer MatMuls (within `QR-10` ≤2×, but slower than E5); (2) `e5-12l-v30-xlmrkd` still trails V20/XLM-R by `6–11` RU ORG mentions (`253` vs `261/264`, paired CI `[-5.99, +0.00]` pp) due to 384-dim hidden capacity; (3) independent human confirmation on original DOCX/XLSX/PPTX/PDF documents remains `NOT_EVALUATED`.
- **Next highest-value objective:** Complete independent human double-annotation and adjudication on the blind `fin03`/`fin04` + multilingual original-file panel (`QR-07` criterion 7) and explore intermediate-width backbones (e.g., 512-dim or 2-epoch multi-temperature soft-logit KD from `xlmr-12l-v30-partial` into `e5-12l`) to close the remaining 8-mention Russian ORG gap at E5 speed.

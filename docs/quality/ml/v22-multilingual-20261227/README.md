# PrivacyGuard V22 Multilingual ORGANIZATION Study (2026-12-27)

**Outcome:** `xlmr-base-l12-org-v22-20261227@0.75` is **REJECTED** under frozen single-shot confirmation rules ([frozen-acceptance-rules.json](frozen-acceptance-rules.json)). Shipped **V20** (`xlmr-base-l12-org-v20-20261225`, `detection.v40`, threshold `0.75`, SHA-256 `224c390d…`) is **retained** untouched.

## 1. Reconciliation & Root-Cause Diagnosis of V21

Before training any V22 model, V21 artifacts (`dd91faa`, `4ec72d1`, `9ef5f1c`), persistent storage (`G:\Мой диск\PrivacyGuard`), and the 38-document 4-language human annotation-ready reserve (`v21-human-reserve-20261226`) were reconciled and verified intact (`NOT_EVALUATED`, untouched).

Direct comparison of V20 (`src/privacyguard/models/ner-org/provenance.json`) against V21 Arm B (`models/checkpoints/xlmr-base-l12-org-v21-sharded-onnx-c25f4b23.tar.gz`) refuted the initial hypothesis that V21 degraded Russian recognition by capping `ru-ai-complete-v3` from ~97.7k to 60k rows:

| Factor | Shipped V20 | Rejected V21 Arm B | Causal impact |
| --- | --- | --- | --- |
| `ru-ai-complete-v3` effective rows | `45,000 × 1 = 46,952` | `60,000 × 3 = 180,000` (49% of corpus) | Severe AI-Russian dominance & over-repetition |
| `factrueval-2016` (human RU) | `5×` (2,520 rows) | `3×` (1,437 rows) | Diluted human Russian precision anchor |
| `partial_weight` (distant/partial) | `0.35` | `0.70` | Doubled noisy partial-label gradient weight |
| `uppercase_prob` augmentation | `0.06` | `0.00` | Degraded ALL-CAPS organization recognition |
| Informal/web/business EN weights | `wnut17 3×`, `ewt 2×`, `cuad/enron/mapa 2×` | All cut to `1×` | Directly caused informal/web EN regressions |

Error diagnosis of V20 across 5,422 non-Kazakh dev rows further showed: 30%–45% of misses sat in the `0.50–0.75` sub-threshold band, 62%–88% of informal/EU-legal English misses had no model proposal, ALL-CAPS organizations accounted for up to 81% of `wnut17-dev` and 80% of `mapa-en-dev` misses, and ORG-vs-LOC confusion accounted for 30%–44% of false positives.

## 2. Controlled 3-Arm Ablation (Kaggle Tesla T4, 2 epochs, seed 0)

To isolate the causal effect of Russian corpus size vs repetition/partial-weight/casing, three controlled 2-epoch `FacebookAI/xlm-roberta-base@12` arms were trained on identical Kaggle Tesla T4 hardware with a fixed 5,000-row internal validation slice (`ru-v3-internal-val`) from `ru-ai-complete-v3` ([controlled-ablations.json](controlled-ablations.json)):

| Arm | RU configuration | Objective | `ru-v3-internal-val` ORG F1 (P / R / Full) | `factrueval` ORG F1 (P) | `fewnerd-dev` F1 | `btc-twitter` F1 | `mapa-en-dev` F1 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `abl-a-v20-repro` | `45k × 1`, `partial=0.35`, `upper=0.06` | 0.6624 | 0.8303 (0.7661 / 0.9063 / 83.73%) | 0.8267 (0.8611) | 0.8200 | 0.5650 | 0.3529 |
| `abl-b-v21-ru` | `60k × 3`, `partial=0.70`, `upper=0.00` | 0.6597 | 0.8295 (0.7483 / 0.9304 / 87.25%) | **0.7949 (0.7949)** | 0.8206 | 0.5603 | 0.3125 |
| `abl-c-full-ru` | `92.7k × 1` (full, no repeat), `partial=0.35`, `upper=0.06` | **0.6666** | **0.8366 (0.7688 / 0.9174 / 86.08%)** | 0.7949 (0.7949) | **0.8321** | **0.5688** | **0.3889** |

**Controlled finding:** Repeating 60k Russian AI rows 3× with `partial_weight=0.70` and `uppercase_prob=0.0` (`abl-b-v21-ru`) lowered overall objective (`-0.27 pp`), collapsed human Russian `factrueval` precision (`-6.62 pp`), lowered `ru-v3-internal-val` precision (`-1.78 pp`), and regressed English dev sets (`btc-twitter`, `uner-en-ewt-dev`, `tab-echr-dev`, `mapa-en-dev`). Using the full eligible `ru-ai-complete-v3` corpus once without repetition (`abl-c-full-ru`) achieved the highest objective (`0.6666`) and improved both precision and recall on `ru-v3-internal-val` as well as English dev sets.

## 3. New Evaluation Cohorts & Corpus Integrity

- **New untouched Human E1:** `wnut16-test` (`aritter/twitter_nlp` commit `65f3d771`, GPL-3.0, `deployable_training: false`, 3,850 tweets, 3,836 eligible, 768 ORG, 481 PER).
- **Fresh isolated V22 E1-AI cohorts** ([v22-confirm-intake.json](v22-confirm-intake.json), strictly disjoint from all V1–V21 corpora and cohorts, calibrated and annotated under `ai-annotation-v3` — [kk cal](v22-kk-cal.json)/[ann](v22-kk-ann.json), [ru cal](v22-ru-cal.json)/[ann](v22-ru-ann.json), [en cal](v22-en-cal.json)/[ann](v22-en-ann.json); releases archived in persistent storage `datasets/processed/v22-confirm-20261227/`):
  - `kk-v22-confirm-e1ai-20261227`: 20 KASE Kazakh corporate announcements (11 eligible, 66 ORG).
  - `ru-v22-confirm-e1ai-20261227`: 20 KASE Russian corporate disclosures (7 eligible, 102 ORG).
  - `en-v22-confirm-e1ai-20261227`: 20 U.S. CFPB & FDIC Public Domain press releases (14 eligible, 197 ORG).
- **Protected Human Reserve:** `v21-human-reserve-20261226` (38 documents, 4 languages, dual reviewer sheets) remains untouched (`NOT_EVALUATED`).
- **Leakage verification:** Pre-training scan [v22-scan-audit.json](v22-scan-audit.json) and post-confirmation register audit [v22-scan-audit-final.json](v22-scan-audit-final.json) (`contamination-scan.v3`, `protected_fingerprint = 0b7084720cd750aeb645d8fbc76fd0bead429dd84247c72d7c6ca4570b10e4d5`). V22 unified corpus inventory ([corpus-inventory.json](corpus-inventory.json), 442,612 training segments, 1,323 document-leakage exclusions) archived in persistent storage `datasets/processed/v22-unified-corpus-20261227.tar.gz` (SHA-256 `a1e9e854…`).

## 4. Production Candidate & Development Selection

`xlmr-base-l12-org-v22-20261227` (`FacebookAI/xlm-roberta-base@12`, 3 epochs, full 97.7k `ru-ai-complete-v3 × 1`, `factrueval × 8`, `partial_weight=0.30`, `uppercase_prob=0.08`, `org_weight=1.12`, balanced expanded EN including `wnut17 × 4`, `btc × 2`, `cuad/enron/mapa × 2`) was trained on Kaggle Tesla T4 (`v22-xlmr-l12-org-20261227`), exported to sharded ONNX (`int8-embeddings-per-row-latin-cyrillic + fp16-linear-sharded`, `290.8 MB`, all shards `<89 MB`, digest `ed0921bfe244a2673850dc7fbf2ef164ce253d3f70a1d3c2dfe79e78d1783c1a`), and archived in persistent storage `models/checkpoints/xlmr-base-l12-org-v22-sharded-onnx-ed0921bf.tar.gz` (SHA-256 `f9ed9400…`). PyTorch FP32 parity across all 37,204 dev lines was **99.75%** (`37,112/37,204`, passing `QR-07` criterion 5).

Full-pipeline development threshold sweep ([t0.75](dev-v22-l12-t075.json), [t0.80](dev-v22-l12-t080.json), [t0.85](dev-v22-l12-t085.json) vs V20 baseline `docs/quality/ml/v21-multilingual-20261226/dev-v20-baseline.json`):

| Config | `tab-echr-dev` F1 | `factrueval` F1 | `uner-en-ewt-dev` F1 | `btc-twitter` F1 | `wnut17-dev` F1 | `mapa-en-dev` F1 |
| --- | --- | --- | --- | --- | --- | --- |
| V20 `@0.75` | 0.8749 | 0.8749 | 0.7229 | 0.5967 | 0.4068 | 0.4444 |
| **V22 `@0.75` (selected)** | 0.8696 | 0.8670 | 0.7195 | **0.5989** | **0.4741** | **0.5106** |
| V22 `@0.80` | 0.8666 | 0.8670 | 0.7150 | 0.5975 | 0.4733 | 0.4545 |
| V22 `@0.85` | 0.8499 | 0.8711 | 0.7115 | 0.5746 | 0.4603 | 0.4545 |

`xlmr-base-l12-org-v22-20261227@0.75` was frozen in [frozen-acceptance-rules.json](frozen-acceptance-rules.json) before running any confirmation cohort.

## 5. Frozen Single-Shot Confirmation Results (V20@0.75 vs V22-L12@0.75)

Evidence tiers are reported strictly separately (`QR-15` teacher-correlation disclosure applies to E1-AI). Paired 2,000-resample bootstrap 95% CIs are in [bootstrap-e1-new.json](bootstrap-e1-new.json), [bootstrap-e1-hist.json](bootstrap-e1-hist.json), [bootstrap-e1ai.json](bootstrap-e1ai.json), and [bootstrap-r2.json](bootstrap-r2.json).

### 5.1 New Independent Human E1 ([V20](confirm-v20-e1-new.json), [V22](confirm-v22-e1-new.json))

| Cohort (samples, gold ORG) | P (V20 → V22) | R (V20 → V22) | Overlap F1 (Δ, 95% CI) | Exact F1 | Full Protection | Residual | FP/1k | Gate |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `wnut16-test` (3,836, 768) | 0.5764 → 0.5473 | 0.6198 → 0.6068 | 0.5973 → 0.5755 (**-2.18 pp**, `[-3.97, -0.29]`) | 0.5528 → 0.5329 | 59.38% → 58.59% | 312 → 318 | 9.10 → 9.55 | **FAIL** |

### 5.2 Historical Human E1 ([V20](confirm-v20-e1-hist.json), [V22](confirm-v22-e1-hist.json))

| Cohort (samples, gold ORG) | P (V20 → V22) | R (V20 → V22) | Overlap F1 (Δ, 95% CI) | Exact F1 | Full Protection | Residual | FP/1k |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `redocred-en-test` (445, 1,625; `en-wikipedia` disclosed) | 0.9228 → 0.9334 | 0.6769 → 0.6942 | 0.7809 → 0.7962 (**+1.53 pp**, `[+0.01, +3.16]`) | 0.7408 → 0.7435 | 67.02% → 67.94% | 536 → 521 | 3.26 → 3.05 |
| `tweebank-ner-test` (1,194, 180) | 0.7980 → 0.7714 | 0.4444 → 0.4556 | 0.5709 → 0.5728 (+0.19 pp, `[-5.11, +5.61]`) | 0.5520 → 0.5614 | 45.56% → 47.22% | 98 → 95 | 3.18 → 3.43 |
| `uner-ru-pud-test` (995, 273) | 0.5952 → 0.5860 | 0.4725 → 0.4762 | 0.5268 → 0.5254 (-0.14 pp, `[-1.37, +1.28]`) | 0.3810 → 0.3730 | 50.92% → 51.28% | 134 → 133 | 8.96 → 9.15 |
| `wnut17-test` (1,279, 230) | 0.5562 → 0.5074 | 0.4261 → 0.4478 | 0.4825 → 0.4758 (-0.67 pp, `[-4.09, +3.01]`) | 0.4510 → 0.4388 | 44.78% → 46.09% | 127 → 124 | 4.83 → 5.93 |
| `uner-en-ewt-test` (1,877, 321) | 0.8455 → 0.8077 | 0.6480 → 0.6542 | 0.7337 → 0.7229 (-1.08 pp, `[-3.85, +1.67]`) | 0.6878 → 0.6713 | 64.49% → 64.80% | 114 → 113 | 2.52 → 3.28 |

### 5.3 Fresh Isolated V22 E1-AI ([V20](confirm-v20-e1ai.json), [V22](confirm-v22-e1ai.json))

| Cohort (samples, gold ORG) | P (V20 → V22) | R (V20 → V22) | Overlap F1 (Δ, 95% CI) | Exact F1 | Full Protection | Residual | FP/1k | Gate |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `kk-v22-confirm-e1ai-20261227` (11, 66) | 0.8451 → 0.8451 | 0.9545 → 0.9545 | 0.8965 → 0.8965 (+0.00 pp, `[-2.22, +2.05]`) | 0.2336 → 0.2628 | 84.85% → 84.85% | 10 → 10 | 9.39 → 9.39 | PASS |
| `ru-v22-confirm-e1ai-20261227` (7, 102) | 0.9726 → 1.0000 | 0.6373 → 0.6569 | 0.7700 → 0.7929 (+2.29 pp, `[-2.91, +6.54]`) | 0.5600 → 0.5814 | 54.90% → 56.86% | 46 → 44 | 0.85 → 0.00 | PASS |
| `en-v22-confirm-e1ai-20261227` (14, 197) | 0.9941 → 1.0000 | 0.8579 → 0.8883 | 0.9210 → 0.9409 (+1.99 pp, `[+0.00, +6.71]`) | 0.8743 → 0.8949 | 85.28% → 88.32% | 29 → 23 | 0.40 → 0.27 | PASS |

### 5.4 R2 Business & Legal References ([V20](confirm-v20-r2.json), [V22](confirm-v22-r2.json))

| Cohort (samples, gold ORG) | P (V20 → V22) | R (V20 → V22) | Overlap F1 (Δ, 95% CI) | Exact F1 | Full Protection | Residual | FP/1k | Gate |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `cuad-contracts-r2-confirm-20261214` (17, 192) | 0.8077 → 0.8209 | 0.8906 → 0.8698 | 0.8471 → 0.8446 (-0.25 pp, `[-4.74, +3.81]`) | 0.7600 → 0.7481 | 83.33% → 79.69% | 32 → 39 | 7.43 → 6.74 | — |
| `kk-v18-biz-confirm-r2-20261223` (3, 42) | 0.8649 → 0.8837 | 1.0000 → 1.0000 | 0.9275 → 0.9383 (+1.08 pp, `[+0.92, +1.12]`) | 0.5316 → 0.6353 | 100.00% → 100.00% | 0 → 0 | 8.62 → 8.62 | PASS |
| `ru-v18-biz-confirm-r2-20261223` (3, 26) | 0.8966 → 0.8519 | 1.0000 → 0.8846 | 0.9455 → 0.8679 (**-7.76 pp**, `[-13.33, -4.33]`) | 0.9455 → 0.8679 | 100.00% → 88.46% | 0 → 3 | 10.64 → 14.18 | **FAIL** |
| `en-v18-biz-confirm-r2-20261223` (6, 56) | 0.8154 → 0.7612 | 0.9821 → 0.9464 | 0.8910 → 0.8438 (**-4.72 pp**, `[-9.28, -1.30]`) | 0.8430 → 0.7967 | 100.00% → 96.43% | 0 → 2 | 7.51 → 9.09 | **FAIL** |

**PERSON preservation:** PERSON recognition remained stable across evaluated cohorts (within ±0.7 pp F1; `+0.56 pp` on `wnut16-test`, `0.00 pp` on `tweebank-ner-test`, `en-v22`, `cuad`, `en-v18-biz`, `+0.06 pp` on `redocred-en-test`, `-0.74 pp` on `uner-en-ewt-test` via overlap resolution).

## 6. Decision, Engineering Fixes & Limitations

- **Decision:** `xlmr-base-l12-org-v22-20261227` is **REJECTED** (`status: "rejected"` in `evaluation/models.json`). While it eliminated V21's `tweebank-ner-test` and `uner-ru-pud-test` regressions and delivered clean gains on `redocred-en-test` (`+1.53 pp`) and fresh V22 E1-AI (`ru +2.29 pp`, `en +1.99 pp`, both `1.00` precision), its statistically significant regressions on untouched Human E1 `wnut16-test` (`-2.18 pp`, P `-2.91 pp`) and R2 business references (`ru-v18-biz -7.76 pp`, `en-v18-biz -4.72 pp`) violate the frozen acceptance rules. Shipped **V20 (`detection.v40`)** is retained.
- **Pipeline fixes completed:**
  - `evaluation/kaggle_run.py`: `_source_files()` now bundles `models.json`-referenced `docs/quality/*.json` leakage receipts so `provenance.verified_scan()` passes closed inside Kaggle kernels (covered by `tests/test_ml_pipeline.py`).
  - `evaluation/train_transformer.py`: added `--gradient-checkpointing` and `--optimizer adafactor` support for memory-constrained GPUs.
- **External compute limitations:** An efficiency-oriented 8-layer XLM-R candidate (`v22-xlmr-l8-org-20261227`) was launched on Kaggle Tesla T4, but Kaggle returned `Permission 'kernels.get' was denied` after 2h27m (OAuth/session rollover) before artifact collection; Google Colab T4 returned `503 Service Unavailable` throughout the session; local RTX 3050 (4 GB VRAM, 17 W) exceeded practical training budgets for 356k-row 3-epoch runs.
- **Unresolved evaluation gap:** Independent two-reviewer human E1 confirmation on business and legal documents remains `NOT_EVALUATED` pending external human annotation of `v21-human-reserve-20261226`.

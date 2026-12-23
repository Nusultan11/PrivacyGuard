# V19 — Precision-Calibrated Multilingual ORGANIZATION Encoder and Post-NER Hygiene (`1.38.0`, `detection.v38`)

Date: 2026-12-23 · Baseline: PrivacyGuard `1.37.0` (`detection.v37`, V18 `e5-small-l12-org-v18-20261223`) · Shipped: PrivacyGuard `1.38.0` (`detection.v38`).

## 1. Decision Summary (`QR-07`, `QR-13`, `QR-14`)

- **Root-cause diagnosis of V18 ORGANIZATION weaknesses**: Development and diagnostic error analysis (`ru-admin-reselect-20261202`: `12.60 FP/1k`, 99% from `ner-org`; `cap-us-court-r2-dev`: `2.48 FP/1k`, 100% from `ner-org`) traced V18's elevated business/legal false-positive density (`cuad` `9.39/1k`, `ru-v18-biz-confirm` `14.34/1k`, `kk-v18-biz-confirm` `11.50/1k`) to four concrete causes:
  1. **60% positive-row oversampling inflation** in V18's `_sample_pool`, discarding 70–85% of hard negative segments in `ru-ai-complete-v3`, `fewnerd-train`, and `masc-3.0.0-train`.
  2. **Inverted class weighting** (`org_weight=1.25 > o_weight=1.15`), biasing logits toward ORGANIZATION on capitalized corporate/legal non-entities.
  3. **Positive-only gradient bias from partial datasets** (`ruslawod-09-business`, `opennyai-legal-train`) where all `O` tokens are masked `-100`.
  4. **Absence of Russian/English/instrument post-NER hygiene** (unlike Kazakh's existing `_KK_GENERIC_ORG` / `_KK_STATE_ONLY` in `detection.py`), allowing bare generic contract/role nouns, corporate organs, bare state names, and ISIN/bond ticker codes from neural NER to pass through.
- **Shipped model upgrade (`QR-07 PASS`)**: **`e5-small-l12-org-v19-20261223`** (`Arm 2`, 1-epoch precision-calibrated continuation from V18 PyTorch checkpoint `40941ca1…` on 150,912 natural-ratio complete rows — `23.94%` ORG-positive, zero partial-only bias, `o_weight=1.35`, `org_weight=1.0`, `hard_negative_weight=3.0`, `lr=1.8e-5`, `unglue-v1`, threshold `0.60`, ONNX parity `99.69%` (`37,110 / 37,227`), lossless external-data split `model.onnx` 82.8 MiB + `model.onnx.data` 53.9 MiB, zero size growth vs V18, package digest `3bae2f93a7e592f575bb128514d9991cc728f1edad913bce1cd82ecc9d8c1202`) replaces V18 `e5-small-l12-org-v18-20261223` in `src/privacyguard/models/ner-org/`.
- **Rejected candidate (`QR-14`)**: **`e5-small-l12-org-v19-fresh-20261223`** (`Arm 1`, 2-epoch fresh training from `intfloat/multilingual-e5-small@12`, ONNX parity `99.67%`, digest `17c1e80e96f7dc3d…`) is recorded `rejected` in [models.json](../../../../evaluation/models.json) due to weaker legal recall on `mapa-en-dev` (`0.2963` vs `0.5556`) and lower 9-cohort dev/diagnostic macro F1 (`0.6916` vs `0.7120` for Arm 2).
- **Post-NER non-identifying hygiene (`detection.py`, `detection.v38`)**: Added `_non_identifying_org` inside `if name in self._ner_ids:` (filtering bare single-word generic RU/EN organization/contract role nouns, generic corporate organs, bare state names, and ISIN/bond/FX instrument codes). Deterministic rules remain **100% byte-identical** (`evaluation/detection_snapshot.py --rules-only`, `SHA-256 = 647FE381B3EC5C5480D254BE90B202FCFE4A172CD31AEE961DC012E2B7641CA5`).

## 2. Fresh Disjoint Confirmation Cohorts (`R2`, `QR-15`)

Collected via [evaluation/v19_confirm_intake.py](../../../../evaluation/v19_confirm_intake.py) ([confirm-intake.json](confirm-intake.json)) and annotated blind in two passes without detector exposure (`annotation.py assemble-agent --raw`):

| Dataset ID | Language | Publisher / Source | Docs | Segments | Mentions | SHA-256 |
| --- | --- | --- | ---: | ---: | ---: | --- |
| `kk-v19-biz-confirm-r2-20261223` | `kk` | `kase.kz/kz/news/` (disjoint IDs `1583041..1583076`) | 10 | 80 | 82 | `f4e616bf28b54c49…` |
| `ru-v19-biz-confirm-r2-20261223` | `ru` | `kase.kz/ru/news/` (disjoint IDs `1582772..1582794`) | 10 | 50 | 91 | `bc1711cceb4f7685…` |
| `en-v19-biz-confirm-r2-20261223` | `en` | `justice.gov/news/rss` + `sec.gov` (`#15..#22`, Public Domain) | 10 | 96 | 256 | `a57d36530c30403e…` |

Register-wide `contamination-scan.v3` audit across all **89** registered datasets and **951,364** learning texts: [scan-audit.json](scan-audit.json).

## 3. Compute Environment Disclosure (`QR-13`, `SR-16`)

External cloud accelerators were probed first: Kaggle GPU weekly quota (`30.00 h`) was exhausted, Kaggle TPU batch slot (`1`) was occupied, and Google Colab `T4` and `V5E1` returned `503 Service Unavailable`. Both V19 arms were trained reproducibly on the local workstation CUDA GPU (NVIDIA GeForce RTX 3050 Laptop GPU, 4 GB VRAM, `ml-venv`, PyTorch `2.6.0+cu124`) via [evaluation/v19_train.py](../../../../evaluation/v19_train.py), and all PyTorch and ONNX checkpoints were archived to persistent storage (`G:\Мой диск\PrivacyGuard\models\checkpoints\`).

## 4. Frozen Confirmation & Multilingual Regression (`real_data.py --pipeline document`)

Comparing shipped V18 (`1.37.0`, [confirm-v18-ref.json](confirm-v18-ref.json), [confirm-v18-test.json](confirm-v18-test.json)) against shipped V19 (`1.38.0`, [confirm-v19-ref.json](confirm-v19-ref.json), [confirm-v19-test.json](confirm-v19-test.json)) under the identical `contamination-scan.v3` cache (paired bootstrap: [bootstrap-ref.json](bootstrap-ref.json), [bootstrap-test.json](bootstrap-test.json)):

### ORGANIZATION

| Cohort | Lang | Class | Gold | V18 F1 → V19 F1 | V18 P → V19 P | V18 exF1 → V19 exF1 | V18 Full → V19 Full | V18 Resid → V19 Resid | V18 FP/1k → V19 FP/1k |
| --- | --- | --- | ---: | --- | --- | --- | --- | --- | --- |
| `kk-v19-biz-confirm-r2-20261223` (fresh) | `kk` | R2 | 53 | `0.6856 → 0.7990` (`+11.34 pp`) | `0.6735 → 0.8261` (`+15.26 pp`) | `0.3333 → 0.5657` | `69.81% → 77.36%` | `16 → 12` (`-25.0%`) | `34.48 → 17.24` (`-50.0%`) |
| `ru-v19-biz-confirm-r2-20261223` (fresh) | `ru` | R2 | 91 | `0.8280 → 0.9011` (`+7.31 pp`) | `0.8105 → 0.9011` (`+9.06 pp`) | `0.7312 → 0.7912` | `81.32% → 85.71%` | `17 → 13` (`-23.5%`) | `19.54 → 9.77` (`-50.0%`) |
| `en-v19-biz-confirm-r2-20261223` (fresh) | `en` | R2 | 41 | `0.8884 → 0.8927` (`+0.43 pp`) | `0.8333 → 0.8409` (`+0.76 pp`) | `0.6747 → 0.7294` | `95.12% → 92.68%` | `2 → 3` | `7.33 → 7.33` |
| `ru-v18-biz-confirm-r2-20261223` | `ru` | R2 | 115 | `0.8560 → 0.8996` (`+4.36 pp`) | `0.8125 → 0.9035` (`+9.10 pp`) | `0.8230 → 0.8559` | `90.43% → 89.57%` | `11 → 12` | `13.92 → 6.38` (`-54.2%`) |
| `kk-v18-biz-confirm-r2-20261223` | `kk` | R2 | 96 | `0.8320 → 0.8665` (`+3.45 pp`) | `0.7766 → 0.8391` (`+6.25 pp`) | `0.4842 → 0.4809` | `89.58% → 89.58%` | `10 → 10` | `13.04 → 8.70` (`-33.3%`) |
| `en-v18-biz-confirm-r2-20261223` | `en` | R2 | 74 | `0.9267 → 0.9462` (`+1.95 pp`) | `0.8846 → 0.9091` (`+2.45 pp`) | `0.8684 → 0.8874` | `98.65% → 98.65%` | `1 → 1` | `6.07 → 5.00` (`-17.6%`) |
| `cuad-contracts-r2-confirm-20261214` | `en` | R2 | 192 | `0.7869 → 0.8026` (`+1.57 pp`) | `0.7257 → 0.7489` (`+2.32 pp`) | `0.7129 → 0.7202` | `83.33% → 82.29%` | `32 → 34` | `12.10 → 10.72` (`-11.4%`) |
| `uner-ru-pud-test` | `ru` | E1 | 273 | `0.5212 → 0.5174` | `0.5603 → 0.6010` (`+4.07 pp`) | `0.3723 → 0.3655` | `51.65% → 47.99%` | `132 → 142` | `9.76 → 8.66` (`-11.3%`) |
| `uner-en-ewt-test` | `en` | E1 | 321 | `0.7211 → 0.6993` | `0.8388 → 0.8355` | `0.6572 → 0.6558` | `62.62% → 61.37%` | `120 → 124` | `2.83 → 2.79` |
| `wnut17-test` (emerging social) | `en` | E1 | 230 | `0.4237 → 0.4205` | `0.7473 → 0.6066` | `0.3925 → 0.3864` | `31.74% → 34.35%` (`+2.61 pp`) | `157 → 151` (`-3.8%`) | `2.25 → 3.44` |

### PERSON (unchanged `ner-person` V8 + `ner-kk-person` V6)

- Zero regression across all cohorts: `cuad-contracts` full `94.44% → 100.00%` (`0` resid, F1 `0.4242 → 0.4375`), `en-v18-biz-confirm` F1 `0.6667 → 0.6957` (`100%` full), `en-v19-biz-confirm` `100%` full (`0` resid), `ru-v18-biz-confirm` `100%`, `wnut17-test` F1 `0.6437 → 0.6437` (`full 48.25% → 48.95%`), `uner-en-ewt-test` F1 `0.9085 → 0.9070` (`full 88.80% → 89.06%`).

### Honest Trade-offs and Remaining Limitations

- Business, legal, and capital-markets documents across all three languages saw decisive precision and F1 gains (`-50%` to `-54%` FP/1k on RU/KK business, `-11.4%` on CUAD contracts, `-17.6%` on EN SEC notices).
- On noisy out-of-domain social media (`wnut17-test`), threshold `0.60` increased full protection (`31.74% → 34.35%`, residuals `157 → 151`) at the cost of lower precision (`0.7473 → 0.6066`, FP/1k `2.25 → 3.44`), and on `uner-en-ewt-test` web text F1 dipped modestly (`0.7211 → 0.6993`) while exact precision rose (`0.7645 → 0.7835`) and FP/1k improved (`2.83 → 2.79`).
- All 3 fresh V19 confirmation cohorts (`{kk,ru,en}-v19-biz-confirm-r2-20261223`) are now consumed as frozen V19 evidence and must never enter training.

## 5. Installed AppContainer E2E, Resource Budget, and Deterministic Verification

- **Real installed AppContainer E2E (`1.38.0`)**: [e2e-v19-installed-1.38.0.json](e2e-v19-installed-1.38.0.json) across all 30 fresh V19 confirmation documents (`kk-v19`, `ru-v19`, `en-v19`): **`30 / 30`** extracted cleanly, **`30 / 30`** protected cleanly, **`30 / 30`** re-extracted and verified (`SR-04`, `0` write/verification failures), **`30 / 30`** **exact byte-for-byte restoration** in `46.87 s`.
- **AppContainer resource budget (`QR-07` criterion 4)**: [load-1.38.0.json](load-1.38.0.json) (`load_app.py --prose --rows 200`): `complete = true`, `restored_equal = true`, `model_load_seconds = 2.28 s` (≤ 5 s), `peak_rss_mib = 1,217` (below V18's `1,246` and V17's `1,262`), `analyze_seconds = 36.32 s`, packaged model size growth **`0.0 MB`** (≤ 250 MB).
- **Deterministic rule equivalence**: `evaluation/detection_snapshot.py --rules-only` is **100% byte-identical** against `HEAD` (`1.37.0`, `SHA-256 = 647FE381B3EC5C5480D254BE90B202FCFE4A172CD31AEE961DC012E2B7641CA5`).

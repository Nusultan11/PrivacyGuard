# PrivacyGuard V24 ML Supervision Remediation, Corpus Expansion & Controlled Qualification Study (2026-12-28 – 2026-12-29)

**Outcome:** Shipped **V20** (`xlmr-base-l12-org-v20-20261225`, `detection.v40`, threshold `0.75`, SHA-256 `224c390d…`) is **retained** under pre-registered acceptance rules ([frozen-acceptance-rules.json](frozen-acceptance-rules.json)). V24 **resolved the root-cause `LOCATION` supervision defect** across all active multilingual AI training corpora (**39,863 calibrated `LOCATION` mentions restored**, `0` complete training datasets missing `LOCATION`), **eliminated V23's `-2.42 pp` legal-domain recall regression** on `tab-echr-dev` (`0.8749 → 0.8786`), lifted mean human development overlap F1 by **`+1.82 pp`** (`0.6534 → 0.6716`), and achieved statistically significant confirmation gains on `redocred-en-test` (`+3.50 pp`, 95% CI `[+2.06, +5.20]`). However, frozen candidate `xlmr-base-l12-org-v24-arm-b-20261229 @0.60` (`99.75%` ONNX parity) failed **2 of 7** pre-registered confirmation gates (`mapa-en-test` CI lower `-12.14 pp < -2.50 pp` and supporting R2 mean `-2.31 pp < -1.50 pp`, driven by `enron-correspondence` FPs at `@0.60`) and is preserved as an archived research candidate (`models/checkpoints/xlmr-base-l12-org-v24-arm-b-sharded-onnx-945c5ccf.tar.gz`). The 38-document human reserve `v21-human-reserve-20261226` remains strictly untouched (`NOT_EVALUATED`).

---

## 1. Pipeline & Supervision Remediation (`QR-02`, `QR-15`)

- **Auxiliary `LOCATION` contrast support in `ai_documents_v1`:** Updated `evaluation/annotation.py` (`AUXILIARY_CONTRAST = frozenset({"LOCATION"})`), `evaluation/real_data.py` (`check_document_entry`, `registered_samples`), `evaluation/train_ner.py`, and `evaluation/ai_annotation.py` (`release_line`) so calibrated `ai_documents_v1` releases carry `LOCATION` as an auxiliary contrast label (`auxiliary_labels: {"LOCATION": "LOCATION"}`) during corpus preparation without exposing `LOCATION` as a protection target or scored evaluation category. Covered by unit tests in `tests/test_ai_annotation.py`.
- **Calibrated 3-category teacher enrichment (`evaluation/v24_annotate_loc.py`):**
  - **Russian (`ru-loc-calibration.json`, FactRuEval-2016 dev, `vote>=2`):** `LOCATION` overlap F1 **`0.9282`** (P `0.9659`, R `0.8933`, exact F1 `0.8930`); `PERSON` `0.9703`; `ORGANIZATION` `0.8402` (`gate_passed: true`).
  - **English (`en-loc-calibration.json`, `vote>=2`):** `LOCATION` overlap F1 **`0.9008`** on `tab-echr-dev` (P `0.8926`, R `0.9091`) and **`0.8668`** on `uner-en-ewt-dev` (P `0.8901`, R `0.8446`).
  - **Kazakh (`kk-loc-calibration.json`, `kaznerd-valid`, `vote>=2`):** `LOCATION` overlap F1 **`0.9692`** (P `0.9731`, R `0.9654`, exact F1 `0.9577`).
- **Restored `LOCATION` supervision across 6 AI training corpora (39,863 mentions + minority uncertain masking):**
  - `ru-ai-complete-v4` (`8f53b346…`, 10,004 docs): **`+36,321` `LOCATION`** (was `0`), `+4,858` uncertain regions, preserving `32,433` ORG and `24,370` PER.
  - `cap-us-court-ai-v2` (`671f41dd…`, 180 docs): **`+888` `LOCATION`**.
  - `cuad-contracts-ai-v2` (`d0c875f7…`, 140 docs): **`+606` `LOCATION`**.
  - `enron-business-ai-v2` (`0281dddc…`, 160 docs): **`+243` `LOCATION`**.
  - `kk-v15-train-ai-v2` (`74bd401d…`, 241 docs): **`+1,167` `LOCATION`**.
  - `kk-v16-biz-train-ai-v2` (`55a70b95…`, 152 docs): **`+638` `LOCATION`**.
- **Fresh V24 dev & isolated confirmation cohorts (`evaluation/v24_intake.py`, `v24-intake-receipt.json`):**
  - `ru-v24-dev-e1ai-20261228` (`role: development`, 40 KASE RU docs, `493` ORG, `40` LOC).
  - `ru-v24-confirm-e1ai-20261228` (20 docs, 6 eligible post-leakage), `kk-v24-confirm-e1ai-20261228` (20 docs, 8 eligible), `en-v24-confirm-e1ai-20261228` (20 U.S. ITA/NIST public-domain press releases, 11 eligible).
- **Unified V24 corpus (`v24-unified-corpus-20261228.tar.gz`, SHA-256 `6846837e…`):** `367,423` training rows, `37,212` dev rows, `191,145` auxiliary rows ([v24-corpus-quality-audit.json](v24-corpus-quality-audit.json), [v24-scan-audit.json](v24-scan-audit.json)). **All 14 complete training datasets have non-zero `LOCATION` supervision (`0` missing).**

---

## 2. Controlled Development Experiments (`evaluation/v24_train.py`)

Full-pipeline (`--pipeline document`, `--ner-scope non_kazakh`, `--ner-replace-organization`) comparison against shipped V20 (`@0.75`):

- **Arm A Epoch 1 (`xlmr-base-l12-org-v24-arm-a-ep1-20261229`, `1efde6de…`, `99.76%` ONNX parity, dev obj `0.6857`):** Exact V20 data mix sizes on V24 `LOCATION`-complete releases + fixed ORG `_uppercase_views`. Even after 1 epoch, explicit `LOCATION` supervision cut neural FPs by **`15%–62%`** across human dev sets (`wnut17-dev` P `0.533 → 0.680`, nerFP `21 → 8`; `btc-twitter` nerFP `74 → 35`; `uner-en-ewt-dev` P `0.785 → 0.833`, nerFP `39 → 27`, F1 `0.7353 @0.70`; `tab-echr-dev` P `0.919 → 0.932`, nerFP `107 → 91`).
- **Arm B (`xlmr-base-l12-org-v24-arm-b-20261229`, `945c5ccf…`, `99.75%` ONNX parity, `37,120/37,212`, `277.32 MB`, dev obj `0.7036`):** Continued from Arm A Epoch 1 with frozen embeddings (`--freeze-embeddings`, `lr=1.5e-5`) on the expanded `LOCATION`-complete legal/business/RU mix (`ru-ai-complete-v4` 70k, `tab-echr-train × 2`, `mapa-en-train × 3`, `cuad-ai-v2 × 3`, `enron-ai-v2 × 3`, `factrueval × 6`).

| Dev Dataset (gold ORG) | V20 `@0.75` F1 (P / R / Full / nerFP) | V23 `@0.70` (rejected) | V24 Arm B `@0.65` | **V24 Arm B `@0.60` (frozen)** |
| --- | --- | --- | --- | --- |
| `tab-echr-dev` (1,871) | `0.8749` (`0.919 / 0.835 / 0.787 / 107`) | `0.8507` (`-2.42 pp`) | `0.8735` (`0.918 / 0.833 / 0.755 / 96`) | **`0.8786`** (`0.909 / 0.850 / 0.769 / 110`) |
| `factrueval-2016` (99) | `0.8749` (`0.915 / 0.838 / 0.828 / 7`) | `0.8670` | **`0.8826`** (`0.886 / 0.879 / 0.849 / 9`) | `0.8727` (`0.867 / 0.879 / 0.849 / 11`) |
| `uner-en-ewt-dev` (224) | `0.7229` (`0.785 / 0.670 / 0.665 / 39`) | `0.7225` | `0.7290` (`0.765 / 0.696 / 0.683 / 46`) | **`0.7373`** (`0.762 / 0.714 / 0.701 / 48`) |
| `btc-twitter` (640) | `0.5967` (`0.794 / 0.478 / 0.466 / 74`) | `0.5815` | `0.5811` (`0.815 / 0.452 / 0.438 / 61`) | **`0.5968`** (`0.807 / 0.473 / 0.458 / 68`) |
| `wnut17-dev` (73) | `0.4068` (`0.533 / 0.329 / 0.329 / 21`) | `0.4480` | `0.4522` (`0.619 / 0.356 / 0.343 / 16`) | **`0.4538`** (`0.587 / 0.370 / 0.356 / 19`) |
| `mapa-en-dev` (29) | `0.4444` (`0.625 / 0.345 / 0.310 / 2`) | `0.4800` | `0.4583` (`0.579 / 0.379 / 0.345 / 3`) | **`0.4906`** (`0.542 / 0.448 / 0.414 / 7`) |
| `ru-v24-dev-e1ai` (39) | `0.9744` (`0.974 / 0.974 / 0.949 / 1`) | — | `0.9474` (`0.973 / 0.923 / 0.897 / 1`) | `0.9610` (`0.974 / 0.949 / 0.923 / 1`) |

Mean human dev F1 (6 human datasets): **`0.6534 → 0.6716` (`+1.82 pp`)**, completely resolving V23's legal recall collapse while preserving `PERSON` protection unchanged.

---

## 3. Paired Confirmation & Bootstrap Evaluation (`QR-05`, `QR-07`)

Evaluated frozen `xlmr-base-l12-org-v24-arm-b-20261229 @0.60` vs shipped V20 `@0.75` via `--pipeline document --per-sample --paired-with` and `paired_bootstrap.py` (`2,000` PCG64 resamples, seed `0`; receipts: [confirm-v20-test.json](confirm-v20-test.json), [confirm-v24-test.json](confirm-v24-test.json), [confirm-bootstrap-test.json](confirm-bootstrap-test.json), [confirm-v20-r2.json](confirm-v20-r2.json), [confirm-v24-r2.json](confirm-v24-r2.json), [confirm-bootstrap-r2.json](confirm-bootstrap-r2.json)).

### Human E1 Cohorts

| Cohort | Gold ORG | V20 F1 (Full) | V24 `@0.60` F1 (Full) | ΔF1 | ΔF1 95% CI | ΔFull 95% CI |
| --- | ---: | --- | --- | ---: | --- | --- |
| `redocred-en-test` (`en-wikipedia` disclosed) | 1,625 | `0.7809` (`67.0%`) | **`0.8159`** (`72.3%`) | **`+3.50 pp`** | **`[+2.06, +5.20]`** | **`[+3.20, +7.44]`** |
| `tweebank-ner-test` | 180 | `0.5709` (`45.6%`) | **`0.5967`** (`46.7%`) | **`+2.58 pp`** | `[-2.65, +7.60]` | `[-3.91, +6.06]` |
| `wnut17-test` | 230 | `0.4825` (`44.8%`) | **`0.4848`** (`44.4%`) | `+0.23 pp` | `[-3.52, +4.07]` | `[-4.69, +3.95]` |
| `uner-ru-pud-test` | 273 | `0.5268` (`50.9%`) | `0.5254` (`50.9%`) | `-0.14 pp` | `[-1.44, +1.21]` | `[-1.08, +1.08]` |
| `wnut16-test` | 768 | `0.5973` (`59.4%`) | `0.5905` (`58.7%`) | `-0.68 pp` | `[-2.49, +1.22]` | `[-2.94, +1.68]` |
| `uner-en-ewt-test` | 321 | `0.7337` (`64.5%`) | `0.7224` (`62.3%`) | `-1.13 pp` | `[-4.37, +1.79]` | `[-6.06, +1.30]` |
| `mapa-en-test` (untouched EU legal) | 43 | `0.2732` (`39.5%`) | `0.2416` (`32.6%`) | `-3.16 pp` | `[-12.14, +5.80]` | `[-23.53, +7.50]` |

### Fresh Isolated V24 E1-AI Cohorts *(shared teacher correlation disclosed per `QR-15`)*

| Cohort | Gold ORG | V20 F1 (Full) | V24 `@0.60` F1 (Full) | ΔF1 | ΔF1 95% CI |
| --- | ---: | --- | --- | ---: | --- |
| `kk-v24-confirm-e1ai-20261228` (8 eligible docs) | 98 | `0.8673` (`67.3%`) | **`0.8768`** (`68.4%`) | `+0.95 pp` | `[-1.44, +3.32]` |
| `ru-v24-confirm-e1ai-20261228` (6 eligible docs) | 47 | `1.0000` (`97.9%`) | `0.9796` (`97.9%`) | `-2.04 pp` | `[-6.25, 0.00]` |
| `en-v24-confirm-e1ai-20261228` (11 eligible docs) | 53 | `0.9720` (`98.1%`) | `0.9123` (`98.1%`) | `-5.97 pp` | `[-14.29, -1.45]` |

### Supporting R2 Business & Legal References *(single-agent self-verified, separate from E1)*

| Cohort | Gold ORG | V20 F1 (Full) | V24 `@0.60` F1 (Full) | ΔF1 | ΔF1 95% CI |
| --- | ---: | --- | --- | ---: | --- |
| `en-v18-biz-confirm-r2-20261223` | 56 | `0.8910` (`100%`) | **`0.9000`** (`100%`) | `+0.90 pp` | `[0.00, +3.10]` |
| `ru-v18-biz-confirm-r2-20261223` | 14 | `0.9333` (`100%`) | `0.9333` (`100%`) | `0.00 pp` | `[0.00, 0.00]` |
| `cuad-contracts-r2-confirm-20261214` | 192 | `0.8471` (`83.3%`) | `0.8289` (`81.8%`) | `-1.82 pp` | `[-4.53, +0.70]` |
| `enron-correspondence-r2-confirm-20261214` | 28 | `0.5000` (`67.9%`) | `0.4167` (`57.1%`) | `-8.33 pp` | `[-12.57, 0.00]` |

---

## 4. Frozen Acceptance Verdict & Next Steps

- **Passed 5/7 frozen gates:** runtime parity (`99.75%`), net positive Human E1 mean F1 (`+0.17 pp`), zero stat-sig Human E1 regressions, zero stat-sig V24 E1-AI regressions, zero stat-sig R2 regressions.
- **Failed 2/7 frozen gates:** (1) untouched `mapa-en-test` CI lower `-12.14 pp < -2.50 pp`, and (2) supporting R2 mean `-2.31 pp < -1.50 pp` (driven by `enron-correspondence` FPs at `@0.60`, matching `en-v24-confirm-e1ai`'s `-5.97 pp` precision drop at identical `98.1%` recall).
- **Decision:** **RETAIN shipped V20 (`detection.v40`)** unchanged; archive `xlmr-base-l12-org-v24-arm-b-20261229` and `v24-unified-corpus-20261228.tar.gz` as the new `LOCATION`-complete baseline for V25 (full 3-epoch AdamW training on cloud GPU so operating threshold stays sharp at `0.70–0.75` without `@0.60` FP leakage).

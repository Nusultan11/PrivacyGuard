# PrivacyGuard V23 ML Quality, Audit & Controlled Supervision Study (2026-12-28)

**Outcome:** Shipped **V20** (`xlmr-base-l12-org-v20-20261225`, `detection.v40`, threshold `0.75`, SHA-256 `224c390d…`) is **retained** as the safest operational baseline after a full qualification reassessment ([v20-qualification-audit.json](v20-qualification-audit.json)). Controlled candidate `xlmr-base-l12-org-v23-20261228` (`99.80%` ONNX parity) was **rejected at the development screen** due to legal-domain recall regression on `tab-echr-dev` (`-2.42 pp` at `@0.70`, `-3.38 pp` at `@0.75`), preserving all untouched confirmation cohorts (`mapa-en-test`, `v21-human-reserve-20261226`).

---

## 1. V20 Qualification Integrity Reassessment (`v20-qualification-audit.json`)

Reassessed shipped V20 (`xlmr-base-l12-org-v20-20261225`) against `QR-01`–`QR-15`:

- **Verified strengths:** Shipped sharded ONNX (`224c390d…`) is **100.00% identical** in both spans (`1,500/1,500`) and scores (`0` diffs) to the unsharded ONNX (`7aa867ee…`) scored in V20 confirmation receipts. Interleaved AppContainer `QR-10` load (`load-qr10-1.39.0.json`) and deterministic rule snapshots (`37,032` scans) passed cleanly.
- **Identified qualification gaps:** (1) No pre-registered `frozen-acceptance-rules.json` or `paired_bootstrap.py` statistical uncertainty receipt was committed; committed V20 confirmation JSONs omitted `per_sample` arrays and `paired_with` metadata and ran with `git.src_modified=true`. (2) No standalone PyTorch-FP32 vs ONNX parity receipt was committed in `docs/quality/ml/v20-multilingual-20261225/`. (3) 100% shared-teacher correlation between V20 AI training sets and V20 E1-AI confirmation cohorts (same KK/RU/EN teacher ensembles), with small post-filter E1-AI counts (9 RU, 12 KK, 14 EN docs). (4) Unreported document leakage rate increase on `cuad-contracts-r2-confirm-20261214` (`52.94% → 64.71%`, `+11.77 pp`) and `wnut17-test` precision drop (`0.7473 → 0.5562`, FP/1k `2.25 → 4.83`). (5) `e2e-v20-installed-1.39.0.json` recorded structural round-trip only (`org_protected=0`, `person_protected=0`). (6) Fixed registry/doc inconsistencies: added 4 missing V22 cohorts (`wnut16-test`, `kk/ru/en-v22-confirm-e1ai-20261227`) to V20 `exposure.test` in `evaluation/models.json`, and corrected `docs/STATE.md` §5 from superseded `e5-small-person-v5c-20261211` to shipped `e5-small-person-v8-prec-20261216`.
- **Verdict:** V20 remains justified as the **operational baseline** over V18, but **independent human-verified production quality** on business/legal documents remains **`NOT_EVALUATED`**.

---

## 2. Systematic Error Diagnosis & Corpus Quality Audit

Diagnosed V20 and V22 across `4,162` eligible development rows (`1,414` gold `ORGANIZATION` mentions, [dev-error-diagnosis.json](dev-error-diagnosis.json)) and audited `v22-unified-corpus-20261227` (`442,612` training, `37,204` dev, `190,760` auxiliary rows, [corpus-quality-audit.json](corpus-quality-audit.json)):

1. **Missing `LOCATION` supervision in AI datasets (`QR-02` defect):** `ru-ai-complete-v3` (`97,707` rows), `cuad-contracts-ai-v1` (`1,455`), `enron-business-ai-v1` (`2,121`), and all `kk-*-ai-*` datasets contain **0 `LOCATION` spans**, yet were trained with complete-label CrossEntropy forcing every location to `O`. Consequently, `ner:gold_LOCATION` was the #1 named-entity false-positive driver on `factrueval-2016` (`44.4%` of FPs), `uner-en-ewt-dev` (`39.1%`), and `tab-echr-dev` (`37.5%`).
2. **`_uppercase_views` bug:** `evaluation/train_transformer.py` only generated span-level ALL-CAPS views for `PERSON`, never `ORGANIZATION`, despite ALL-CAPS/acronyms accounting for `47%` of `mapa-en-dev` misses and `22%` of `wnut17-dev` misses.
3. **Why V22 regressed:** Doubling `ru-ai-complete-v3` (0 `LOCATION` labels) and increasing `org_weight`/`wnut17` inflated neural false positives by `+10%` to `+86%` across human dev sets (`factrueval` `9→14`, `uner-en-ewt-dev` `23→30`, `wnut17-dev` `21→30`, `btc-twitter` `38→42`, `kk-fresh-dev` `7→13`), while fitting teacher-correlated E1-AI tighter.
4. **Model proposals vs pipeline:** `94.0%` of FPs (`157/167`) came from `ner.organization.v1` (only `6.0%` from rules); post-processing/filter drops accounted for only `0.14%` (`2/1,414`) of gold mentions; `58.4%` of complete misses (`232/397`) had no proposal `<0.30` and `21.9%` (`87/397`) sat in `0.50–0.75`.

---

## 3. Recovered V22 8-Layer Candidate & Pipeline/Evaluation Improvements

- **Recovered Kaggle job:** Collected completed `v22-xlmr-l8-org-20261227` ([v22-xlmr-l8-recovered.json](v22-xlmr-l8-recovered.json)) and registered `xlmr-base-l8-org-v22-20261227` as `rejected` (dev objective `0.6516` vs 12L `0.6624–0.6666`; ONNX parity `99.75%`, `37,110/37,204`).
- **Pipeline & IAA improvements:**
  - `evaluation/train_transformer.py`: fixed `_uppercase_views` to include `ORGANIZATION` spans; added exact `marginalize_missing_location` support in `fit()`.
  - `evaluation/annotation.py`: enhanced `agreement()` to report exact-span F1, overlap F1, and `_overall` IAA summary alongside raw counts (covered by `tests/test_ml_pipeline.py`).
  - **Protected human reserve:** Verified all 4 shards of `v21-human-reserve-20261226` (38 docs) match `datasets.json` SHA-256 verbatim with `0/38` completed human sheets (`NOT_EVALUATED`, untouched).

---

## 4. Controlled V23 Experiment & Development Screen Decision

Trained `xlmr-base-l12-org-v23-20261228` ([train-v23-xlmr-l12.json](train-v23-xlmr-l12.json), Kaggle Tesla T4, `7,033 s`, `evaluation/v23_train.py`) holding V20's exact data mix, architecture, and hyperparameters constant while enabling only `marginalize_missing_location=True` and fixed ORG `_uppercase_views`. Exported sharded ONNX (`c47813e0…`, archived at `models/checkpoints/xlmr-base-l12-org-v23-sharded-onnx-c47813e0.tar.gz`, SHA-256 `0495d32a…`) with **`99.80%`** PyTorch FP32 parity (`37,129/37,204`).

Full-pipeline (`--pipeline document`) development sweep ([t0.70](dev-v23-l12-t070.json), [t0.75](dev-v23-l12-t075.json), [t0.80](dev-v23-l12-t080.json) vs V20 `dev-v20-baseline.json`):

| Dataset (gold ORG) | V20 `@0.75` F1 (Full / nerFP) | V23 `@0.70` F1 (Full / nerFP) | V23 `@0.75` F1 (Full / nerFP) | V23 `@0.80` F1 (Full / nerFP) |
| --- | --- | --- | --- | --- |
| `tab-echr-dev` (1,871) | **0.8749** (78.67% / 107) | 0.8507 (74.45% / 95) | 0.8411 (72.74% / **80**) | 0.8293 (70.50% / 54) |
| `factrueval-2016` (99) | **0.8749** (82.83% / 7) | 0.8670 (**87.88%** / 10) | 0.8612 (86.87% / 10) | 0.8603 (85.86% / 9) |
| `uner-en-ewt-dev` (224) | **0.7229** (66.52% / 39) | 0.7225 (**66.96%** / 41) | 0.7202 (65.62% / **37**) | 0.7172 (62.95% / 28) |
| `btc-twitter` (640) | **0.5967** (46.56% / 74) | 0.5815 (44.06% / 63) | 0.5609 (41.72% / **51**) | 0.5357 (38.91% / 42) |
| `wnut17-dev` (73) | 0.4068 (32.88% / 21) | **0.4480** (**36.99%** / 24) | 0.3860 (30.14% / **19**) | 0.3853 (28.77% / 15) |
| `mapa-en-dev` (29) | 0.4444 (31.03% / 2) | **0.4800** (**37.93%** / 4) | 0.4681 (34.48% / 2) | 0.3636 (24.14% / 2) |

**Decision:** **REJECTED at dev screen.** While the two fixes cut neural FPs by `25%–31%` on `tab-echr-dev` and `btc-twitter` and lifted `mapa-en-dev` (`+3.56 pp`), `wnut17-dev` (`+4.12 pp`), and `factrueval` full protection (`+5.05 pp`) at `@0.70`, unregularized `LOCATION` marginalization absorbed borderline place-named legal organizations on `tab-echr-dev` (`-2.42 pp` F1, `+79` residuals at `@0.70`; `-3.38 pp`, `+111` residuals at `@0.75`). Shipped **V20 (`detection.v40`)** is retained; `mapa-en-test` and `v21-human-reserve-20261226` remain untouched.

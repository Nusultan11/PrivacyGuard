# Kazakh ORGANIZATION V15 (`kk-org-v15-20261222`)

**Decision:** `QR-07 PASS` — ship **`e5-small-l12-kk-org-v15-20261222`** (`intfloat/multilingual-e5-small@12`, `int8-embeddings-per-row-latin-cyrillic` ONNX with lossless external-data split `model.onnx` 82.8 MiB + `model.onnx.data` 53.9 MiB, `unglue-v1`, threshold `0.80`, SHA-256 `04d22172c65a1999b70de1b268a4358e4eac032836b8749c3b40503857d83d30`, bit-identical to single-file `e1bb74477c374bc8887525e8dae11f01f5aef2077242784134644ab1014279af`) in `src/privacyguard/models/ner-kk`, superseding `e5-small-kk-org-v6f-unglue-20261217` (`detection.v35`, PrivacyGuard `1.35.0`).

## 1. V14 Cache Recovery and Multi-Source V15 Intake

- **V14 remainder recovery (`kk-v14-remainder-ai-20261222`, SHA-256 `2f9f312e50dab0e4ccbeba79d3f14d843c94c0e261d12feec4ff23ac533a452a`):** recovered 536/542 Qwen2.5-7B chunks from V14 Kaggle output (`nurs2005/privacyguard-kk-v14-ann-s1-20261221`) and extracted 55 strictly disjoint documents (1,309 segments, 630 `ORGANIZATION`, 372 `PERSON`, 1,374 masked uncertain regions; 1,300 retained after `contamination-scan.v3`).
- **Independent multi-source V15 intake (`kk-v15-train-ai-20261222`, SHA-256 `3361009046c5d7e9b42484f318609d05f36e89861bf603ceafd21879b4da94d7`):** collected via `evaluation/kk_v15_intake.py` from official Kazakh sources beyond Wikipedia and Adilet (Art. 8(1)/(3), Law of RK on Copyright and Related Rights), strictly disjoint from all protected cohorts (`intake.json`):
  - **241 leakage-free documents**, **149 source groups**, **2,910 segments** (`2,748` retained in `corpus-v15`), **76,964 words**.
  - By source family: `govkz-disjoint` (183 docs across 11 ministries/agencies/akimats), `pm-news` (`primeminister.kz`, 41 docs), `nationalbank` (`nationalbank.kz`, 17 docs).
  - By domain: `kk-industry-admin` (99), `kk-audit-compliance` (52), `kk-gov-economic` (41), `kk-judicial-constitutional` (32), `kk-finance-banking` (17).
- **Register-wide leakage verification (`verify-release.json`):** `admissible: true`, `blocked: 0` for both new releases; `sample_exclusions: {}`, `registered_newly_blocked: {}`; V11 reserve untouched during intake and development.

## 2. Calibrated Annotation Workflow and Shared Ancestry Disclosure (`QR-15`)

- **Surgical Kazakh boundary refinement (`evaluation/kk_v15_annotate.py`):** balances `«...»` / `"..."` quotes, attaches adjacent legal forms (`ЖШС`, `АҚ`, `КММ`, `МКҚК`, `КМҚК`, `РМК`, `ҰК`, `ҰБХ`, `ҚҚ`, `ҚБ`, `ТОО`, `АО`) with Kazakh suffixes, and demotes bare generic institutional heads to `uncertain` (`-100`, never negative labels).
- **3-family GLiNER + Encoder Ensemble + Pipeline calibration on `kk-fresh-dev-r2-20261217` (`gliner-calibration.json`):**
  - Teachers: `urchade/gliner_multi-v2.1` (Apache-2.0 DeBERTa-v3 zero-shot, completely independent of KazNERD) + KazNERD 3-encoder ensemble (`xlm-roberta-large-kaznerd`, `kk-bert-small-morph-bpe-kaznerd`, `kk-bert-small-unigram-kaznerd`) + `detection.v34` application pipeline.
  - Calibration metrics: **overlap P `0.9279`, overlap R `0.8423`, overlap F1 `0.8831`, exact P `0.7207`, exact R `0.6639`, exact F1 `0.6911`, FN suppression `0.0373`** (beats V14's `ovP=0.9079, ovF1=0.8694, exF1=0.6610`).
  - Cross-family agreement: **200/222 (90.1%)** calibration mentions and **1,134/1,267 (89.5%)** V15 training mentions confirmed across genuinely independent families (GLiNER + encoder/pipeline); only 133 encoder-only. Disclosed shared ancestry: `detection.v34` (`ner-kk` V6f) and the KazNERD ensemble share `kaznerd-train` supervision; GLiNER shares neither `kaznerd-train` nor `e5-small`.
  - Release composition (`v15-annotation-receipt.json`): `1,267` `ORGANIZATION` (`72` newly discovered beyond V6f), `593` `PERSON`, `1,989` contextual negative segments, `2,777` masked uncertain regions (`-100`).

## 3. Controlled Ablations Explaining V14 Regression

1. **V14 E1 `exact_f1` drop (`0.750 → 0.720`):** caused by 2-epoch training from scratch with 5× Wikipedia oversampling and no legal data. Pure 3-epoch `kaznerd-train` (`ablation-kaznerd-e3-s0`) fully restored E1 `exact_f1 = 0.7502` and cut E1 residuals `104 → 82`.
2. **KazNERD negative subsampling (`kaznerd-train:16000`):** `_select_rows` dropped ~56k negative KazNERD rows, hurting E1 precision (`0.772`). Keeping all 72,072 `kaznerd-train` rows in Stage-2 (`--freeze-embeddings`) restored precision.
3. **Model capacity (`6-layer` vs `12-layer`):** `intfloat/multilingual-e5-small@12` overcame the `schema_masked_labels` precision/boundary ceiling of 6-layer encoders, pushing E1 `exact_f1` above V6f (`0.7537` vs `0.7502` on dev; `0.7545` vs `0.7438` on test) and R2 `exact_f1` +5.49 pp (`0.7188` vs `0.6639`).

## 4. Development Selection (`development.json`)

| Model | E1 `kaznerd-valid` (res / P / F1 / exF1) | E1-AI overall (res / P / F1 / fp1k) | E1-AI `biz` F1 / P | R2 dev (res / P / exF1 / docLeak) | RU / EN F1 |
| --- | --- | --- | --- | --- | --- |
| `V6f` (shipped, 6L, `@0.70`) | `104 / 0.8416 / 0.8587 / 0.7502` | `124 / 0.7087 / 0.7106 / 2.24` | `0.555 / 0.585` | `57 / 0.9076 / 0.6639 / 0.7391` | `0.7059 / 0.6472` |
| `v15-l6-s2-diverse@t0.80` (rejected) | `84 / 0.8007 / 0.8509 / 0.7389` | `113 / 0.7743 / 0.7552 / 1.62` | `0.611 / 0.726` | `53 / 0.9018 / 0.6839 / 0.7391` | `0.7059 / 0.6472` |
| `v15-l6-s2-highprec@t0.80` (rejected) | `96 / 0.7978 / 0.8420 / 0.7330` | `120 / 0.8015 / 0.7578 / 1.37` | `0.600 / 0.706` | `59 / 0.9220 / 0.7015 / 0.7391` | `0.7059 / 0.6472` |
| `v15-l12-s2-highprec@t0.80` (rejected) | `84 / 0.8085 / 0.8516 / 0.7489` | `124 / 0.7978 / 0.7545 / 1.37` | `0.590 / 0.720` | `57 / 0.9248 / 0.7024 / 0.7391` | `0.7059 / 0.6472` |
| **`v15-l12-s2-diverse@t0.80` (SELECTED)** | **`75 / 0.8046 / 0.8548 / 0.7537`** | **`120 / 0.7964 / 0.7589 / 1.39`** | **`0.595 / 0.706`** | **`53 / 0.9052 / 0.7188 / 0.6957`** | **`0.7059 / 0.6472`** |

## 5. Frozen Single-Shot Confirmation (`QR-07`)

Evaluated once after freezing `e5-small-l12-kk-org-v15-20261222` at threshold `0.80` (all R2 cohorts below ran in `text_ir_diagnostic` mode without original-file extraction, protected-file write, or restoration; see V16 for original-file AppContainer E2E verification):

| Cohort (Evidence) | Metric | Shipped `V6f` | **V15 `e5-small-l12@0.80`** | Delta |
| --- | --- | --- | --- | --- |
| **`kaznerd-test`** (E1 human `reported_before`, 10,769 evaluated of 11,307 rows after 538 leakage/dup exclusions) | Overlap F1 / Exact F1 | `0.8669` / `0.7438` | **`0.8732`** / **`0.7545`** | **`+0.63` / `+1.07 pp`** |
| | Fully protected / Residual mentions | `86.49%` / `92` | **`92.66%`** / **`50`** | **`+6.17 pp` / `-45.7%`** |
| | Unseen ORG (`n=141`) / Seen ORG (`n=540`) fully protected | — | `75.18%` / `97.22%` | — |
| | Document leakage rate | `14.99%` | **`8.24%`** | **`-6.75 pp`** |
| | PERSON Overlap F1 / Residuals | `0.9767` / `33` | **`0.9771`** / **`33`** | **`+0.04 pp` / `0`** |
| **`kk-confirm-news-r2-20261221`** (V11 frozen reserve, R2, `text_ir_diagnostic`, 17 unseen docs) | Overlap F1 / Exact F1 | `0.8011` / `0.4884` | **`0.8150`** / **`0.5287`** | **`+1.39` / `+4.03 pp`** |
| | Precision / Recall | `0.8974` / `0.7234` | **`0.9000`** / **`0.7447`** | **`+0.26` / `+2.13 pp`** |
| | Fully protected / Residual mentions | `55.32%` / `21` | **`61.70%`** / **`18`** | **`+6.38 pp` / `-14.3%`** |
| | Document leakage / Repeat consistency | `58.82%` / `50.0%` | **`52.94%`** / **`100.0%`** | **`-5.88 pp` / `+50 pp`** |
| | FP / 1k words | `1.29` | **`1.29`** | **`0.00`** |
| **`kk-adilet-r2-20261204`** (R2 legal, 24 docs) | Fully protected / Residuals / Repeat | `81.97%` / `33` / `88%` | **`83.06%`** / **`31`** / **`92%`** | **`+1.09 pp` / `-2` / `+4 pp`** |
| **`ru-admin-reselect-20261202`** (R2 RU, 120 docs) | ORG F1 / PERSON F1 | `0.8229` / `0.9160` | **`0.8229`** / **`0.9160`** | **`0.0000`** |

## 6. Resource Budget and Runtime Parity (`resource-budget.json`)

- **Size growth:** `+40.7 MiB` (`149.0 MB` vs `106.3 MB`, limit `≤ 250 MB`) — **PASS**.
- **Load + warmup:** `0.64 s` (limit `≤ 5.0 s`) — **PASS**.
- **Median prose analysis time (3 interleaved runs, 400 paragraphs / 273k chars):** `35.54 s → 43.85 s` (**`1.23×`**, limit `≤ 2.00×`) — **PASS**.
- **ONNX vs PyTorch FP32 parity:** **`99.58%`** (`36,912 / 37,069` development rows, limit `≥ 99.0%`) — **PASS**.
- **Deterministic rules:** byte-identical (`evaluation/detection_snapshot.py --rules-only`, 36,612 lines, 0 diffs) — **PASS**.

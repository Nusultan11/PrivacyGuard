# PrivacyGuard V21 Multilingual Evaluation & ML Study (2026-12-26–2026-12-27)

**Production status:** Retained qualified **V20** (`xlmr-base-l12-org-v20-20261225`, `detection.v40`, SHA-256 `224c390d…`, threshold `0.75`). All four V21 candidates are recorded `rejected` in [evaluation/models.json](../../../../evaluation/models.json) under frozen pre-declared acceptance rules ([frozen-acceptance-rules.json](frozen-acceptance-rules.json)); zero candidate code entered `src/`.

---

## 1. Independent Human-Grounded Evaluation & Reserve Expansion (`QR-01`–`QR-04`, `QR-15`)

Audited global public human-annotated NER corpora for Kazakh, Russian, English, and mixed-language recognition across 99 registered datasets (`v21-scan-audit.json`, `contamination-scan.v3`, `protected_fingerprint = f0a10d7ada9b9a32…`, 951,364 learning texts):

| Cohort / Asset | Evidence Class | Language / Domain | Samples (Eligible) | Status / Notes |
| --- | --- | --- | ---: | --- |
| `tweebank-ner-test` (`mit-ccc/TweebankNLP`, commit `44269787`, CC BY-NC-SA 4.0 text / Apache-2.0) | **Human E1** | EN social media (tweets) | 1,201 (1,194) | Newly admitted (`deployable_training: false`, `source_family: en-tweebank`, consumed in V21 confirmation) |
| `redocred-en-test` (`tonytan48/Re-DocRED`, commit `ccfb54f5`, MIT) | **Human E1** | EN Wikipedia (document-level) | 500 (445) | Newly admitted (`deployable_training: false`, `source_family: en-wikipedia` disclosed, consumed in V21 confirmation) |
| `kk-v21-confirm-e1ai-20261226` (KASE KK `1576938..1577000`) | **E1-AI** (`ai-annotation-v3`) | KK capital markets | 20 (10) | Fresh disjoint cohort (`v21-kk-cal.json`, `v21-kk-ann.json`), consumed in V21 |
| `ru-v21-confirm-e1ai-20261226` (KASE RU `1575940..1575998`) | **E1-AI** (`ai-annotation-v3`) | RU capital markets | 20 (7) | Fresh disjoint cohort (`v21-ru-cal.json`, `v21-ru-ann.json`), consumed in V21 |
| `en-v21-confirm-e1ai-20261226` (U.S. CFTC Public Domain) | **E1-AI** (`ai-annotation-v3`) | EN financial regulatory | 18 (12) | Fresh publisher-disjoint cohort (`v21-en-cal.json`, `v21-en-ann.json`), consumed in V21 |
| `v21-human-reserve-20261226` (10 KK KASE, 10 RU KASE, 8 EN OCC Public Domain, 10 Mixed KK+Latin/RU KASE) | **Human Reserve (`NOT_EVALUATED`)** | KK / RU / EN / Mixed business & regulatory | 38 docs (472 segs) | Stored in persistent storage `datasets/processed/v21-human-reserve-20261226/` with `human_documents_v1` inventories, raw SHA-256 files, and `sheets-reviewer-a/b` plain-text sheets; SHA-256 protected in `datasets.json` `acquisition_candidates.reserve_shards` |

Newly audited and rejected public datasets recorded in `datasets.json` `excluded`: `wolframko/russian-pii-66k` (synthetic, QR-02), `AlexKly/Detailed-NER-Dataset-RU` (no licence, QR-01), `Darkhan04/chagatai-ner` (gated manual approval, historical Chagatai, Gemini pre-annotated, SR-16/QR-01). Independent human E1 confirmation on Russian, Kazakh, and mixed-language business/legal documents remains **`NOT_EVALUATED`**.

---

## 2. Development Diagnostics & Candidate Experiments

Fresh leakage-checked V21 unified learning corpus archived at `datasets/processed/v21-unified-corpus-20261226.tar.gz` (52.72 MB, SHA-256 `143af5d3…`, [corpus-inventory.json](corpus-inventory.json)): 442,626 training, 37,205 development, 190,760 partial auxiliary segments.

| Candidate | Base / Configuration | Dev / Parity Summary | Decision |
| --- | --- | --- | --- |
| `e5-base-l12-org-v21-20261226` (Arm A) | `intfloat/multilingual-e5-base@12` (MIT), `freeze_embeddings=true`, `ru-ai-complete-v3=45k`, `complete_ru_repeat=8`, `wikiner=30k`, `o_weight=1.15`, `hard_negative_weight=1.6`, 2 epochs (local RTX 3050 CUDA) | Parity `99.76%` (`37,114/37,205`). Crushed `wnut17-dev` (`0.4068 → 0.5289`, `+12.21 pp`) and `uner-en-ewt-dev` (`+2.31 pp`), but regressed on `factrueval-2016/dev` (`-5.39 pp`), `tab-echr-dev` (`-0.78 pp`), and `mapa-en-dev` (`-21.18 pp`). | `rejected` (dev screen) |
| `e5-base-l12-org-v21-mm-uint8-20261226` | Dynamic per-channel `MatMul` `QUInt8` quantization of Arm A (`207.26 MB`, `2,763 chars/s` vs `1,873 chars/s`, `+47.5%` CPU speedup) | Runtime parity vs PyTorch FP32: `93.11%` (`34,641/37,205`) — **FAILS `QR-07` criterion 5 (`≥ 99%`)**. | `rejected` (parity gate) |
| `e5-base-l12-org-v21-mm-int8-20261226` | Dynamic per-channel `MatMul` `QInt8` quantization of Arm A (`207.22 MB`, `3,389 chars/s`) | Runtime parity vs PyTorch FP32: `85.31%` (`31,740/37,205`) — **FAILS `QR-07` criterion 5 (`≥ 99%`)**. | `rejected` (parity gate) |
| `xlmr-base-l12-org-v21-20261227` (Arm B) | `FacebookAI/xlm-roberta-base@12` (MIT), unfrozen embeddings, `ru-ai-complete-v3=60k`, `fewnerd=45k`, `complete_ru_repeat=3`, `wikiner=20k`, `o_weight=1.15`, `hard_negative_weight=1.5`, 3 epochs (best epoch 2, Colab Tesla T4), sharded FP16 linear + int8 per-row embeddings (`277.36 MiB`, `<89 MB` shards, SHA-256 `c25f4b23…`) | Parity: `99.76%` vs PyTorch FP32 (`37,114/37,205`) and `100.00%` sharded vs unsharded (`1,500/1,500`). Dev (`@0.60`): `wnut17-dev` `+9.32 pp` F1 (`P 0.53 → 0.67`), `uner-en-ewt-dev` `+3.77 pp` F1, `tab-echr-dev` `+0.70 pp` F1, `factrueval-2016/dev` Full `+4.1 pp`. Selected for frozen confirmation. | `rejected` (frozen confirmation `QR-07 FAIL`) |

---

## 3. Frozen Single-Shot Confirmation (`V20@0.75` vs `V21-ArmB@0.60`)

Acceptance rules were frozen in [frozen-acceptance-rules.json](frozen-acceptance-rules.json) before accessing any confirmation cohort. Evidence tiers are strictly separated (`--per-sample`, paired bootstrap in [paired-bootstrap.json](paired-bootstrap.json)).

### 3.1 New Independent Human E1 ([V20](confirm-v20-e1-new.json) vs [V21](confirm-v21-e1-new.json))

| Cohort | V20 ORG F1 (P/R) → V21 | V20 exF1 → V21 | V20 Full → V21 | V20 Resid → V21 | PERSON Full |
| --- | --- | --- | --- | --- | --- |
| `tweebank-ner-test` (`n=180` ORG, `272` PER) | `0.5709 (0.80/0.44)` → `0.5375 (0.84/0.39)` (`-3.34 pp`) | `0.5520 → 0.5247` | `45.6% → 41.1%` | `98 → 106` | `68.4% → 68.4%` |
| `redocred-en-test` (`n=1625` ORG, `2076` PER; `en-wikipedia` disclosed) | `0.7809 (0.92/0.68)` → `0.8203 (0.91/0.75)` (`+3.94 pp`) | `0.7408 → 0.7658` | `67.0% → 72.7%` | `536 → 444` (`-92`) | `83.8% → 83.7%` |

### 3.2 Historical Human E1 ([V20](confirm-v20-e1-hist.json) vs [V21](confirm-v21-e1-hist.json))

| Cohort | V20 ORG F1 (P/R) → V21 | V20 exF1 → V21 | V20 Full → V21 | V20 Resid → V21 | PERSON Full |
| --- | --- | --- | --- | --- | --- |
| `uner-en-ewt-test` (`n=321` ORG) | `0.7337 (0.85/0.65)` → `0.7091 (0.81/0.63)` (`-2.46 pp`) | `0.6878 → 0.6515` | `64.5% → 62.3%` | `114 → 121` | `88.0% → 89.1%` |
| `uner-ru-pud-test` (`n=273` ORG) | `0.5268 (0.60/0.47)` → `0.5166 (0.56/0.48)` (`-1.02 pp`) | `0.3810 → 0.3760` | `50.9% → 51.6%` | `134 → 132` | `90.3% → 90.1%` |
| `wnut17-test` (`n=230` ORG) | `0.4825 (0.56/0.43)` → `0.4856 (0.61/0.40)` (`+0.31 pp`) | `0.4510 → 0.4491` | `44.8% → 42.2%` | `127 → 133` | `49.2% → 48.7%` |

### 3.3 Fresh Isolated V21 E1-AI ([V20](confirm-v20-e1ai.json) vs [V21](confirm-v21-e1ai.json))

Disclosed teacher correlation under `QR-15`; source documents are strictly publisher/ID-disjoint from all prior cohorts.

| Cohort | V20 ORG F1 (P/R) → V21 | V20 Full → V21 | V20 Resid → V21 |
| --- | --- | --- | --- |
| `kk-v21-confirm-e1ai-20261226` (`n=129` ORG) | `0.7401 (0.83/0.67)` → `0.7432 (0.84/0.67)` (`+0.31 pp`) | `52.7% → 52.7%` | `61 → 61` |
| `ru-v21-confirm-e1ai-20261226` | `0.9774 (1.00/0.96)` → `0.9396 (0.97/0.91)` (`-3.78 pp` **FAIL > 2.5 pp guard**) | `89.7% → 83.8%` | `7 → 11` |
| `en-v21-confirm-e1ai-20261226` | `0.9327 (0.95/0.91)` → `0.9605 (0.96/0.96)` (`+2.78 pp`) | `91.2% → 96.5%` | `10 → 4` |

### 3.4 R2 Business & Legal Reference ([V20](confirm-v20-r2.json) vs [V21](confirm-v21-r2.json))

| Cohort | V20 ORG F1 → V21 | V20 Full → V21 | V20 Resid → V21 |
| --- | --- | --- | --- |
| `kk-v18-biz-confirm-r2-20261223` | `0.8913 → 0.9184` (`+2.71 pp`) | `98.1% → 100.0%` | `1 → 0` |
| `ru-v18-biz-confirm-r2-20261223` | `0.9434 → 0.8497` (`-9.37 pp`) | `100.0% → 84.0%` | `0 → 4` |
| `en-v18-biz-confirm-r2-20261223` | `0.8910 → 0.9076` (`+1.66 pp`) | `100.0% → 100.0%` | `0 → 0` |

---

## 4. Decision & Engineering Lessons for V22

1. **Decision:** `xlmr-base-l12-org-v21-20261227@0.60` is **REJECTED** under frozen acceptance rules (`ru-v21-confirm-e1ai` `-3.78 pp > 2.5 pp`, `ru-v18-biz-confirm-r2` `-9.37 pp`, `tweebank-ner-test` `-3.34 pp`, `uner-en-ewt-test` `-2.46 pp`). Shipped **V20 (`xlmr-base-l12-org-v20-20261225`, `detection.v40`)** is retained untouched.
2. **Root cause:** Capping `ru-ai-complete-v3` from 97.7k down to 60k to fit a single free Colab T4 window materially degraded Russian corporate/business recall and precision, while `hard_negative_weight=1.5` + threshold `0.60` raised informal-English precision (`tweebank` `0.80 → 0.84`, `wnut17` `0.56 → 0.61`) at the cost of recall.
3. **Efficiency finding:** Dynamic per-channel `MatMul` `QUInt8` quantization cuts size to `207 MB` and speeds up CPU inference by `+47.5%`, but yields `93.11%` parity (`< 99%` `QR-07` gate). Future efficiency work should evaluate QAT (quantization-aware training) or knowledge distillation into a shallower 6–8 layer student rather than post-training dynamic MatMul INT8.
4. **Next steps:** Annotate `v21-human-reserve-20261226` with two independent human reviewers (`sheets-reviewer-a/b`) to close the `NOT_EVALUATED` human E1 business/legal/mixed gap, and train V22 with full 97.7k `ru-ai-complete-v3` retained.

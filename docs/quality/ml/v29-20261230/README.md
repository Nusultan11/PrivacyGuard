# V29 · Large-Scale Corpus Consolidation, Full 12-Layer Adaptation, and Gold-Priority Knowledge Transfer for Unified Multilingual Contextual NER

**Retain V20 (`detection.v40`) under human review.** Independent human original-file confirmation remains **`NOT_EVALUATED`** (`QR-07` criterion 7), so no production replacement is authorized. Scientifically, V29 closed the V28 recognition-quality gap to the four-encoder V20 stack with a **single unified contextual span encoder**:

- **Higher-capacity unified candidate (`xlmr-12l-scale`, 1 × 12-layer `xlm-roberta-base` INT8, 520.95 MB, 99.92% parity)** protected **485/571** ORGANIZATION mentions (vs **477** for 4-encoder V20, **+8**) and **753/859** ALL mentions (vs **751** for V20, **+2**; **+74** over V28's 679), matched V20's **17/47** clean zero-leakage documents (more than double V28's 8/47), and beat V20 on the 6 extension files (`64/79` vs `62/79`).
- **Compact distilled unified candidate (`e5-12l-distill`, 1 × 12-layer `multilingual-e5-small` INT8, 192.32 MB, 99.95% parity)** retained V28's operational efficiency (**1.65× faster** E4 analysis `7.970 → 4.840 s`, **−37.9%** peak RSS `1,323 → 822 MB`) while jumping from V28's `422/571` ORG full to **`475/571`** (**+53**, within 2 of 4-encoder V20!), beating V20 on Kazakh files (`108` vs `101/124` ORG) and 6 extension files (`65/79` vs `62/79`).
- External dispatch remains **`BLOCK`**.

## 1. Verified V28 Learning Limitations & `masked` vs `tuned` Root Cause

Replaying V28's committed receipts and corpus inventory (`evaluation/v29_diag.py`, [diag.json](diag.json)) isolated four demonstrated causes of V28's quality gap to V20:

1. **Severe under-utilization of verified training data:** V28 used only **23,631** of **364,570** usable complete+unknown-masked rows (6.5%) in the verified V24 corpus (`6846837e…`, `contamination-scan.v3` clean) and **0** of **180,928** usable partial auxiliary rows (`auxiliary.jsonl`). For example, V28 capped `ru-ai-complete-v4` at 5,000 of 97,706 rows, `kaznerd-train` at 5,000 of 72,073, `tab-echr-train` at 2,400 of 14,473, and `fewnerd-train` at 1,250 of 116,521.
2. **False-positive inflation from uncalibrated loss weighting:** V28 trained with positive class weight `4.0` (`[1, 4, 4, 4]`) and decoded at `0.0` log-odds threshold, shifting the effective decision boundary by `log(4) = 1.386` logits in favor of entity emission and causing 2.8× V20's `v27` ORG false positives (`266` vs `95`).
3. **Why V28 `masked` underperformed `tuned`:** In `v28_tune.py`, `masked` dropped all `267` `no_positive` unknown-bearing rows of `kk-v16-biz-train-ai-v2`, replacing 602 balanced complete Kazakh business rows (53.2% negative) with 602 **100%-positive** unknown-masked rows (`0.0%` negative) under `weights=[1, 4, 4, 4]`. This shifted positive gradient pressure on the 3 unfrozen layers, raising FPs (`kaznerd-valid` ORG FP `58 → 67`, `extension` `58 → 74`, `kk-v16-biz` `3 → 10`) and causing boundary drift on `tab-echr-dev` PERSON (`boundary` `116 → 135`, exact F1 `0.5798 → 0.5090`). Moreover, `v28_follow.py` exported the last loop variable (`masked`) rather than `tuned`.
4. **Shallow partial encoder adaptation:** V28 truncated `multilingual-e5-small` to 8 layers, kept layers 0–4 permanently frozen, and unfroze layers 5–7 for only 3 epochs on 26k rows.

## 2. Large-Scale Consolidated Training Corpus

`evaluation/v29.py` consolidated the verified V24 corpus (`6846837e…`, `contamination-scan.v3` clean, zero CAP rows, zero overlap with any development or protected split) into three deterministic, SHA-256 deduplicated profiles ([diag.json](diag.json)):

| Profile | Distinct rows | Unknown-masked rows (pos + neg) | Partial auxiliary rows | Negative rows | ORG (≥4w) | PERSON | LOCATION | Draws / epoch |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `v28` (control) | 23,631 | 0 | 0 | 13,738 | 6,832 (1,115) | 6,023 | 6,075 | 26,287 |
| `v29_complete` | **177,248** (7.5×) | **25,616** | 0 | 94,937 (53.6%) | **55,925** (10,237) | **50,515** | **58,827** | **190,011** |
| `v29_partial` | **217,973** (9.2×) | **25,616** | **40,725** | 94,937 | **92,481** (18,119) | **67,137** | **61,086** | **230,736** |

- **Balanced unknown-region masking:** All 25,616 usable unknown-bearing rows across all AI sources (`ru-ai-complete-v4`, `kk-v15-train-ai-v2`, `kk-v16-biz-train-ai-v2`, `cuad-contracts-ai-v2`, `enron-business-ai-v2`, `kaznerd-train`, `masc-3.0.0-train`) retain **both** positive and negative rows; any candidate span `(i, j)` overlapping an `unknown` interval is masked to `-100` (never treated as negative).
- **Partial auxiliary supervision (`QR-02`):** Curated domain-gap partial sources (`ruslawod-09-business` 10k, `ruslawod-10` 8k, `wikiner-ru-wp3` 10k, `opennyai-legal-train` 6k, `kk-legalrag-distant-v2` 4k, `kk-legal-person-ai-v3` 2,126, `wikiann-kk-train` 599) supervise **only** annotated positive spans (`partial_weight=0.25`); all unmarked spans default to `-100` (never negative `0`).

## 3. V20 Teacher Disagreement Audit & Gold-Priority Knowledge Transfer

`evaluation/v29_teacher.py` ran the four shipped V20 production encoders (`ner-org`, `ner-kk`, `ner-person`, `ner-kk-person`, pinned by SHA-256) offline on 71,930 admissible real training rows (all 25,616 unknown-bearing rows, all 40,725 partial rows, and a 5,589-row complete audit sample; [teacher.json](teacher.json), private spans outside Git):

- **Unknown intervals:** V20 recovered **5,950 ORGANIZATION** and **1,590 PERSON** spans inside `unknown`-masked intervals (`4,800` ORG / `1,344` PER in `ru-ai-complete-v4`, `257` ORG in `kk-v16-biz`, `242` ORG in `kk-v15`, `229` ORG in `cuad-contracts`, `172` ORG in `enron-business`).
- **Partial auxiliary rows:** V20 recovered **20,576 ORGANIZATION** and **3,513 PERSON** non-overlapping mentions (`8,894` ORG in `ruslawod-09-business`, `7,045` ORG in `ruslawod-10`, `2,123` ORG in `kk-legalrag-distant-v2`, `1,539` ORG in `wikiner-ru-wp3`, `1,727` PER / `587` ORG in `opennyai-legal-train`).
- **Low false-positive conflict on complete rows:** Only `173` ORG and `176` PER extra teacher spans occurred across 31,205 complete rows (<0.5%).
- **Gold-priority transfer rule:** Gold annotations always retain priority. Non-conflicting V20 spans supervise `unknown` intervals and `partial` rows (`teacher_pos_weight=0.35`); spans disjoint from both gold and V20 on `partial` rows receive soft negative contrast (`0`, `teacher_neg_weight=0.15`); teacher-vs-gold negative conflicts on complete AI rows are masked to `-100` (never flipped to positive).

## 4. Controlled Contextual Encoder Experiments

All five V29 arms (`evaluation/v29_train.py`, [train.json](train.json), [dev.json](dev.json)) trained all 12 transformer layers (frozen embeddings, cosine LR with 10% warmup, differential LRs, `pos_weight=1.5`, biaffine whole-span head with `WIDTH=20` and joint `PERSON + ORGANIZATION + LOCATION` supervision) on local RTX 3050 CUDA 12.4 with per-category log-odds threshold calibration `(tau_PER, tau_ORG, tau_LOC)` on development data:

| Arm | Backbone | Profile / Setup | `v27` ORG exF1 (FP / full) | `v27` PER exF1 (FP) | `ext` ORG exF1 | `ext` PER exF1 | `kk-biz` ORG | `kaznerd` ORG | `tab` PER | `mixed` ORG |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| V28 `masked` (ref) | E5-small 8L (top 3) | 23.6k + 602 pos-only unk | 0.6756 (262 / 993) | 0.6494 | 0.5859 | 0.8104 | 0.7255 | 0.6291 | 0.5090 | 0.7059 |
| **Arm A** `e5-12l-v28data` | E5-small 12L | `v28` (23.6k, 4 ep, raw_0) | 0.6937 (208 / 1,030) | 0.7213 (104) | 0.6359 | 0.8491 | 0.7948 | 0.6227 | 0.6167 | 0.7801 |
| **Arm B** `e5-12l-scale` | E5-small 12L | `v29_complete` (177k, 2 ep, cal) | 0.7462 (148 / 1,047) | 0.8009 (105) | 0.6667 | 0.8893 | 0.7948 | **0.8059** | 0.7300 | 0.7826 |
| **Arm C** `e5-12l-partial` | E5-small 12L | Arm B + 1 ep `v29_partial` (218k, cal) | 0.7538 (**118** / 1,034) | 0.7978 (**70**) | 0.6744 | 0.9051 | **0.8278** | 0.8045 | 0.7238 | 0.8070 |
| **Arm D** `e5-12l-distill` | E5-small 12L | Arm B + 1 ep `v29_partial` + V20 teacher (cal) | 0.7522 (154 / 1,055) | 0.7920 (76) | **0.7075** | 0.9030 | 0.8039 | 0.7885 | 0.7175 | 0.7989 |
| **Arm E** `xlmr-12l-scale` | XLM-R-base 12L | `v29_complete` (177k, 1 ep, cal) | **0.7569** (159 / **1,059**) | **0.8261** (78) | **0.7074** | **0.9059** | 0.7987 | 0.7852 | **0.7581** | **0.8107** |

- **Effect of 12-layer adaptation + balanced loss (Arm A vs V28 `masked` on identical 23.6k data):** `+1.81 pp` `v27` ORG (`−20.6%` FPs), `+7.19 pp` `v27` PER, `+6.93 pp` `kk-biz` ORG, `+10.77 pp` `tab` PER.
- **Effect of 7.5× corpus scale + balanced unknown masking (Arm B vs Arm A):** `+5.25 pp` `v27` ORG (`−28.8%` FPs), `+7.96 pp` `v27` PER, **`+18.32 pp`** `kaznerd-valid` ORG, **`+11.33 pp`** `tab` PER.
- **Effect of masked partial auxiliary data (Arm C vs Arm B):** `+0.76 pp` `v27` ORG (`−20.3%` FPs `148 → 118`), `+3.30 pp` `kk-biz` ORG, `+2.44 pp` `mixed_script` ORG, `+1.58 pp` `extension` PER (`0.9051`).
- **Effect of controlled V20 teacher distillation (Arm D vs Arm C on identical data, parent, steps, seed):** **`+3.31 pp`** `extension` ORG (`0.6744 → 0.7075`), `+21` `v27` ORG full (`1,034 → 1,055`), trading `−2.39 pp` on `kk-biz` ORG and `+36` `v27` ORG FPs.
- **Effect of encoder capacity (Arm E XLM-R-base 768-dim vs Arm B E5-small 384-dim on identical `v29_complete`):** `+1.07 pp` `v27` ORG, **`+2.52 pp`** `v27` PER, **`+4.07 pp`** `extension` ORG, `+2.81 pp` `tab` PER, `+2.81 pp` `mixed_script` ORG.

## 5. Provenance, ONNX Export & Inference Parity

Every trained checkpoint and exported ONNX folder carries a complete `privacyguard.provenance.v1` chain from pinned HuggingFace revisions (`intfloat/multilingual-e5-small` `614241f6…`, `FacebookAI/xlm-roberta-base` `e73636d4…`, both MIT) and the verified V24 corpus (`6846837e…`) through training, FP32 ONNX export (opset 17), and per-row INT8 embedding quantization (`evaluation/v29_export.py`, [export.json](export.json)). Recomputed ancestry is `unverifiable_external_pretraining` (matching all shipped models):

| Candidate | FP32 ONNX (MB) | FP32 parity (3,909 dev) | INT8 ONNX (MB) | INT8 parity (3,909 dev) | INT8 SHA-256 |
| --- | ---: | ---: | ---: | ---: | --- |
| `e5-12l-partial` | 466.04 | 3,909 / 3,909 (**100.00%**) | **192.30** | 3,907 / 3,909 (**99.95%**) | `3eb36c512da5…` |
| `e5-12l-distill` | 466.06 | 3,909 / 3,909 (**100.00%**) | **192.32** | 3,907 / 3,909 (**99.95%**) | `64424a69c9ba…` |
| `xlmr-12l-scale` | 1,069.31 | 3,908 / 3,909 (**99.97%**) | **520.95** | 3,906 / 3,909 (**99.92%**) | `ae15e206eb73…` |

## 6. Installed Application Path & End-to-End File Privacy

All three INT8 single-encoder models were evaluated inside a fresh scratch installation of PrivacyGuard 1.40.0 (`detection.v40`, `AppContainer`, re-extraction, literal residual checks, and same-account restoration) replacing all four shipped encoders (`evaluation/v29_eval.py`, [installed.json](installed.json), [results.json](results.json)):

### Installed End-to-End File Privacy: 48 Historical R2 TXT Projections (38 Source Groups) + 6 Extension Files

| Arm | History ORG full / 571 (exF1, FP) | History PER full / 288 (exF1, FP) | History ALL full / 859 | History clean pos / 47 | Extension ALL full / 79 (ORG / 47, PER / 32) | Restore PASS |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| V20 (`base`, 4 encoders) | 477 (**0.7750**, **95**) | **274** (**0.9038**, 15) | 751 | **17** | 62 (30, 32) | 47/47 + 6/6 |
| V28 `masked` (1 × 8L E5) | 422 (0.6672, 118) | 257 (0.8418, 29) | 679 | 8 | 62 (30, 32) | 48/48 + 6/6 |
| **V29 `e5-12l-partial`** (1 × 12L E5) | 463 (0.7583, 104) | 259 (0.8726, 16) | 722 | 10 | 64 (32, 32) | 48/48 + 6/6 |
| **V29 `e5-12l-distill`** (1 × 12L E5 + V20) | 475 (0.7475, 121) | 260 (0.8696, 16) | 735 | 12 | **65** (**33**, 32) | 48/48 + 6/6 |
| **V29 `xlmr-12l-scale`** (1 × 12L XLM-R) | **485** (0.7543, 110) | 268 (0.8862, 24) | **753** | **17** | 64 (32, 32) | 48/48 + 6/6 |

- **Per-language breakdown on 48 historical files:**
  - **Kazakh (`kk-fresh-dev-r2`, 124 ORG, 17 PER):** `e5-12l-distill` beat V20 at **`108`** vs `101/124` ORG full (`exF1 0.7774` vs `0.7729`) and `16/17` PER (`exF1 0.8889` vs `0.8000`); `e5-12l-partial` hit `107/124` ORG; `xlmr-12l-scale` hit `97/124` ORG (FP `9` vs `14`, trained without Kazakh partial rows).
  - **Russian (`ru-admin-reselect`, 313 ORG, 88 PER):** `xlmr-12l-scale` beat V20 at **`272`** vs `261/313` ORG full (`+11`), while all three V29 arms matched V20's `88/88` RU PERSON with `0` vs `1` FP (`exF1 0.9195–0.9257` vs `0.9017`).
  - **English (`cap-us-court-r2`, 134 ORG, 183 PER):** `xlmr-12l-scale` beat V20 on ORG (`116` vs `115/134`) and hit `164` vs `170/183` PER; `e5-12l-distill` jumped `+7` over `e5-12l-partial` on EN ORG (`114` vs `107/134`).
- **Paired 95% bootstrap intervals (2,000 source-group resamples, 48 historical files):**
  - **vs V28 `masked`:** All three V29 models delivered statistically significant gains: `e5-12l-partial` ALL full `[+1.82, +9.07]` pp, ORG exF1 `[+4.44, +14.12]` pp; `e5-12l-distill` ALL full `[+3.25, +10.70]` pp, ORG exF1 `[+3.06, +13.29]` pp, clean docs `[+1.96, +18.19]` pp; `xlmr-12l-scale` ALL full `[+4.80, +13.20]` pp, ORG exF1 `[+3.13, +14.72]` pp, clean docs `[+8.70, +32.56]` pp.
  - **vs V20 (`xlmr-12l-scale`):** ALL full `[-2.31, +3.27]` pp, ORG full `[-2.11, +4.95]` pp, ORG exF1 `[-4.98, +0.82]` pp, PER full `[-4.74, +2.38]` pp — statistically indistinguishable from 4-encoder V20 while replacing all 4 encoders with 1.

## 7. Operational Performance (E4) & Qualification Decision

Alternating E4 AppContainer load benchmark (`evaluation/v29_eval.py load`, [load.json](load.json), 3 fresh hosts per arm on the 26,871-character prose fixture):

| Metric (median of 3 runs) | V20 (4 encoders) | V29 `e5-12l-distill` (1 × 12L E5) | V29 `xlmr-12l-scale` (1 × 12L XLM-R) |
| --- | ---: | ---: | ---: |
| Analysis time | 7.970–7.983 s | **4.840 s (1.65× faster, −39.3%)** | 14.340 s (1.80×, within QR-10 ≤2×) |
| Throughput | 3,366–3,371 chars/s | **5,551 chars/s (+64.7%)** | 1,874 chars/s |
| Model load time | 2.050–2.054 s | **2.157 s** (≤5 s) | **2.718 s** (≤5 s) |
| Peak host working set | 1,322.9–1,323.2 MB | **821.7 MB (−37.9%, −501.5 MB)** | 1,343.5 MB (+20.6 MB) |
| Exported INT8 bundle | 4 encoders | **192.32 MB** | 520.95 MB (unpruned 250k vocab) |

- **Qualification decision:** **Retain V20 (`detection.v40`).** Although `xlmr-12l-scale` matched or exceeded V20's total and ORG protection on the 48 historical R2 files and `e5-12l-distill` retained a 1.65× speedup and 38% memory reduction within 2 ORG mentions of V20, replacement requires **`QR-07` criterion 7** (independent human double-annotated original-file confirmation, which remains `NOT_EVALUATED`) plus closing remaining precision/size trade-offs (`xlmr-12l-scale` unpruned 521 MB size & 1.80× latency; `e5-12l-distill` 12/47 vs 17/47 clean docs and EN PERSON `156` vs `170`). All three exported V29 candidates are registered as `rejected` research artifacts in `evaluation/models.json`. `evaluation/datasets.json` and the protected reserves (`v21-human-reserve-20261226`, `fin03`, `fin04`) remain untouched.

## 8. Reproduction

```text
python evaluation/v29_diag.py P/diag.json
python evaluation/v29_teacher.py P/teachers/v20_spans.jsonl --profile v29_partial
python evaluation/v29_train.py P --arm e5-12l-v28data --backbone e5-small --profile v28 --epochs 4
python evaluation/v29_train.py P --arm e5-12l-scale --backbone e5-small --profile v29_complete --epochs 2 --no-grad-ckpt
python evaluation/v29_train.py P --arm e5-12l-partial --backbone e5-small --profile v29_partial --init-arm e5-12l-scale --epochs 1 --encoder-lr 1.5e-5 --head-lr 1.5e-4 --no-grad-ckpt --seed 30
python evaluation/v29_train.py P --arm e5-12l-distill --backbone e5-small --profile v29_partial --init-arm e5-12l-scale --teacher P/teachers/v20_spans.jsonl --epochs 1 --encoder-lr 1.5e-5 --head-lr 1.5e-4 --no-grad-ckpt --seed 30
python evaluation/v29_train.py P --arm xlmr-12l-scale --backbone xlmr-base --profile v29_complete --epochs 1 --batch-size 16 --grad-accum 2 --encoder-lr 3e-5 --head-lr 3e-4
python evaluation/v29_dev.py P --arm <ARM>
python evaluation/v29_export.py P --arm <ARM>
python evaluation/v29_eval.py files P --arm <ARM> --runtime R
python evaluation/v29_eval.py load P --arm <ARM> --runtime R
python evaluation/v29_report.py P docs/quality/ml/v29-20261230
```

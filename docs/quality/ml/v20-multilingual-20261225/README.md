# PrivacyGuard V20 Multilingual ORGANIZATION Recognition Study (2026-12-25)

**Release:** `1.39.0` · **Policy:** `detection.v40` · **Shipped model:** `xlmr-base-l12-org-v20-20261225` (`ner-org`, `FacebookAI/xlm-roberta-base@12`, MIT, threshold `0.75`, SHA-256 `224c390d3ee507ce8dd9daa1e5b48b2433a1d108e2c80d4a1e841764fc5b06bc`)

Retains shipped `ner-kk` (`e5-small-l12-kk-org-v15-20261222`, `04d22172…`, threshold `0.80`), `ner-person` (`e5-small-person-v8-prec-20261216`, `2a977718…`), `ner-kk-person` (`e1ab29bc…`), deterministic rules (verified 100% byte-identical across 37,032 scans), and V17 document-level repeat propagation & linking.

---

## 1. Root-Cause Failure Analysis (Baseline V18 / `1.38.1`, `bdf6481`)

Admissible development diagnostics on `factrueval-2016`, `tab-echr-dev`, `uner-en-ewt-dev`, `wnut17-dev`, `kaznerd-valid`, `kk-fresh-dev-ai-20261217`, and `kk-v16-biz-dev-ai-20261222` identified four primary drivers of residual `ORGANIZATION` mentions in V18 `ner-org` (`intfloat/multilingual-e5-small@12` @ `0.80`):

1. **Missing model proposals & sub-threshold suppression:** the majority of misses on RU/EN general, legal, and social text had either no overlapping proposal from `e5-small@12` or a sub-`0.80` score.
2. **Under-utilized admissible Russian supervision:** V18 omitted the admissible Russian Wikipedia partial `-100` corpora (`wikiner-ru-wp3`, `wikiann-ru-train`) from training, oversampled positives (60%) and repeated `tab-echr-train` 2×, while `ru-ai-complete-v3` contained only 630 `LOCATION` mentions across 98k Russian segments, driving `LOCATION`/`ORGANIZATION` confusion.
3. **Capacity ceiling of `e5-small@12` (hidden size 384):** controlled ablation on identical V20 data showed `FacebookAI/xlm-roberta-base@12` (hidden size 768, MIT) outperformed `e5-small@12` by `+2.3 to +6.6 pp` F1 across RU and EN development cohorts.
4. **Boundary truncation and mixed-language Kazakh/Russian/Latin segments:** non-Kazakh `ner-org` also runs on Kazakh documents with embedded Latin or Russian organization cues (D-55), so upgrading `ner-org` directly improves mixed-language Kazakh business disclosures as well.

---

## 2. Fresh Isolated Confirmation Cohorts (`QR-15`, `ai-annotation-v3`)

Three strictly publisher/document-disjoint E1-AI confirmation cohorts (60 documents total) were collected via `evaluation/v20_confirm_intake.py`, passed calibrated `ai-annotation-v3` gates (`v20-{kk,ru,en}-{cal,ann}.json`), registered in `evaluation/datasets.json` (94 datasets total, `role: "held_out"`), and verified by register-wide `contamination-scan.v3` (`v20-scan-audit.json`, `protected_fingerprint = 4ad7f8ad092933377a6a57ba0bdd20b6940c3bb45edff27e7830cfb381122daf`, 951,364 learning texts):

| Cohort | Source | Docs (eligible) | Gold ORG | Gold PER | SHA-256 |
| --- | --- | ---: | ---: | ---: | --- |
| `kk-v20-confirm-e1ai-20261225` | KASE KK disclosures (`1579937..1579999`) | 20 (12) | 189 | 3 | `2b73d064…` |
| `ru-v20-confirm-e1ai-20261225` | KASE RU disclosures (`1577935..1577994`) | 20 (9) | 233 | — | `55ca3fe8…` |
| `en-v20-confirm-e1ai-20261225` | U.S. FTC press releases (Public Domain) | 20 (14) | 416 | 50 | `a6f61980…` |

All three confirmation cohorts remained untouched until candidate architecture and threshold selection on development data was frozen.

---

## 3. Unified Corpus, Training & Candidates

The leakage-checked V20 unified learning corpus (`corpus-inventory.json`, archived at `datasets/processed/v20-unified-corpus-20261225.tar.gz`, 52.76 MB, SHA-256 `1f7e6f1ee22f6813…`) was prepared against all 94 registered datasets via `evaluation/v18_corpus.py prepare`.

| Candidate | Base / Hardware | Training Summary | Decision |
| --- | --- | --- | --- |
| **`xlmr-base-l12-org-v20-20261225`** | `FacebookAI/xlm-roberta-base@12` (MIT) · **Google Colab Tesla T4 GPU** | 3 epochs, natural-ratio RU+EN+KK complete + partial `-100` (`wikiner-ru-wp3` 20k, `wikiann-ru-train` 10k, `ruslawod-09` 6k, `opennyai-legal` 4k), `unglue-v1`. ONNX `int8-embeddings-per-row-latin-cyrillic` + FP16 linear weights (`Cast(FP32)`) + bit-exact `[V, 768] -> 2x[V, 384]` embedding split into `<89 MB` shards (`290.84 MB` total, `+154.1 MB` vs V18 ≤ 250 MB QR-07 budget, `99.79%` parity `37,148/37,227`). | **SHIPPED** (`@0.75`, `QR-07 PASS`) |
| `e5-small-l12-org-v20-ctrl-20261225` | `intfloat/multilingual-e5-small@12` (MIT) · Local RTX 3050 GPU | Control arm on identical V20 data (2 epochs, `sha256 = c08de0a9…`). Trailed XLM-R on dev (`FactRuEval` 0.8020 vs 0.8679; `tab-echr-dev` 0.8321 vs 0.8748; `uner-en-ewt-dev` 0.7020 vs 0.7246). | `rejected` (dev screen) |
| `e5-small-l12-kk-org-v20-20261225` | `intfloat/multilingual-e5-small@12` (MIT) · Local RTX 3050 GPU | Kazakh-focused `v20-e5-kk-org-l12` (121,418 rows: 91,442 KK incl. `kk-v16-biz-train-ai-20261222` + 12,644 RU + 17,332 EN, 2 epochs, ONNX parity `99.67%`, `sha256 = 8e833284…`). Regressed vs shipped V15 `ner-kk` on `kk-fresh-dev-ai-20261217` (F1 `0.6928` vs `0.7108`, full `67.44%` vs `69.24%`, 308 vs 291 resid) and `kk-v16-biz-dev-ai-20261222` (F1 `0.9838` vs `0.9863`, FP/1k `0.72` vs `0.41`). | `rejected` (dev screen; V15 `ner-kk` retained) |

---

## 4. Frozen Single-Shot Confirmation & Regression (`V18@0.80` vs `V20-XLMR@0.75`)

E1, E1-AI, and R2 cohorts are reported strictly separately. E1-AI cohorts disclose potential shared teacher correlation under `QR-15`.

### 4.1 Fresh Isolated V20 E1-AI (`confirm-v18-e1ai.json` vs `confirm-v20-xlmr-e1ai.json`)

| Cohort | V18 ORG F1 → V20 | V18 exF1 → V20 | V18 Full → V20 | V18 Resid → V20 | V18 FP/1k → V20 | PERSON |
| --- | --- | --- | --- | --- | --- | --- |
| `ru-v20-confirm-e1ai-20261225` | `0.9282 → 0.9560` (`+2.78 pp`) | `0.8508 → 0.8901` | `88.17% → 91.40%` | `11 → 8` | `2.28 → 1.14` (`-50%`) | — |
| `en-v20-confirm-e1ai-20261225` | `0.9401 → 0.9457` (`+0.56 pp`) | `0.8491 → 0.8566` | `91.79% → 92.86%` | `23 → 20` | — | `100%` |
| `kk-v20-confirm-e1ai-20261225` | `0.7806 → 0.8445` (`+6.39 pp`) | — | P `0.7719 → 0.8468`, R `0.7895 → 0.8421` | — | `7.25 → 4.92` (`-32%`) | — |

### 4.2 Human-Verified E1 (`confirm-v18-e1.json` vs `confirm-v20-xlmr-e1.json`)

| Cohort | V18 ORG F1 → V20 | V18 exF1 → V20 | V18 Full → V20 | V18 Resid → V20 | V18 FP/1k → V20 | PERSON Full |
| --- | --- | --- | --- | --- | --- | --- |
| `uner-en-ewt-test` | `0.7211 → 0.7337` | `0.6572 → 0.6878` | `62.62% → 64.49%` | `120 → 114` | `2.83 → 2.52` | Preserved |
| `uner-ru-pud-test` | `0.5212 → 0.5268` (P `0.5603 → 0.5952`) | `0.3723 → 0.3810` | `51.65% → 50.92%` | `132 → 134` | `9.76 → 8.96` | Preserved |
| `wnut17-test` | `0.4237 → 0.4825` (`+5.88 pp`) | `0.3925 → 0.4510` | `31.74% → 44.78%` (`+13.04 pp`) | `157 → 127` | `2.25 → 4.83` (P `0.7473 → 0.5562`) | `48.25% → 49.18%` |

### 4.3 R2 Business & Legal Reference (`confirm-v18-r2.json` vs `confirm-v20-xlmr-r2.json`)

| Cohort | V18 ORG F1 → V20 | V18 exF1 → V20 | V18 Full → V20 | V18 Resid → V20 | V18 FP/1k → V20 |
| --- | --- | --- | --- | --- | --- |
| `cuad-contracts` | `0.7869 → 0.8471` (`+6.02 pp`) | P `0.7257 → 0.8077` | `83.33% → 83.33%` | Unchanged | `12.10 → 7.43` (`-38.6%`) |
| `ru-v18-biz-confirm` | `0.8247 → 0.9091` (`+8.44 pp`) | `0.7835 → 0.9091` | `88.89% → 100.00%` | `→ 0` | `25.97 → 19.48` |
| `kk-v18-biz-confirm` | `0.8375 → 0.8913` (`+5.38 pp`) | — | `88.89% → 98.15%` | `6 → 1` | `14.04 → 12.64` |
| `en-v18-biz-confirm` | — | — | `98.65% → 100.00%` | `→ 0` | PER `100%` |

---

## 5. Installed Verification, E2E, Performance & Honest Limitations

- **Deterministic rules:** verified 100% byte-identical vs `bdf6481` via `evaluation/detection_snapshot.py --rules-only` (`37,032` scans).
- **Installed AppContainer E2E (`e2e-v20-installed-1.39.0.json`):** all `60 / 60` fresh V20 confirmation documents (20 KK, 20 RU, 20 EN; 184 KB total) extracted, protected, SR-04 verified (`60 / 60` `complete=true`, structural write/restoration integrity only — not semantic completeness), and restored byte-exact (`60 / 60`) in `151.5 s`.
- **Full test suite:** `1,246 passed, 0 failed, 0 skipped` (`pytest -q -ra --require-no-skips -m "not docker_worker"`) against a fresh `installer/install.ps1` scratch installation. The 14 Docker worker tests are `NOT_VERIFIED` locally (Docker daemon not running).
- **QR-10 interleaved AppContainer load (`load-qr10-1.39.0.json`, clean `bdf6481` vs `3f178a6`, 3 interleaved rounds per fixture):**
  - `--prose 5`: analyze `1.46 → 1.66 s` (`1.14×`), model load `1.37 → 2.09 s` (`≤ 5 s`), peak RSS `854 → 1,231 MiB` (`+377 MiB`).
  - `--prose 200`: analyze `24.43 → 35.19 s` (`1.44× ≤ 2.0×`), model load `1.35 → 2.03 s` (`≤ 5 s`), peak RSS `1,227 → 1,635 MiB` (`+408 MiB ≤ 600 MiB`).
  - `--kazakh 100`: analyze `1.17 → 1.21 s` (`1.03×`), model load `1.34 → 2.01 s` (`≤ 5 s`), peak RSS `798 → 1,166 MiB` (`+368 MiB`).
  - Installed directory size delta: `907.81 → 1,049.92 MB` (`+135.53 MiB ≤ 250 MiB`). All runs `complete=true`, `restored_equal=true`, identical `rule_inventory_sha256`.
- **Disclosed limitations:**
  1. `wnut17-test` (informal social media English) trades precision (`0.7473 → 0.5562`, FP/1k `2.25 → 4.83`) for a `+13.04 pp` gain in full organization protection (`31.74% → 44.78%`, `-30` residuals) and `+5.88 pp` F1.
  2. `uner-ru-pud-test` improves precision (`0.5603 → 0.5952`), F1 (`0.5212 → 0.5268`), exact F1 (`0.3723 → 0.3810`), and FP/1k (`9.76 → 8.96`), with 2 additional residual mentions (`132 → 134`, `51.65% → 50.92%`).
  3. Independent human-annotated E1 business/legal confirmation remains `NOT_EVALUATED`. E1-AI cohorts may share teacher correlation under `QR-15`.

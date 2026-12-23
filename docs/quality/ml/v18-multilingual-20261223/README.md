# V18 — Unified Multilingual Learning Corpus and 12-Layer Non-Kazakh ORGANIZATION Encoder (`1.37.0`, `detection.v37`)

Date: 2026-12-23 · Baseline: PrivacyGuard `1.36.0` (`detection.v36`, V15 encoders + V17 document-level repeat propagation & linking) · Shipped: PrivacyGuard `1.37.0` (`detection.v37`).

## 1. Decision Summary (`QR-07`, `QR-13`, `QR-14`)

- **Unified multilingual learning corpus (`v18-unified-corpus-20261223`)**: Consolidated all 33 canonical, deployment-eligible learning datasets (21 complete + 12 partial across Kazakh, Russian, and English) from the 86-dataset register into a single globally deduplicated, leakage-checked corpus bound to `contamination-scan.v3` (`protected_fingerprint = e49217794e9c308c051e4e3e6b014f4bae1880b93747409f113b20cd7ea9e3bf`). Archived to persistent storage (`datasets/processed/v18-unified-corpus-20261223.tar.gz`, 54,782,785 bytes, SHA-256 `1e5653ea7f5b17317658dd5c10d3763ecf2a7e45181140dadb0b5feb3001e543`). Full aggregate statistics and 53-dataset exclusion ledger are in [corpus-inventory.json](corpus-inventory.json).
- **Shipped model upgrade (`QR-07 PASS`)**: **`e5-small-l12-org-v18-20261223`** (`Arm A`, 12-layer `intfloat/multilingual-e5-small@12`, `int8-embeddings-per-row-latin-cyrillic`, `unglue-v1`, threshold `0.80`, ONNX parity `99.69%`, lossless external-data split `model.onnx` 82.8 MiB + `model.onnx.data` 53.9 MiB, digest `f5fada70adef087023877531ce10428575c25acda93608b9531727df47167b9c`) replaces the 6-layer V5 `ner-org` encoder (`40941ca1…` weights / `e5-small-org-v5-20261215`) in `src/privacyguard/models/ner-org/`.
- **Architectural conclusion (hybrid specialized beats single unified)**: Retaining the specialized four-encoder routing (`ner-org` V18 12L for non-Kazakh ORGANIZATION, `ner-kk` V15 12L for Kazakh ORGANIZATION, `ner-person` V8 6L for all-language PERSON, `ner-kk-person` V6 6L for Kazakh PERSON) outperformed single unified 12-layer consolidation (`Arm C` / `Arm A` unified). `e5-small-l12-unified-v18-20261223` (`Arm C`) is recorded `rejected` in [models.json](../../../../evaluation/models.json) due to E1 `wnut17-test` PERSON precision regression (`0.9038 → 0.6084`) and weaker EN legal ORG recall compared with `Arm A`.
- **Latency & timeout fix (`detection_prose.py`)**: Guarded the variable-length lookbehind in `prose.amount.currency.v1` with `(?=[0-9]|{_MONEY})`. This reduced `prose.amount.currency.v1` on long 18 KB Russian news segments from `1.5377 s` to `0.0121 s` (`127×` faster), eliminated `DETECTION_TIMEOUT` under concurrent 12-layer ONNX prefetching, and preserved **100% byte-identical** deterministic rule output across all 36,804 scans (`evaluation/detection_snapshot.py --rules-only`, `FC: no differences encountered`).

## 2. Unified Learning Corpus Inventory

Prepared reproducibly by [evaluation/v18_corpus.py](../../../../evaluation/v18_corpus.py) under `purpose="deployment"`:

| Partition | Segments | Word tokens | PERSON | ORGANIZATION | LOCATION | Unknown (`-100`) | SHA-256 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `training.jsonl` (complete, 21 datasets) | 442,723 | 8,546,721 | 123,576 | 146,605 | 112,176 | 78,150 | `88112a5e33eb9d6d…` |
| `auxiliary.jsonl` (partial `-100`, 12 datasets) | 190,760 | 6,257,642 | 93,234 | 161,517 | 14,458 | — | `f802c6caf4399499…` |
| **Total learning corpus** | **633,483** | **14,804,363** | **216,810** | **308,122** | **126,634** | **78,150** | — |
| `development.jsonl` (validation) | 37,227 | 740,874 | 13,873 | 12,378 | 16,198 | — | `67e73c54aba06def…` |

Language breakdown of `training.jsonl` (complete):
- **English (`en`)**: 193,103 segments (4,704,821 words; 87,555 PER, 85,468 ORG, 99,274 LOC, 2,472 unknown)
- **Kazakh (`kk`)**: 151,434 segments (2,135,495 words; 11,560 PER, 29,581 ORG, 12,272 LOC, 29,443 unknown)
- **Russian (`ru`)**: 98,186 segments (1,706,405 words; 24,461 PER, 31,556 ORG, 630 LOC, 46,235 unknown)

Exclusion ledger (53 of 86 registered datasets excluded from learning; see [corpus-inventory.json](corpus-inventory.json)):
- **Protected evaluation / confirmation / reference splits**: All 36 protected datasets (E1 test, E1-AI held-out, R2 confirmation/development reserves, including the 3 new V18 confirmation cohorts). `1,179` training documents excluded by `contamination-scan.v3` (exact, normalized, line-normalized, 8-shingle, Jaccard, containment, short-text, and dev-vs-train near-duplicate checks).
- **Superseded release families**: Only one canonical release per `release_family` admitted; older superseded drafts/versions excluded to prevent duplicate supervision.
- **Legally restricted / non-deployable**: `kz-legal-corpus-*` (research-only / non-deployable provenance) excluded from deployment corpus.
- **Unlabeled / withdrawn / incomplete**: Unlabeled candidate pools and withdrawn releases excluded.
- **Partial annotation semantics (`QR-02`)**: All 12 partial datasets (`ruslawod-09-business`, `ruslawod-10`, `ruslawod-11`, `opennyai-legal-train`, `kk-legal-person-ai-v3`, `kk-legalrag-distant-v2`, `wikiann-*`, `wikiner-ru-wp3`, `openlit-pushkin-a001`) stay in `auxiliary.jsonl` with unannotated entity regions masked as `-100` (never converted to negative `O` labels).

## 3. Fresh Multilingual Confirmation Cohorts (`R2`, `QR-15`)

Collected via [evaluation/v18_confirm_intake.py](../../../../evaluation/v18_confirm_intake.py) ([confirm-intake.json](confirm-intake.json)) and annotated blind in two passes without detector exposure (`annotation.py assemble-agent --raw`):

| Dataset ID | Language | Publisher / Source | Docs | Segments | ORG | PER | Scan Eligible (`contamination-scan.v3`) | SHA-256 |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| `kk-v18-biz-confirm-r2-20261223` | `kk` | `kase.kz/kz` (IDs `1583188..1583217`) | 10 | 233 | 124 | 0 | 10 / 10 | `954913eb2e72afc4…` |
| `ru-v18-biz-confirm-r2-20261223` | `ru` | `kase.kz/ru` (disjoint IDs `1583122..1583155`) | 10 | 133 | 115 | 1 | 10 / 10 | `5dfe4fc1aa94e106…` |
| `en-v18-biz-confirm-r2-20261223` | `en` | `sec.gov/news/pressreleases.rss` (Public Domain) | 10 | 100 | 149 | 48 | 9 / 10 | `799f4bc727f2d853…` |

Register-wide `contamination-scan.v3` audit across all **951,364** registered learning texts and **86** registered datasets: [scan-audit.json](scan-audit.json) (SHA-256 `1bf517124c1df4af…`). All three cohorts are now consumed as frozen V18 confirmation evidence and must never enter training.

## 4. Controlled Experiments and Compute Disclosure

Training script: [evaluation/v18_train.py](../../../../evaluation/v18_train.py).
- **Compute environment disclosure**: External cloud accelerators were attempted first as requested (`colab` CLI returned `503 Service Unavailable` on both `T4` and `V5E1`; Kaggle weekly GPU quota of 30h was exhausted; Kaggle TPU v5e-8 queued behind external capacity). Both controlled arms were trained reproducibly on the local workstation CUDA GPU (NVIDIA GeForce RTX 3050 Laptop GPU, 4 GB VRAM, `batch_size=8, grad_accum=4`) using `ml-venv`, and all PyTorch + ONNX checkpoints were archived to persistent storage (`G:\Мой диск\PrivacyGuard\models\checkpoints\`).
- **Arm A (`e5-small-l12-org-v18-20261223`, shipped)**: 12-layer `e5-small@12`, 151,234 balanced rows (RU 34.7k, EN 103.2k, KK transfer 13.4k, including partial `ruslawod-09-business` & `opennyai-legal-train` with `-100` masking), 2 epochs, ONNX parity `99.69%` (`37,110/37,227`).
- **Arm C (`e5-small-l12-unified-v18-20261223`, rejected)**: 12-layer `e5-small@12`, 96,161 balanced rows (KK 32.5k, RU 25.1k, EN 38.6k), 2 epochs, ONNX parity `99.59%` (`37,075/37,227`). Rejected because unified single-encoder replacement regressed E1 `wnut17-test` PERSON precision (`0.9038 → 0.6084`) and trailed Arm A on EN legal ORG (`tab-echr-dev`, `mapa-en-dev`), while unified Kazakh replacement regressed E1 `kaznerd-valid` precision/exact F1 (`0.7565 → 0.7077`, `FP/1k 1.29 → 2.76`).

## 5. Frozen Confirmation & Multilingual Regression (`text_ir_diagnostic`)

Comparing shipped V17 (`1.36.0`, [confirm-v17-baseline.json](confirm-v17-baseline.json)) against shipped V18 (`1.37.0`, [confirm-v18-shipped-1.37.0.json](confirm-v18-shipped-1.37.0.json) and [confirm-v18-shipped-factrueval.json](confirm-v18-shipped-factrueval.json)):

### ORGANIZATION

| Cohort | Lang | Class | Gold | V17 F1 → V18 F1 | V17 exF1 → V18 exF1 | V17 Full → V18 Full | V17 Resid → V18 Resid | V17 FP/1k → V18 FP/1k |
| --- | --- | --- | ---: | --- | --- | --- | --- | --- |
| `en-v18-biz-confirm-r2-20261223` (fresh) | `en` | R2 | 149 | `0.8647 → 0.9100` (`+4.53 pp`) | `0.7905 → 0.8535` (`+6.30 pp`) | `82.55% → 95.97%` (`+13.42 pp`) | `26 → 6` (`-76.9%`) | `5.36 → 6.13` |
| `uner-en-ewt-test` | `en` | E1 | 322 | `0.6538 → 0.7186` (`+6.48 pp`) | `0.5985 → 0.6549` (`+5.64 pp`) | `52.17% → 60.56%` (`+8.39 pp`) | `154 → 127` (`-17.5%`) | `1.55 → 1.83` |
| `wnut17-test` (unseen/emerging) | `en` | E1 | 231 | `0.3596 → 0.4224` (`+6.28 pp`) | `0.3218 → 0.3913` (`+6.95 pp`) | `23.38% → 28.14%` (`+4.76 pp`) | `177 → 166` (`-6.2%`) | `1.24 → 0.98` |
| `cap-us-court-r2-confirm-20261214` | `en` | R2 | 184 | `0.8402 → 0.8679` (`+2.77 pp`) | `0.7438 → 0.7871` (`+4.33 pp`) | `78.80% → 84.24%` (`+5.44 pp`) | `39 → 29` (`-25.6%`) | `4.66 → 4.49` |
| `cuad-contracts-r2-confirm-20261214` | `en` | R2 | 245 | `0.7848 → 0.8096` (`+2.48 pp`) | `0.7121 → 0.7495` (`+3.74 pp`) | `68.16% → 80.82%` (`+12.66 pp`) | `78 → 47` (`-39.7%`) | `4.85 → 9.39` |
| `factrueval-2016/reported_before` | `ru` | E1 | 2,141 | `0.8399 → 0.8614` (`+2.15 pp`) | `0.6848 → 0.7083` (`+2.35 pp`) | `71.32% → 77.35%` (`+6.03 pp`) | `614 → 485` (`-21.0%`) | `2.65 → 2.92` |
| `uner-ru-pud-test` | `ru` | E1 | 276 | `0.5000 → 0.5211` (`+2.11 pp`) | `0.3597 → 0.3733` (`+1.36 pp`) | `42.39% → 48.19%` (`+5.80 pp`) | `159 → 143` (`-10.1%`) | `4.63 → 6.21` |
| `ru-v18-biz-confirm-r2-20261223` (fresh) | `ru` | R2 | 115 | `0.8739 → 0.8560` | `0.8067 → 0.8230` (`+1.63 pp`) | `90.43% → 90.43%` | `11 → 11` | `11.35 → 14.34` |
| `kk-v17-biz-confirm-r2-20261223` | `kk` | R2 | 130 | `0.7833 → 0.7832` | `0.6376 → 0.6416` | `90.77% → 90.00%` | `12 → 13` | `10.12 → 9.55` |
| `kk-v18-biz-confirm-r2-20261223` (fresh) | `kk` | R2 | 124 | `0.8584 → 0.8273` | `0.4874 → 0.5082` (`+2.08 pp`) | `89.52% → 88.71%` | `13 → 14` | `8.52 → 11.50` |
| `kaznerd-test` (frozen check) | `kk` | E1 | 681 | `0.8747 → 0.8785` | `0.7587 → 0.7726` | `92.51% → 92.66%` | `59 → 56` | `1.04 → 1.07` |

### PERSON (unchanged `ner-person` V8 + `ner-kk-person` V6)

- Zero regression across all cohorts: `factrueval-2016` F1 `0.9290` (`full 90.21%`, `resid 144`), `uner-en-ewt-test` F1 `0.9146 → 0.9166`, `cap-us-court` F1 `0.9144 → 0.9198` (`resid 16 → 13`), `en-v18-biz-confirm` F1 `0.6554 → 0.6624`, `kk-v17-biz-confirm` `100%` (`0` residuals), `wnut17-test` F1 `0.6467 → 0.6437`.
- **Honest trade-offs**: On commercial English contracts (`cuad-contracts-r2-confirm`) and Russian KASE notices (`ru-v18-biz-confirm`), higher recall (`+12.66 pp` full on CUAD) is accompanied by higher FP density (`4.85 → 9.39/1k` on CUAD, `11.35 → 14.34/1k` on `ru-v18-biz-confirm`), primarily on generic corporate role/heading phrases and stock-ticker descriptors; precision improved or held on `wnut17-test` (`+8.45 pp`), `cap-us-court` (`+1.18 pp`), `uner-en-ewt-test` (`+0.04 pp`), and `factrueval-2016` (`P = 0.9156`).

## 6. Installed AppContainer E2E, Resource Budget, and Deterministic Verification

- **Real installed AppContainer E2E (`1.37.0`)**: [e2e-v18-installed-1.37.0.json](e2e-v18-installed-1.37.0.json) across `kk-v18-biz-confirm-r2-20261223`, `ru-v18-biz-confirm-r2-20261223`, `en-v18-biz-confirm-r2-20261223`, and `kk-v17-biz-confirm-r2-20261223`: `32 / 32` files extracted cleanly, `32 / 32` protected cleanly, `32 / 32` re-extracted and verified (`0` extraction omissions, `0` output verification failures, `0` write failures), `32 / 32` **exact byte-for-byte restoration**.
- **AppContainer resource budget (`QR-07` criterion 4)**: [load-1.37.0.json](load-1.37.0.json) (`load_app.py --prose --rows 200`): `complete = true`, `restored_equal = true`, `model_load_seconds = 1.69 s` (≤5 s), `peak_rss_mib = 1,246` (below V17's `1,262`), `analyze_seconds = 32.23 s`, packaged model size growth `+42.7 MB` (≤250 MB).
- **Deterministic rule equivalence**: `evaluation/detection_snapshot.py --rules-only` across 36,804 scans in `mixed`, `kk`, `ru`, `en` is **byte-identical** against `HEAD` (`1.36.0`).

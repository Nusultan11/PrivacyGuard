# Kazakh Business-Document Recognition & Privacy Protection Study V16 (`kk-org-v16-20261222`)

**Decision:** **RETAIN V15 (`e5-small-l12-kk-org-v15-20261222`, `1.35.0`, `detection.v35`)**. All four V16 candidate encoders are recorded as `rejected` in `evaluation/models.json`. V16 delivers authentic, leakage-audited Kazakh business-document corpora, a fresh publisher-disjoint business confirmation reserve, real AppContainer original-file E2E measurements, and correction of V15 documentation discrepancies.

## 1. Authentic Kazakh Business-Document Intake (`intake.json`, `evaluation/kk_v16_intake.py`)

Collected authentic, human-written Kazakh business documents across strictly publisher-disjoint partitions and scanned against all 249,124 registered Kazakh texts (`contamination-scan.v3`):

| Partition | Dataset ID | Role / Evidence | Sources (publisher-disjoint) | Docs | Segments | Gold / Annotated Mentions |
| --- | --- | --- | --- | --- | --- | --- |
| Training | `kk-v16-biz-train-ai-20261222` | `training`, `deployable_training: true` (`E1-AI`) | `kdb.kz` (68), `kmg.kz` (68), `goszakup.gov.kz` (16) | 152 | 1,503 | 2,155 ORG (278 beyond V15; 1,769 cross-family GLiNER+encoder), 278 PER, 758 neg segs, 4,203 masked uncertain |
| Development | `kk-v16-biz-dev-ai-20261222` | `development` (`E1-AI`) | `kegoc.kz` (40) | 40 | 409 | 403 ORG, 49 PER, 406 masked uncertain |
| Confirmation reserve | `kk-v16-biz-confirm-r2-20261222` | `reference` (`R2`, two-pass self-verified without detector exposure) | `baiterek.gov.kz` (13), Beeline Kazakhstan private-sector public contracts (2 PDFs via AppContainer) | 15 (14 leakage-eligible) | 506 | 191 ORG, 56 PER |

- **Register-wide leakage audit (`scan-audit.json`):** `contamination-scan.v3`, `status: complete`, `0` incomplete sources, `protected_fingerprint: 02a2f4fffc5d1fa5a7ee0f0624012c92556efa192ab8e947fcd5ed742f01908a`; 14/15 confirmation documents eligible (1 excluded by `near_duplicate_containment`), all prior protected partition counts unchanged.
- **Shared-teacher disclosure (`teacher-calibration.json`, `QR-15`):** `evaluation/kk_v16_annotate.py` calibrated 3-family consensus (`gliner-multi-v2.1` + KazNERD 3-encoder ensemble + `detection.v35`) with business-domain boundary refinement (quotes, full/compound Kazakh legal forms, generic contract role demotion to `-100`) on `kk-fresh-dev-r2-20261217`: overlap P `0.9178`, R `0.8216`, F1 `0.8670`, exact F1 `0.7217`, `fn_sup: 0.0456` (**PASS**). Because `detection.v35` participated as a teacher on `kk-v16-biz-dev-ai-20261222`, that partition was excluded from unbiased V15 vs V16 candidate selection.
- **Limitation:** Private-sector signed bilateral Kazakh contracts remain largely non-public; private-sector coverage in this release consists of public adhesion telecom agreements (`beeline.kz` PDFs/DOCX) alongside state-owned corporate disclosures (`kdb.kz`, `kmg.kz`, `kegoc.kz`, `baiterek.gov.kz`) and procurement guarantees (`goszakup.gov.kz`).

## 2. Real Original-File AppContainer E2E Measurements (`e2e-baseline-v15.json`, `e2e-biz-confirm-v15.json`)

Kept strictly separate from `text_ir_diagnostic` scoring; executed on a fresh scratch installation of `1.35.0` (`detection.v35`) through the real AppContainer worker (`extract -> detect -> policy -> link -> protect -> re-extract -> verify -> restore`):

- **8 original multi-format Kazakh business files (`e2e-baseline-v15.json`):**
  - 2 DOCX (`beeline_device_agreement_kk_ru.docx`, `goszakup_price_offers_guarantee_2025.docx`), 1 XLSX (`kdb_ofp_osd_2026_kaz.xlsx`), 2 PDFs (`beeline_zhariya_shart_kk.pdf`, `kdb_catalog_projects_kaz.pdf`): enforced SR-05 verified TXT export with 0 errors.
  - 3 complete Kazakh PDFs (`beeline_internet_zhariya_shart_kk.pdf`, `beeline_partner_code_kk.pdf`, `beeline_partner_data_notice_kk.pdf`): triggered SR-04 fail-closed `OUTPUT_UNVERIFIED` rather than releasing unverified PDF output.
- **16 prior gold-annotated Kazakh TXT documents (`e2e-baseline-v15.json`, `kk-adilet-r2-20261204` + `kk-confirm-news-r2-20261221`):** `104 / 121` (`85.95%`) verified hidden in re-extracted output (15 detection misses, 2 boundary under-coverage, 0 repeat misses, 0 write/verify failures), `16 / 16` exact restoration.
- **15 fresh business confirmation TXT documents (`e2e-biz-confirm-v15.json`, `kk-v16-biz-confirm-r2-20261222`, 247 gold PERSON+ORG mentions):**
  - `15 / 15` complete extraction, protection, re-extraction, and **exact restoration (`100%`)**; `0` extraction omissions, `0` policy unmasked, `0` write/verify failures.
  - **`224 / 247` (`90.69%`)** verified hidden in re-extracted output; `12 / 15` zero-leakage documents (`document_leakage_rate: 0.2000`).
  - **23 residual mentions in output:** `1` detection miss, `1` boundary under-coverage, and **`21` repeat detection misses** (`91.3%` of residuals — inflected/variant repeats in long contracts not caught by repeat propagation).

## 3. Candidate Training & Development Selection (`development.json`)

Four `intfloat/multilingual-e5-small@12` candidates were trained on Colab T4 (`corpus-v16`, `corpus-prepare.json`), exported to `int8-embeddings-per-row-latin-cyrillic` ONNX (parity `99.39%–99.49%` on 37,228 dev rows), and archived in persistent storage (`models/checkpoints/kk-org-v16-20261222/`):

| Model | E1 `kaznerd-valid` (full / resid / F1) | E1-AI `kk-fresh-dev-ai` (full / resid / exF1) | R2 `kk-fresh-dev-r2` (full / resid / F1 / P / fp1k / docLeak) | Decision |
| --- | --- | --- | --- | --- |
| **V15 (shipped @ `0.80`)** | `0.9012 / 75 / 0.8560` | `0.6892 / 294 / 0.3040` | `0.7801 / 53 / 0.8748 / 0.9052 / 3.47 / 0.6957` | Baseline |
| **Arm 1 (`v16-l12-biz-balanced` @ `0.80`)** | **`0.9078 / 70`** `/ 0.8454` | **`0.7030 / 281`** `/ 0.3097` | **`0.8216 / 43 / 0.8810`** `/ 0.8952 / 3.78 /` **`0.6087`** | Frozen for confirmation |
| Arm 2 (`v16-l12-biz-highprec` @ `0.85`) | `0.8893 / 84 / 0.8431` | `0.7008 / 283 / 0.3158` | `0.8008 / 48 / 0.8873 / 0.9224 / 2.68 / 0.6957` | Rejected on dev |
| Arm 3 (`v16-l12-joint-biz4x` @ `0.80`) | `0.9012 / 75 / 0.8530` | `0.6966 / 287 / 0.3037` | `0.7967 / 49 / 0.8643 / 0.8739 / 4.73 / 0.6522` | Rejected on dev |
| Arm 4 (`v16-l12-biz-3x-o105` @ `0.80`) | — | — | `0.8091 / 46 / 0.8735 / 0.8798 / 4.41 / 0.6957` | Rejected on dev |

## 4. Frozen Single-Shot Confirmation (`QR-07` — RETAIN V15)

Evaluated once after freezing `Arm 1 (v16-l12-biz-balanced) @ 0.80` (`model_sha256: d8e82a31…`, `text_ir_diagnostic` mode):

| Cohort (Evidence) | Metric | Shipped **V15** | Frozen **V16 Arm 1 @ 0.80** | Delta |
| --- | --- | --- | --- | --- |
| **`kk-v16-biz-confirm-r2-20261222`** (`real_data.py`, 14 leakage-eligible docs, 156 ORG, 52 PER) | ORG Overlap P / R / F1 | `0.6533` / `0.9679` / `0.7801` | `0.6282` / `0.9679` / `0.7619` | `-2.51` / `0.00` / **`-1.82 pp`** |
| | ORG Fully protected / Residual / Doc leakage | `94.23%` / `9` / `28.57%` | `95.51%` / `7` / `21.43%` | `+1.28 pp` / `-2` / `-7.14 pp` |
| | **Unseen ORG (`n=35`)** full / overlap R | **`94.29%`** / **`97.14%`** | `91.43%` / `91.43%` | **`-2.86` / `-5.71 pp`** |
| | Seen ORG (`n=121`) full / overlap R | `94.21%` / `96.69%` | `96.69%` / `98.35%` | `+2.48` / `+1.66 pp` |
| | Full 15-doc `doc_quality.py` ORG P / F1 / FP/1k | `0.6856` / `0.8047` / `10.02` | `0.6606` / `0.7872` / `11.23` | `-2.50` / `-1.75 pp` / `+1.21` |
| **`kaznerd-test`** (E1 `reported_before`, 10,769 evaluated of 11,307 rows, 681 ORG, 1,032 PER) | ORG Overlap F1 / Exact F1 | **`0.8732`** / **`0.7545`** | `0.8645` / `0.7447` | **`-0.87` / `-0.98 pp`** |
| | ORG Fully protected / Residual / Doc leakage | **`92.66%`** / **`50`** / **`8.24%`** | `91.78%` / `56` / `9.06%` | **`-0.88 pp` / `+6` / `+0.82 pp`** |
| | Unseen ORG (`n=141`) full / overlap R | `75.18%` / `81.56%` | `76.60%` / `83.69%` | `+1.42` / `+2.13 pp` |
| | PERSON Overlap F1 / Residuals | `0.9771` / `33` | `0.9767` / `33` | `-0.04 pp` / `0` |
| **`kk-adilet-r2-20261204`** (R2 legal, 24 docs) | ORG Fully protected / Residual / F1 / FP/1k | `83.06%` / `31` / `0.9285` / `0.77` | `92.90%` / `13` / `0.9720` / `0.19` | `+9.84 pp` / `-18` / `+4.35 pp` / `-75%` |
| **`ru-admin-reselect-20261202`** (R2 RU, 120 docs) | ORG F1 / PERSON F1 | `0.8229` / `0.9160` | `0.8229` / `0.9160` | `0.0000` (identical) |

## 5. Unresolved Blockers & Next Engineering Priorities

1. **Business-domain precision / FP density (`10.02 FP/1k` for V15 on `kk-v16-biz-confirm-r2-20261222`):** On authentic Kazakh business documents, V15 already achieves `94.2%–95.3%` full ORG protection and `94.29%` on unseen business organizations, so recall is not the sole bottleneck; false positives on corporate/financial boilerplate, generic contract roles, and product/tariff names dominate error volume and were worsened by upweighting business supervision without stronger negative supervision.
2. **Repeat propagation on inflected Kazakh names in long contracts:** Real AppContainer E2E (`e2e-biz-confirm-v15.json`) revealed that `21 / 23` (`91.3%`) of verified output residuals on the 15 business confirmation documents are missed repeated mentions in long contracts. Improving Kazakh morphological repeat linking/propagation directly reduces real document leakage without increasing NER false positives.
3. **PDF verification gap (`OUTPUT_UNVERIFIED`):** Three complete Kazakh PDF contracts triggered SR-04 fail-closed `OUTPUT_UNVERIFIED` during PDF redaction verification, requiring verified TXT fallback or PDF rendering/re-extraction alignment.

# Kazakh & Mixed-Language Document-Level Repeat Propagation and Entity-Linking Upgrade V17 (`kk-org-v17-20261223`)

**Decision:** **SHIP V17 (`1.36.0`, `detection.v36`)**, retaining all four qualified V15 statistical ONNX encoders (`ner-kk` `04d22172…`, `ner-kk-person` `e1ab29bc…`, `ner-person` `2a977718…`, `ner-org` `9f4672e5…`) unchanged.

V17 resolves the dominant document-level leakage mechanism identified in V16 (`21 / 23` AppContainer E2E output residuals were missed repeated mentions in long Kazakh contracts) by upgrading PrivacyGuard's existing hybrid detection, repeat-propagation (`src/privacyguard/ingestion.py`), Kazakh organization boundary (`src/privacyguard/detection.py`, `src/privacyguard/detection_prose.py`), and entity-linking (`src/privacyguard/linking.py`) modules without adding any parallel subsystem or retraining model weights.

## 1. Root-Cause Classification of V16 Repeat-Propagation & Linking Failures

Reproducing the V15 (`1.35.0`, `detection.v35`) pipeline on historical V16 diagnostics (`kk-v16-biz-confirm-r2-20261222`) and development cohorts (`kk-fresh-dev-r2-20261217`, `kk-adilet-r2-20261204`) isolated four root causes:

1. **Case-variant and hyphen-inflected single-token brand misses (`19 / 21` E2E repeat misses in V16):** `_propagate_document_repeats` matched surfaces using exact case-sensitive `text.find(surf)`. When a contract defined a mixed-case quoted brand and later used standard title case or a Kazakh hyphenated case suffix, both the exact pass and the multi-word inflected pass skipped it.
2. **Kazakh possessive+case and quoted multi-word repeat gaps:** The multi-word inflected pass in `ingestion.py` used basic `_stems` / `_same_word` rather than `_org_stems` / `_same_org_word` (missing Kazakh 3rd-person possessive+case chains and administrative unit alternations), capped templates at 6 tokens, and rejected quote characters (`«»"“”`) inside inter-token gaps — preventing quoted Kazakh organizations from matching inflected repeats.
3. **Boundary under-coverage on Kazakh hyphenated suffixes and unclosed quotes:** `prose.org.legal.suffix` omitted accusative/locative/ablative Kazakh hyphenated suffixes (`-ны/-ні/-ды/-ді/-ты/-ті/-да/-де/-та/-те/-дан/-ден/-тан/-тен`), and `_kk_org_boundary` did not close an immediate matching right quote, extend across a trailing hyphenated case suffix, or trim stray trailing conjunctions (`және`).
4. **Entity-linking over-splits (`linking_consistency_rate` `67.74%` on V16 business confirm, `77.42%` on `kk-fresh-dev-r2-20261217`):** `linking.py` split full spelled-out quoted-brand organizations from shorter quoted/bare mentions, split trailing Kazakh group descriptors (`тобы`), split prefix acronyms dropping a trailing generic org head, and split state-qualified acronyms (`ҚР ҰБ`).

## 2. Implemented Changes (`1.36.0`, `detection.v36`)

- **`src/privacyguard/ingestion.py` (`_propagate_document_repeats`):**
  - Added a bounded explicit-brand repeat index (populated only from quoted cores, defined short forms, and legal-form-stripped names; excludes ALL-CAPS acronyms, generic org/contract nouns, and place names followed by territorial nouns) supporting case-variant, hyphen-inflected, and Kazakh morphologically inflected repeats (`doc.repeat.v1`, unconfirmed `CONTEXTUAL`).
  - Upgraded the multi-word inflected pass to use `_org_stems` / `_same_org_word` for `ORGANIZATION` templates, support up to 10 tokens and short uppercase leading tokens (`ҚР`, `АҚ`, `ЖШС`, `ТОО`), allow quote characters in inter-token gaps, and extend quoted brands followed by Kazakh organization type phrases (`_extend_quoted_kk_type`).
  - Added `_TRAILING_CYR_LEGAL` stripping alongside `_LEADING_CYR_LEGAL` and `_TRAILING_LEGAL_SUFFIX`.
- **`src/privacyguard/linking.py` (`link`):**
  - Added conservative quoted-brand core linking with strict anti-over-merge guardrails: requires unique matching group (`len == 1`), rejects conflicting specific organization types (e.g., bank vs fund), rejects subdivisions (`филиал`, `департамент`, `басқарма`, `бөлім`, `комитет`, `офис`, `орталық`, `кеңес`), and preserves territorial qualifier compatibility.
  - Added trailing Kazakh group descriptor (`тоб`), prefix acronym without trailing generic org head, state-qualified acronym matching, and joined-key propagation when merging into an existing group.
- **`src/privacyguard/detection.py` (`_kk_org_boundary`) & `src/privacyguard/detection_prose.py` (`prose.org.legal.suffix`):**
  - Extended `prose.org.legal.suffix` and `_kk_org_boundary` to cover Kazakh hyphenated accusative/locative/ablative suffixes, immediate closing quotes, and trailing conjunction trimming.
- **`src/privacyguard/policies.py` & `src/privacyguard/tokenization.py`:**
  - Incremented `POLICY_VERSION` to `detection.v36` (`PR-10`) and retained `"detection.v35"` in `COMPATIBLE_POLICY_VERSIONS` so all prior Vault projections remain restorable.

## 3. Fresh Protected Confirmation Cohort (`kk-v17-biz-confirm-r2-20261223`, R2, QR-01/04/15)

Collected via `evaluation/kk_v17_intake.py` (`intake.json`) from **four publishers strictly disjoint from ALL prior V1–V16 training, development, and confirmation cohorts**: NAC Kazatomprom JSC (`kazatomprom.kz`, 4 docs), Damu Entrepreneurship Development Fund (`damu.kz`, 4 docs), Halyk Bank (`halykbank.kz`, 4 docs), and Bank CenterCredit (`bcc.kz`, 1 doc).

- **Leakage audit (`scan-audit.json`):** `contamination-scan.v3`, `status: complete`, `protected_fingerprint: 2b7c3ffe7f199bdefbe6ac0638db2fa796b59c2e9870b389f37ccb081d2c7d35`, `receipt_sha256: dc65406fadcc619229c076b52dfd3bf2ae6bb5287ff10aa5576d3ee62a39fc3c`; **13 / 13** confirmation documents eligible across all **951,364** learning texts in the register (`0` exclusions), and all prior protected partition counts unchanged.
- **Annotation (`QR-15`):** Two-pass single-agent self-verified R2 annotation without detector exposure (`130 ORGANIZATION`, `22 PERSON`, `152` total mentions), raw-hash and offset verified via `annotation.py assemble-agent --raw` (`sha256: d8824405…`, calibrated via `docs/quality/ml/kk-org-v11-20261221/calibration.json`).
- **Evidence class disclosure:** R2 self-verified supporting evidence; separate from human E1 and calibrated E1-AI. Non-public bilateral signed private contracts remain `NOT_EVALUATED`.

## 4. Frozen Single-Shot Confirmation (`confirm-v15-baseline.json` vs `confirm-v17-frozen.json`, `text_ir_diagnostic`)

Evaluated once on `kk-v17-biz-confirm-r2-20261223` (13 docs, 130 ORG, 22 PER) comparing unchanged V15 (`HEAD` `2251af3` in detached worktree) against frozen V17 (`1.36.0`, `detection.v36`):

| Metric (`kk-v17-biz-confirm-r2-20261223`) | Unchanged **V15 (`detection.v35`)** | Frozen **V17 (`detection.v36`)** | Delta |
| --- | --- | --- | --- |
| **PERSON** F1 / Fully protected / Residual | `1.0000` / `100.0%` / `0` | `1.0000` / `100.0%` / `0` | `0.0000` |
| **ORG** Fully protected | `83.85%` | **`90.77%`** | **`+6.92 pp`** |
| **ORG** Residual mentions | `21` | **`12`** | **`-9` (`-42.9%`)** |
| **ORG** Repeat protection consistency | `61.54%` | **`80.77%`** | **`+19.23 pp`** |
| **ORG** Repeat all-missed rate | `30.77%` | **`15.38%`** | **`-15.39 pp`** |
| **ORG** Document leakage rate | `58.33%` | **`50.00%`** | **`-8.33 pp`** |
| **ORG** Overlap Recall / F1 | `0.8846` / `0.7776` | **`0.9154`** / **`0.7833`** | `+3.08` / `+0.57 pp` |
| **ORG** Exact F1 | `0.5931` | **`0.6376`** | **`+4.45 pp`** |
| **ORG** Precision / FP per 1k words | `0.6937` / `9.36` | `0.6845` / `10.12` | `-0.92 pp` / `+0.76` |
| **Linking** Identity consistency (`overSplit` / `overMerge`) | `52.63%` (`9` / `0`) | **`65.22%`** (`8` / **`0`**) | **`+12.59 pp`** (`0` over-merges) |
| Elapsed time | `15.25 s` | **`14.58 s`** | `-0.67 s` |

## 5. Development, Historical Diagnostic & Multilingual Regression (`v15-baseline-doc-quality.json` vs `v17-final-doc-quality.json`, `e1-regression-v17.json`)

| Cohort (Evidence / Role) | Metric | V15 (`detection.v35`) | V17 (`detection.v36`) | Delta |
| --- | --- | --- | --- | --- |
| **`kk-v16-biz-confirm-r2-20261222`** (R2, consumed V16 diagnostic/regression only, 15 docs) | ORG Full / Residual / DocLeak / RepProt | `95.29%` / `9` / `26.67%` / `97.30%` | **`99.48%`** / **`1`** / **`6.67%`** / **`100.0%`** | **`+4.19 pp`** / **`-8` (`-88.9%`)** / **`-20.0 pp`** / `+2.70 pp` |
| | ORG P / R / F1 / exF1 / FP/1k | `0.6856` / `0.9738` / `0.8047` / `0.5978` / `10.02` | **`0.6914`** / **`1.0000`** / **`0.8176`** / **`0.6261`** / `10.02` | `+0.58` / `+2.62` / `+1.29` / `+2.83 pp` / `0.00` |
| | Linking consistency (`overSplit` / `overMerge`) | `65.22%` (`16` / `0`) | **`73.91%`** (`12` / **`0`**) | **`+8.69 pp`** |
| **`kk-fresh-dev-r2-20261217`** (R2 KK dev, 24 docs) | ORG Full / Residual / exF1 / FP/1k | `78.01%` / `53` / `0.7188` / `3.47` | **`78.84%`** / **`51`** / **`0.7315`** / `3.47` | `+0.83 pp` / `-2` / `+1.27 pp` / `0.00` |
| | Linking consistency (`overSplit` / `overMerge`) | `75.00%` (`9` / `2`) | **`83.78%`** (`6` / **`1`**) | **`+8.78 pp`** (`-1` over-merge) |
| **`kk-adilet-r2-20261204`** (R2 KK legal, 24 docs) | ORG Full / Residual / exF1 / FP/1k | `83.06%` / `31` / `0.7521` / `0.77` | **`83.61%`** / **`30`** / **`0.7578`** / `0.77` | `+0.55 pp` / `-1` / `+0.57 pp` / `0.00` |
| **`kk-confirm-news-r2-20261221`** (R2 KK news, 17 docs) | ORG Full / Residual / F1 / FP/1k | `61.70%` / `18` / `0.8150` / `1.29` | `61.70%` / `18` / `0.8150` / `1.29` | `0.00` (identical) |
| **`ru-admin-reselect-20261202`** (R2 RU, 120 docs) | ORG F1 / PERSON F1 / Linking (`overSplit` / `overMerge`) | `0.8229` / `0.9160` / `62.53%` (`145` / `16`) | `0.8229` / `0.9160` / **`65.37%`** (`134` / `16`) | `0.00` / `0.00` / **`+2.84 pp`** |
| **`cuad-contracts-r2-confirm-20261214`** (R2 EN, 20 docs) | ORG F1 / PERSON F1 / Linking | `0.7848` / `0.4118` / `94.12%` | `0.7848` / `0.4118` / `94.12%` | `0.00` (identical) |
| **`kaznerd-test`** (E1 KK `reported_before`, 11,307 rows, `e1-regression-v17.json`) | ORG F1 / exF1 / RepProt / Linking (`overMerge`) | — | `0.8747` / `0.7587` / `100.0%` / `100.0%` (`0`) | Zero regression |
| **`factrueval-2016`** (E1 RU `reported_before`, 150 docs) | ORG F1 / PERSON F1 / Linking (`overMerge`) | — | `0.8365` / `0.8819` / `91.45%` (`0`) | Zero regression |
| **`uner-en-ewt-dev`** (E1 EN, 2,001 docs) | ORG F1 / PERSON F1 / Linking (`overMerge`) | — | `0.6455` / `0.9038` / `100.0%` (`0`) | Zero regression |

## 6. Real Installed AppContainer Original-File E2E (`e2e-v17-confirm-and-regression.json`) & Resource Verification (`E3`/`E4`)

Kept strictly separate from `text_ir_diagnostic` scoring; executed on a fresh scratch installation of **`1.36.0`** (`installer/install.ps1`) through the real Windows AppContainer worker (`extract -> detect -> policy -> link -> protect -> re-extract -> verify -> restore`):

- **Fresh V17 business confirmation TXT cohort (`kk-v17-biz-confirm-r2-20261223`, 13 docs, 152 gold mentions):**
  - `13 / 13` complete extraction, protection, re-extraction, and **exact restoration (`100%`)**; `0` extraction omissions, `0` policy unmasked, `0` write/verify failures.
  - **`141 / 152` (`92.76%`)** verified hidden in re-extracted output (`PERSON 22 / 22 = 100%`, `ORGANIZATION 119 / 130 = 91.54%`); **`0` repeat detection misses**, **`0` boundary under-coverage**, `11` detection misses.
- **Historical V16 business confirmation TXT cohort (`kk-v16-biz-confirm-r2-20261222`, 15 docs, 247 gold mentions):**
  - Improved from **`224 / 247` (`90.69%`)** in V15 to **`244 / 247` (`98.79%`, `+8.10 pp`)** in V17!
  - **Repeat detection misses dropped from `21` to `2` (`-90.5%`)**; **boundary under-coverage dropped from `1` to `0`**; `15 / 15` exact restoration (`100%`).
  - Peak Python memory: `137.14 MiB` (vs `136.86 MiB` in V15).
- **AppContainer prose load (`evaluation/load_app.py --prose --rows 200`, 136,158 chars, 443 items):** `complete=true`, `restored_equal=true`, `protect=0.97 s`, `restore=1.57 s`, `peak_rss_mib=1,262 MiB` (within `QR-10` budget).
- **Unavailable environments:** Docker worker tests (`14` tests, `-m "not docker_worker"`) remain `NOT_VERIFIED` locally because Docker Desktop daemon is not running.

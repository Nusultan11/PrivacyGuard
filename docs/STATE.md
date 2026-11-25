# PrivacyGuard Project State

Type: status. Records facts of the latest version only. Status labels follow [QUALITY.md §1](QUALITY.md#1-status-vocabulary). Earlier versions: [history/README.md](history/README.md) and Git.

| Field | Value |
| --- | --- |
| Version | 1.2.1 (`pyproject.toml`, `src/privacyguard/__init__.py`, `installer/install.ps1`) |
| Product release commit | `c910edc` — feat(product): PrivacyGuard 1.0 desktop app on Presidio |
| Last recorded cycle | 2026-11-26 — 1.2.1 and ROADMAP item 2 closed: the MiniLM candidate fails mixed-length prose (7.2×, 2c); encoders cut to 3 and 2 layers (2b): the 2-layer organization recognizer beside the spaCy name model passed development and resources but failed the test precision criterion on KazNERD (−14.3 points), so detection stays as in 1.2.0; no admissible Russian, English web-text or Kazakh business data (2d, 2e); AppContainer worker starts serialized (two jobs at once no longer fail), shortcut launch and the Edge window verified (§1–§6). Previous: ROADMAP 2a (inference optimization, 1.88× on the CSV fixture); ML architecture: capability map and decision D-14, statistical-recognizer contract `SR-17`, task T1, data strategy, proportional lifecycle, ROADMAP item 2 steps and hypotheses (§6; no product change). Previous: agent instructions and specifications aligned with the current architecture; ROADMAP #2: ML lifecycle on Kaggle and first transformer candidate, rejected on resources (§6); local model for personal names in Kazakh text (1.2.0); development agent skills; engineering review and stabilization (1.1.1) |
| Policy version | detection `detection.v6` (unchanged in 1.2.1; adds the name model; rule findings byte-identical to `detection.v5`) |
| Name model | `privacyguard/models/ner`, 9.3 MB, SHA-256 `1c8d71e582555739499f46c85c9854c453271c42d7bca513b30cbae2c244bb07` (D-12); `PERSON` only, Kazakh text only |
| Runtime | Windows 10/11 x64, Python 3.12.10 embeddable, 58 hash-locked packages (`7` direct deps, none added), 314.5 MiB installed (unchanged since 1.2.0) |

## 1. Functions and verification status

"Installed program" means version 1.2.1 installed by `installer/install.ps1` with shortcuts into a test folder as an upgrade over a fresh 1.2.0 install (44.8 s, then 44.6 s), started by its desktop shortcut and exercised in the application window in Microsoft Edge 158 (Playwright `msedge`, loopback) on 2026-11-25, then removed by `uninstall.ps1`; 1.2.0 was checked the same way the same day. "Installed runtime" means `tests/test_product.py` with `PRIVACYGUARD_RUNTIME` pointing to a fresh 1.2.1 installation (41/41 passed in the full suite). Functions not touched since keep the 1.2.0 (2026-11-24) or 1.1.1 evidence named in the table.

| Function | Status | Evidence |
| --- | --- | --- |
| Personal names in Kazakh text found by the name model, shown for review as «вероятно», kept or hidden, protected and restored | `VERIFIED` | Installed program (pasted Kazakh text: 2 names found, one kept after the keep-readable confirmation, «[ИМЯ-1]» written and verified, restored from labeled text with an unknown label left as is); `test_kazakh_names_from_the_model_are_reviewed_protected_and_restored`, `tests/test_ner.py` (31 tests) |
| Missing, altered or extra model file stops analysis with a plain message; reinstall repairs it | `VERIFIED` | Installed program: extra file in the model folder → self-check «ПРОБЛЕМА … NER_MODEL_UNAVAILABLE», window «Не работает поиск имён … Запустите установщик PrivacyGuard ещё раз»; installer run again → self-check passes; `test_altered_model_is_refused_and_blocks_analysis`, `test_missing_model_never_downloads` |
| Model inference failure or missing artifacts block the segment (`SR-12`) | `VERIFIED` (E2) | `test_inference_failure_blocks_the_segment`, `test_missing_artifacts_are_not_a_clean_scan` |
| Column suggestion covers a whole cell also when the model found only part of it; confirmed suggestion replaces the partial finding; result counts only values the person kept | `VERIFIED` | Installed program (CSV «ФИО»: «Клиент7 Сейітова» marked «по столбцу», written as «[ИМЯ-1]», no «оставлено открытым» line); `test_column_suggestion_covers_a_cell_the_detector_found_only_in_part`, `test_result_counts_only_what_the_person_kept` |
| Install without admin rights, upgrade, self-check | `VERIFIED` | 1.2.1: fresh install 44.6 s, 314.5 MiB; upgrade over 1.2.0 44.6 s, «Apps & features» entry `DisplayVersion 1.2.1`; `privacyguard-doctor` and the window self-check 5/5 ready, including the name model |
| Two jobs at once (the window runs two job threads) | `VERIFIED` | Installed program: six analyses started together through the window API in Edge all completed; `test_appcontainer_workers_started_at_once_all_succeed` (fails 3 of 3 on 1.2.0, where 26 of 40 simultaneous worker starts failed `SANDBOX_UNAVAILABLE`); [receipt](quality/app-1.2.1.json) |
| Shortcuts (desktop, Start menu), «Apps & features» entry, uninstall | `VERIFIED` | Both `.lnk` files point to `runtime\pythonw.exe -I -m privacyguard.app`; HKCU uninstall entry `DisplayVersion 1.2.1`; `uninstall.ps1 -KeepData` removed shortcuts, entry and program folder (1.2.0 and 1.2.1) |
| Intake: file choice, pasted text | `VERIFIED` | Installed program (CSV file, pasted text); drag-and-drop and DOCX/XLSX/PDF intake unchanged since 1.1.0 and covered by the installed runtime |
| Images and scans (PNG, JPG, TIFF…) refused with a plain explanation | `VERIFIED` | 1.1.1 installed program (PNG); `test_rejected_inputs_have_plain_codes` |
| Review: highlights, keyboard navigation, keep by click or list, locked categories | `VERIFIED` | Installed program (highlights, keep by list); 1.1.1 installed program; `test_preview_pages_cover_every_element_once`, `test_review_keep_add_and_locked` |
| Active review keeps its session (activity ping); unattended session expires after 30 min with an immediate explanation | `VERIFIED` | 1.1.1 installed program; `test_window_ping_keeps_an_active_review` |
| Manual mark hides every occurrence | `VERIFIED` | 1.1.1 installed program; `test_review_keep_add_and_locked` |
| Reversible protection with output verification (TXT, DOCX, XLSX, CSV) | `VERIFIED` | Installed program (TXT, CSV); installed runtime (DOCX, XLSX, CSV) |
| Confirmations: keep readable, irreversible mode, text-only export, delete keys, show restored values | `VERIFIED` | Installed program (keep readable, show restored values); 1.1.1 installed program (delete keys); 1.1.0 installed program (irreversible, text-only) |
| PDF protection (text removed, irreversible only); incomplete coverage → verified TXT | `VERIFIED` | Installed runtime; 1.1.0 installed program |
| Detection failure in a document with incomplete coverage blocks analysis | `VERIFIED` | `test_detection_failure_in_incomplete_document_is_not_hidden` (E2) |
| Before/after comparison and result facts | `VERIFIED` | Installed program; `test_nothing_to_protect_keeps_no_restore_record`, `test_docx_keeps_markup_and_clears_author` |
| Download of the protected file; downloads and unfetched results expire after 15 min | `VERIFIED` | 1.1.1 installed program; `test_window_downloads_and_results_expire`. The 1.2.0 window check did not download a file |
| Restoration of a protected file and of labeled text from a history record | `VERIFIED` | Installed program (labeled text: 2 values); installed runtime (files); 1.1.1 installed program (TXT file) |
| History list, deletion tombstones the scope; failed tombstone keeps the record | `VERIFIED` | 1.1.1 installed program; `test_forget_fails_closed_when_the_scope_cannot_be_tombstoned` |
| Self-check («Справка» → «Проверить», `privacyguard-doctor`) | `VERIFIED` | Installed program: 5 checks ready; failure path above |
| Responsive layout (375 px without horizontal scroll), visible focus, reduced motion | `VERIFIED` | Installed program at 375×812: help with the changed text, no overflow; 1.1.1 installed program for the other sections |
| Window console free of errors and CSP violations | `VERIFIED` | Installed program: 0 errors, 0 warnings |
| AppContainer isolation (no net/files/procs, memory limit) | `VERIFIED` | Installed runtime (`test_appcontainer_denies_network_files_and_processes`) |
| Window server token, Host, Origin, CSP checks, bounded inputs | `VERIFIED` | `test_window_api_requires_token_host_and_origin`, `test_window_api_full_flow`, `test_window_ping_keeps_an_active_review` |
| Docker document worker (`--network none`) | `VERIFIED` | Image `sha256:f1b2e844…` from `containers/parser.Dockerfile`; Docker-backed document and Vault tests passed in the full suite |
| `Workspace` developer example | `VERIFIED` | `test_developer_example_runs` |
| Persistent storage for maintainer tools (datasets, reports, source backups) | `VERIFIED` (development tool) | `tests/test_storage.py`; not used by the application (`SR-15`) |
| Shortcut launch of the window | `VERIFIED` | 1.2.0 and 1.2.1: the desktop shortcut opened by the Windows shell (`Invoke-Item`, the action of a double click) started `pythonw.exe` and an Edge app window titled «PrivacyGuard» (`msedge --app=http://127.0.0.1:<port>/#…`, own profile `%LOCALAPPDATA%\PrivacyGuard\window`). The window content was not seen on screen (screen access to Edge was declined); it was exercised through Playwright Edge below |
| Window in Microsoft Edge | `VERIFIED` | 1.2.0 and 1.2.1 in Microsoft Edge 158 (Playwright `msedge`): pasted Kazakh text analysed (names «вероятно», phone «точно»), protected and verified, labeled text restored after the confirmation (2 values, unknown label left as is), self-check 5/5, console 0 errors and 0 warnings |

## 2. Measurements

Details and raw JSON: [quality/README.md](quality/README.md).

- Real data, test sets, 1.1.1 → 1.2.0 on the same samples (test sentences duplicated in learning data excluded for both): KazNERD `PERSON` F1 33.8 → 94.6 %, recall 20.3 → 93.5 %, fully hidden 20.0 → 92.8 %, precision 100 → 95.7 % (−4.3 points; paired bootstrap 95 % interval −5.6 to −3.1). All other sets and categories unchanged (TAB, UNER EWT, UNER PUD: `PERSON` recall 0.2–9.6 %; `ORGANIZATION` recall 0–7.2 % everywhere). [`QR-07`](QUALITY.md#qr-07-nlp-model-qualification) `PASS` for the shipped configuration.
- Rejected with measurements: `en_core_web_sm` (precision −10 to −32 points on development sets); own model on all text (precision −7.1 to −48.7 points on TAB, UNER EWT, UNER PUD); its organization part on Kazakh text (KazNERD `ORGANIZATION` F1 13.3 → 81.1 % but precision −5.9 points).
- Quality on Kazakh business documents outside KazNERD's domain: `NOT_EVALUATED`. Formal identifiers, phones, e-mail, postal addresses, commercial terms on real data: `NOT_EVALUATED`.
- Rule findings byte-identical to 1.1.1 (`detection_snapshot.py --rules-only`, 19,932 scans).
- ML cycle 2026-11-25 (development parts only, 10,000 samples per role; [quality §5.1](quality/README.md#51-transformer-candidate-ml-cycle-after-120)): fine-tuned multilingual MiniLM, ONNX with int8 embeddings (149 MB with a Latin/Cyrillic vocabulary, parity 99.8 %, installed size +222 MB), passed the development gates for Kazakh names and organizations (KazNERD `ORGANIZATION` F1 12.3 → 77.7 %) and for Cyrillic names, failed precision on English web text and Russian organizations, and analysed the load fixture 3.5–8.5× slower than 1.2.0 (limit 2×): `QR-07` `FAIL` (criterion 4), rejected before any test measurement.
- ROADMAP 2a, 2026-11-25 ([quality §5.2](quality/README.md#52-inference-optimization-of-the-same-candidate-roadmap-2a)): the same MiniLM candidate (Latin/Cyrillic artifact `154545b4`, file unchanged) with background inference beside the rule scan, 4 threads, no spinning — Kazakh load fixture 86.9 s vs 46.3 s for 1.2.0 (1.88×, limit 2×; median of three, AppContainer, same session; the unchanged adapter took 114.7 s), fixture without Kazakh letters 33.4 vs 33.9 s, model load 0.82 s, RSS +251 MB, installed size +222 MB: criterion 4 `PASS`; process CPU time 3.9× of 1.2.0. Identical mentions and confidence on all 10,000 development lines for every thread count and for the background route (Kaggle `parity-2a`). Operator fusion rejected (attention not fused, confidence changed, no gain). Model compute is 75 % dense matrix multiplication at the host's fp32 ceiling; no exact change reduces it further.
- ROADMAP 2c, 2026-11-25 ([quality §5.3](quality/README.md#53-the-same-candidate-in-the-product-on-prose-roadmap-2c)): the MiniLM candidate inside the application analysed a mixed-length prose fixture (1,000 paragraphs, 686,000 characters) in 70.5 s vs 9.86 s for 1.2.0 (7.2×, limit 2×; RSS +449 MB): criterion 4 `FAIL`, rejected before any test measurement. Padding-bounded batches (kept in `evaluation/onnx_ner.py`) removed a measured 1.8× padding cost; the remaining cost is compute (about 2,600 tokens/s on the host).
- ROADMAP 2b, 2026-11-26 ([quality §5.4](quality/README.md#54-shallower-encoder-roadmap-2b)): the same encoder cut to 3 and 2 layers, each with Optuna, three seeds, export (parity 99.4 / 99.3 %) and route parity (identical on all 10,000 development lines). 3 layers: Kazakh names below 1.2.0 on development; its organizations beside the spaCy name model 2.18× on prose. 2 layers, organizations beside spaCy, threshold 0.7: development and criterion 4 `PASS` (prose 1.70×, two documents at once 1.81×, RSS ≤ +390 MB, load 0.75 s, about +140 MB installed); single test run (commit `9c7b738`): KazNERD test `ORGANIZATION` F1 11.9 → 63.5 % (paired bootstrap +43.0 to +59.7 points), fully hidden 7.1 → 42.6 %, but precision 75.7 % vs 90.0 % for rules (−14.3 points; limit −5): `QR-07` criterion 2 `FAIL`, rejected; every other part and `PERSON` unchanged.
- ROADMAP 2d and 2e, 2026-11-25 ([quality §5.5](quality/README.md#55-data-search-for-russian-english-web-text-and-kazakh-documents-roadmap-2d-2e)): no Russian, English web-text or Kazakh business corpus could be admitted; each exclusion is in the register.
- Version 1.2.1 against 1.2.0 on one host ([receipt](quality/app-1.2.1.json)): CSV analysis 33.61 → 33.74 s, protection and restoration unchanged; four workers started at the same moment failed 26 of 40 times before the start lock and 0 of 40 after.
- Application load (CSV, 112,004 cells, AppContainer, 1.2.0 vs. 1.1.1 on one host): surnames without Kazakh letters — analysis 33.0–33.4 → 34.0–34.5 s; Kazakh surnames (model on 28,000 cells) — analysis 32.8–32.9 → 46.0–46.1 s, RSS 983 → 1,044 MB; protection and restoration unchanged; restored files byte-equal ([receipt](quality/app-large-csv-1.2.0.json)). Batched inference removed a measured hotspot (105.7–131.3 s before). Model load 0.12 s, +12 MB.

## 3. Test status

| Run | Date | Result |
| --- | --- | --- |
| Full suite with `PRIVACYGUARD_TEST_IMAGE` (Docker image `sha256:d6607f2a…`) and `PRIVACYGUARD_RUNTIME` (AppContainer, 1.2.1 installed into a scratch folder) | 2026-11-26 (1.2.1, ROADMAP item 2; final tree) | **333 passed, 0 failed, 0 skipped** (4 new tests: concurrent worker starts, inference batches, fail-closed loading of a transformer candidate, paired bootstrap); the same suite passed 332/332 before the evaluation tooling was finished |
| Source tree, no worker (preflight of this cycle, on a clean worktree of `089df64`) | 2026-11-25 | 316 passed, 13 skipped (need `PRIVACYGUARD_TEST_IMAGE` or `PRIVACYGUARD_RUNTIME`) |
| C4 model `docs/workspace.dsl` | 2026-11-25 (1.2.1) | Not re-validated: the file is unchanged (no component added; the worker start lock is internal to the document worker) and the Structurizr MCP server did not start (`ECONNREFUSED`) |
| Full suite with `PRIVACYGUARD_TEST_IMAGE` (Docker image `sha256:4943b6d7…`) and `PRIVACYGUARD_RUNTIME` (AppContainer, 1.2.0 installed into a scratch folder) | 2026-11-25 (ROADMAP 2a) | **329 passed, 0 failed, 0 skipped** (3 new tests of the background prefetch) |
| Source tree, no worker (preflight of ROADMAP 2a; run after the edits, preflight run skipped before them) | 2026-11-25 | 316 passed, 13 skipped (need `PRIVACYGUARD_TEST_IMAGE` or `PRIVACYGUARD_RUNTIME`) |
| Full suite with `PRIVACYGUARD_TEST_IMAGE` (Docker image `sha256:36180788…`) and `PRIVACYGUARD_RUNTIME` (AppContainer, 1.2.0 installed into a scratch folder) | 2026-11-25 (ML architecture) | **326 passed, 0 failed, 0 skipped** (first run: 1 failure, `test_skills_follow_the_agent_skills_format` — the edited `ml-modeling` skill exceeded 400 words; shortened) |
| Source tree, no worker (preflight of the ML architecture cycle) | 2026-11-25 | 313 passed, 13 skipped (need `PRIVACYGUARD_TEST_IMAGE` or `PRIVACYGUARD_RUNTIME`) |
| C4 model `docs/workspace.dsl` (Structurizr MCP container, pinned digest, called over loopback JSON-RPC) | 2026-11-25 (ML architecture) | `validate` OK; `inspect` reports only missing embedded documentation and decisions (kept in ARCHITECTURE.md), after the detection components were split into deterministic and statistical recognizers |
| Full suite with `PRIVACYGUARD_RUNTIME` (AppContainer, 1.2.0 installed into a scratch folder), no Docker image | 2026-11-25 (documentation alignment) | 315 passed, 0 failed, 11 skipped: Docker document and Vault tests `NOT_VERIFIED` (Docker daemon not running); only documents, a docstring and a test comment changed since the run below |
| Full suite with `PRIVACYGUARD_TEST_IMAGE` (Docker image `sha256:f59ca91d…`) and `PRIVACYGUARD_RUNTIME` (AppContainer, 1.2.0 installed into a scratch folder) | 2026-11-25 (ML cycle) | **326 passed, 0 failed, 0 skipped** |
| Same, 1.2.0 release | 2026-11-24 | 306 passed, 0 failed, 0 skipped |
| `tests/test_product.py` on the installed 1.2.0 runtime | 2026-11-24 | 40 passed, 0 skipped |
| Source tree with the AppContainer runtime, no Docker image | 2026-11-25 (ML cycle) | 315 passed, 11 skipped (need `PRIVACYGUARD_TEST_IMAGE`) |
| C4 model `docs/workspace.dsl` (Structurizr MCP container, pinned digest) | 2026-11-25 (ML cycle) | `validate` OK; `inspect` reports only missing embedded documentation and decisions (kept in ARCHITECTURE.md), after a landscape view was added for the dataset sources. `structurizr/cli:latest` now prints only a deprecation banner and accepts an invalid file, so it is no longer evidence |
| C4 model, 1.2.0 (Structurizr CLI, local container) | 2026-11-24 | `validate` OK after removing the external `theme default` (its host no longer resolves; validation failed on 1.1.1 too); `inspect` reports only missing embedded documentation and decisions (kept in ARCHITECTURE.md) |

## 4. Known limitations and open problems

Disclosed in [README](../README.md#limitations), [user guide](user/guide.md) and the window help:
- Names in Russian and English text and organization names in all languages are mostly missed (rules only; no candidate met `QR-07`, reopening conditions in ROADMAP hypothesis H7). The name model works only on text with Kazakh letters; a name alone in Russian letters (for example a table cell) gets rules only.
- Kazakh name quality is measured on television news from the same collection as the training data; on contracts, letters and forms it is not measured.
- Formal identifiers, phones, e-mail, addresses, commercial terms are `NOT_EVALUATED` on real data (→ ROADMAP #3; external/cloud profile remains `BLOCK` under `SR-09` and `QR-06`).
- Image files are refused; images, scans, Excel formulas, embedded objects, and special PDF elements inside documents are not read (verified TXT export only; formulas, PDF elements, PPTX → ROADMAP #4; OCR is hypothesis H4, not scheduled).
- PDF protection is irreversible; restoration works only in the same Windows account for 365 days; UI is Russian only.
- Installer and `.cmd` launcher are unsigned (SmartScreen warning; → ROADMAP #5).

Engineering limitations (not user-visible):
- Kazakh text is analysed about 10× slower than other text (about 23 thousand characters per second per thread); a 250,000-character Kazakh paragraph takes about 10 s.
- The shipped model was trained on 306 short KazNERD sentences that also occur in the KazNERD test split; they are excluded from scoring. `train_ner.py prepare` now drops normalized duplicates of test text, so a new model cannot repeat this.
- Transformer recognizers close most of the organization gap in Kazakh text (test F1 63.5 % for a 2-layer encoder against 11.9 % today) but no candidate met `QR-07`: a 12-layer encoder costs 7.2× on prose, a 3-layer one 2.18× beside the name model, and the 2-layer one lowered organization precision by 14.3 points against rules whose precision rests on about ten findings. Reopening needs new admissible data or a maintainer decision on the criteria (ROADMAP hypothesis H7).
- Presidio Analyzer imports spaCy at module load; the runtime carries spaCy, thinc and numpy, which the name model now uses.
- `IbanRecognizer`'s country-format check keeps Presidio's internal 60 s timeout on one candidate of at most 34 characters; the scan of the text itself is bounded by the 2 s fail-closed pass.

## 5. Changes in 1.2.1 and 1.2.0

| Version | Area | Change | Evidence |
| --- | --- | --- | --- |
| 1.2.1 | Document worker (`SR-02`) | AppContainer workers start one at a time (profile and suspended-process creation under one lock); two jobs started together no longer fail with «Защищённая среда обработки недоступна». Detection, UI and dependencies unchanged | `test_appcontainer_workers_started_at_once_all_succeed`; installed program; [receipt](quality/app-1.2.1.json) |

Changes in 1.2.0:

| Area | Change | Evidence |
| --- | --- | --- |
| Detection (ROADMAP #2, `QR-07`, D-12) | spaCy name model trained on admitted real data (KazNERD, TAB, FactRuEval-2016, Broad Twitter Corpus) with leakage exclusion and contrast classes; run by Presidio `SpacyNlpEngine` + `SpacyRecognizer` (`ner.person.v1`) on segments with Kazakh letters; SHA-256 pinned, never downloaded, any failure blocks; batched per document part; `detection.v6` | [quality report §5](quality/README.md#5-name-model-why-which-and-where), `tests/test_ner.py` |
| Quality method (`QR-03`, `QR-04`) | Learning roles `training`/`development` in the register; hash splits for corpora without splits; test samples equal to learning samples excluded and counted; mixed-mode measurement; paired bootstrap | `evaluation/real_data.py`, `evaluation/train_ner.py`, [datasets.json](../evaluation/datasets.json) |
| Review (`PR-11`) | Column suggestion also for a cell the detector found only in part; a confirmed suggestion replaces the partial finding; result counts only values the person kept | Installed program; product tests |
| UI and docs | Help, README and guides state where the model works and what is still missed; plain message for an unusable model | Installed program |
| C4 model | Detection components added; dead external theme removed | §3 |

## 6. Cycles after 1.2.0

| Area | Change | Evidence |
| --- | --- | --- |
| Rules (`QR-03`, `QR-04`, `QR-07`, `QR-13`, `QR-14`, `SR-16`, D-13) | ML research only on Kaggle; corpora without an official split divided 70/15/15 by near-duplicate groups; `contaminated_for`; at most 10,000 samples per role, split evenly by language; qualification criteria fixed before testing; model lifecycle | [QUALITY.md](QUALITY.md), [security-model.md](security-model.md), [ARCHITECTURE §9.5](ARCHITECTURE.md#95-development-lifecycle) |
| Tooling (`evaluation/`) | `kaggle_run.py` (private kernels, reproducible source archive, receipts), `data_audit.py`, leakage-free `train_ner.py prepare`, `train_transformer.py` (screen, Optuna, seeds, ONNX export variants), `onnx_ner.py` candidate adapter; WNUT-17 registered | `tests/test_ml_pipeline.py` (20 tests), receipts in [quality/ml/](quality/ml/) |
| ML architecture ([ARCHITECTURE §9](ARCHITECTURE.md#9-ml-architecture), D-14, `SR-17`, `QR-07`, `QR-13`) | Every capability classified (deterministic, hybrid, ML-assisted, ML-based, not justified) with evidence; one justified ML task (T1: shared name and organization recognizer); contract binding every statistical component; data strategy per capability; lifecycle stages proportional to the change; ROADMAP item 2 split into steps 2a–2e, OCR and other unjustified capabilities moved to hypotheses H1–H6 with opening evidence; C4 detection components split | Specs and C4 model; Structurizr `validate` (§3) |
| Register (`QR-01`) | Russian candidates checked on 2026-11-25 and excluded: NEREL and RuNNE (no licence on GitHub), a Russian legal NER mirror (licence "other", rights unconfirmed), MultiCoNER II (no kk/ru); CUAD and OCR gaps recorded under `not_evaluated` | [datasets.json](../evaluation/datasets.json) |
| Candidate | Multilingual MiniLM rejected on resources; artifacts and receipts kept in persistent storage (`models/checkpoints/minilm-l12-int8-embeddings-per-row-3e5b4367`, `…-latin-cyrillic-154545b4`, `experiments/ml-cycle-20261125`) | [selection.json](quality/ml/selection.json), [load-candidate.json](quality/ml/load-candidate.json) |
| Candidate inference (ROADMAP 2a) | `evaluation/onnx_ner.py`: background prefetch (16 texts per step, fallback to a single prediction that still raises), 4 threads, no spinning; `load_app.py --candidate/--sync/--threads` and process CPU time; `train_transformer.py parity [--fuse]` | [load-candidate-2a.json](quality/ml/load-candidate-2a.json), [parity-2a/](quality/ml/parity-2a/), `tests/test_ml_pipeline.py` (23 tests); receipts also in persistent storage `experiments/ml-2a-20261125` |

| ROADMAP item 2 closed (2c, 2b, 2d, 2e; [quality §5.3–5.5](quality/README.md#53-the-same-candidate-in-the-product-on-prose-roadmap-2c)) | Candidates rejected on resources (12 layers, prose 7.2×; 3 layers beside spaCy, prose 2.18×) and on test precision (2 layers beside spaCy); plan fixed before measurement with one disclosed amendment before testing ([plan-2b.json](quality/ml/plan-2b.json)); register exclusions for Russian, English web text and Kazakh business data. Tooling: `train_transformer.py` `model@K` layer cut, padding-bounded batches in `evaluation/onnx_ner.py` with fail-closed loading, `load_app.py --prose/--jobs/--threshold`, `real_data.py --per-sample`, `evaluation/paired_bootstrap.py` | Receipts in [quality/ml/2b/](quality/ml/2b/), [load-2c.json](quality/ml/load-2c.json); persistent storage `experiments/ml-2b-20261126`, `models/checkpoints/…-4666cada`, `…-7696db1d`; `tests/test_ml_pipeline.py` (26 tests) |

Installed-program verification (`QR-09`) does not apply to the cycles without a product change (the ML architecture, 2a and the ML part of item 2: no product code, model, dependency or UI text changed); version 1.2.1 was verified as an installed program (§1).

## 7. Backup

| Field | Value |
| --- | --- |
| Identifier | `cycle-20261125-roadmap-2a` |
| Commit | `1ddf69b` |
| Location | `G:\Мой диск\PrivacyGuard\backups\source` (`cycle-20261125-roadmap-2a.zip`, `.zip.sha256`, `.meta.json`) |
| Restoration check | `backup-source` verified Git tree `e91a88b` against `HEAD^{tree}`; `restore-source` extracted the archive into a scratch folder with SHA-256 `eb80aa3eb740ba6b...` matched |

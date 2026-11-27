# PrivacyGuard Project State

Type: status. Facts of the current version only; labels follow [QUALITY §1](QUALITY.md#1-status-vocabulary). Earlier states: Git history.

| Field | Value |
| --- | --- |
| Version | 1.4.0 (`pyproject.toml`, `src/privacyguard/__init__.py`, `installer/install.ps1`) |
| Last cycle | 2026-11-27 — Completed Colab T4 Russian NER development cycle (H7, [quality §14](quality/README.md#14-colab-russian-ner-development)): Optuna 6/6, 3-seed DistilBERT confirmation, ONNX export/parity, error analysis, and development selection (`selected_for_qualification: null`; production models unchanged). The latest product release remains ROADMAP 4 (Excel formulas, PDF graphics and PowerPoint). |
| Detection policy | `detection.v7` |
| Production models | `spacy-ner-v2` (`PERSON`): `privacyguard/models/ner`, 9.3 MB, digest `1c8d71e5…`; `spacy-k50` (`ORGANIZATION`): `privacyguard/models/ner-org`, 9.6 MB, digest `7cc5b442…` ([models.json](../evaluation/models.json)); both only on text with Kazakh letters (D-12) |
| Runtime | Windows 10/11 x64, Python 3.12.10 embeddable, 58 hash-locked packages (7 direct, unchanged), 323.8 MiB installed (1.3.0: 323.6 MiB) |

## 1. Functions and verification status

"Installed program": 1.4.0 installed by `installer/install.ps1` (`-NoShortcuts`) into a test folder, started with `--no-window` and exercised in Microsoft Edge (Playwright `msedge`, loopback) on 2026-11-26; rows naming 1.3.0 or 1.2.1 keep that evidence (1.2.1 with shortcuts on 2026-11-25). "Installed runtime": `tests/test_product.py` with `PRIVACYGUARD_RUNTIME` on a fresh install (§3). Rows naming an earlier version keep that version's installed evidence; the code of those functions has not changed since.

| Function | Status | Evidence |
| --- | --- | --- |
| Excel formulas: expressions and defined names in the closed grammar read and reviewed (shown with «=»), labels written only inside string literals, stored results removed with `fullCalcOnLoad`, restored; formulas outside the grammar keep the document partial; a value outside a literal refuses the original format and offers «Сохранить проверенный текст (TXT)» | `VERIFIED` | Installed program 1.4.0 (Excel-saved workbook protected; workbook with a card number in `SUM` refused, TXT saved by the new button); installed runtime (`test_appcontainer_full_protection` with formulas); Excel opened the protected copy and recalculated; [quality §8](quality/README.md#8-format-coverage-roadmap-4) |
| PowerPoint: slides in show order, tables, speaker notes, comments with cleared authors, hidden slides and shapes (shown grey), masters and layouts (listed last), shape names and alternative texts; preview picture removed; protected, verified, restored | `VERIFIED` | Installed program 1.4.0 (PowerPoint-saved deck protected, downloaded, restored «Восстановлено значений: 7»; synthetic deck at 375×812 without horizontal scroll); installed runtime; PowerPoint opened the protected and restored decks |
| PDF graphics: rectangles, horizontal and vertical lines, fills, simple graphics states, marked content, tagged structure; text under a later fill shown as hidden; redaction boxes over removed text; structure tree, XMP, earlier revisions and leftovers never released | `VERIFIED` | Installed program 1.4.0 (PowerPoint-exported tagged PDF with a table: complete, irreversible only, protected); `test_pdf_structure_tree_is_covered_and_removed_on_write`, `test_pdf_with_table_graphics_is_redacted_under_boxes_and_rewritten` |
| Files saved by Microsoft Office (growth-hint ZIP padding, revision ids, extension markup, calculation chain, saved-from folder cleared) | `VERIFIED` | Installed program 1.4.0 (Excel and PowerPoint files); `test_office_growth_hint_padding_is_accepted`, `test_excel_office_markup_and_calculation_chain` |
| Personal names in Kazakh text found by the model, shown as «вероятно», kept or hidden, protected, restored | `VERIFIED` | Installed program; `test_kazakh_names_from_the_model_are_reviewed_protected_and_restored`, `tests/test_ner.py` |
| Organization names in Kazakh text found by the organization model, shown as «вероятно», kept with confirmation or hidden, protected with output verification, restored | `VERIFIED` | Installed program 1.3.0 (pasted Kazakh text: two organizations and a name found, one organization kept after «Оставить данные открытыми?», [ОРГАНИЗАЦИЯ-1] restored); `test_each_category_comes_from_its_own_model`, `test_packaged_models_are_pinned_and_registered` |
| Missing, altered, or extra model file stops analysis with a plain message; reinstall repairs it | `VERIFIED` | Installed program 1.3.0 with the organization model altered (self-check «ПРОБЛЕМА … NER_MODEL_UNAVAILABLE», window message «Не работает поиск имён и названий организаций», reinstall restored «Готово»); `test_altered_model_is_refused_and_blocks_analysis`, `test_missing_model_never_downloads` |
| Model inference failure or missing output blocks the segment (`SR-12`) | `VERIFIED` (E2) | `test_inference_failure_blocks_the_segment`, `test_missing_artifacts_are_not_a_clean_scan` |
| Column suggestion covers a whole cell also when the model found part of it; result counts only kept values | `VERIFIED` | Installed program (CSV «ФИО»); `test_column_suggestion_covers_a_cell_the_detector_found_only_in_part`, `test_result_counts_only_what_the_person_kept` |
| Install without admin rights, upgrade, self-check | `VERIFIED` | 1.4.0 upgrade over 1.3.0 322 s and fresh install 210 s (scratch folders); doctor 5/5 ready after the upgrade |
| Two jobs at once (two job threads) | `VERIFIED` | Installed program (six analyses at once); `test_appcontainer_workers_started_at_once_all_succeed`; [receipt](quality/app-1.2.1.json) |
| Shortcuts, «Apps & features» entry, uninstall | `VERIFIED` | Both `.lnk` files run `runtime\pythonw.exe -I -m privacyguard.app`; HKCU entry `DisplayVersion 1.2.1`; `uninstall.ps1 -KeepData` removed all |
| Shortcut launch opens the Edge app window | `VERIFIED` | Windows shell launch started `pythonw.exe` and `msedge --app=http://127.0.0.1:<port>/#…`; window content exercised through Playwright Edge (screen access to Edge declined) |
| Intake: file choice, pasted text, drag-and-drop | `VERIFIED` | Installed program (CSV, text); drag-and-drop and DOCX/XLSX/PDF intake: 1.1.0 installed program and installed runtime |
| Image files refused with a plain explanation | `VERIFIED` | 1.1.1 installed program (PNG); `test_rejected_inputs_have_plain_codes` |
| Review: highlights, keyboard navigation, keep by click or list, locked categories, manual mark everywhere | `VERIFIED` | Installed program; 1.1.1 installed program; `test_preview_pages_cover_every_element_once`, `test_review_keep_add_and_locked` |
| Active review keeps its session; unattended session expires after 30 min with an explanation | `VERIFIED` | 1.1.1 installed program; `test_window_ping_keeps_an_active_review` |
| Reversible protection with output verification (TXT, DOCX, XLSX, PPTX, CSV) | `VERIFIED` | Installed program (TXT, CSV; XLSX and PPTX in 1.4.0); installed runtime (DOCX, XLSX, PPTX, CSV) |
| Confirmations: keep readable, irreversible mode, text-only export, delete keys, show restored values | `VERIFIED` | Installed program; 1.1.1 and 1.1.0 installed programs |
| PDF protection (irreversible); incomplete coverage gives verified TXT; detection failure in such a document blocks | `VERIFIED` | Installed runtime; 1.1.0 installed program; `test_detection_failure_in_incomplete_document_is_not_hidden` |
| Before/after comparison, result facts, download; downloads and unfetched results expire after 15 min | `VERIFIED` | Installed program; 1.1.1 installed program; `test_window_downloads_and_results_expire` |
| Restoration of a protected file and of labeled text | `VERIFIED` | Installed program (labeled text); installed runtime (files) |
| History list; deletion tombstones the scope; a failed tombstone keeps the record | `VERIFIED` | 1.1.1 installed program; `test_forget_fails_closed_when_the_scope_cannot_be_tombstoned` |
| Self-check («Справка» → «Проверить», `privacyguard-doctor`) | `VERIFIED` | Installed program: 5 checks ready |
| 375 px layout without horizontal scroll, visible focus, reduced motion; console free of errors and CSP violations | `VERIFIED` | Installed program 1.4.0 at 375×812 (PowerPoint review); 0 console errors and warnings in a fresh window session; visible focus and reduced motion: 1.2.1 installed program (CSS change since: one colour rule for «=») |
| AppContainer isolation; window server token, Host, Origin, CSP, bounded inputs | `VERIFIED` | Installed runtime (`test_appcontainer_denies_network_files_and_processes`); `test_window_api_requires_token_host_and_origin`, `test_window_api_full_flow` |
| Docker document worker (`--network none`) | `VERIFIED` | Docker-backed document and Vault tests (§3) |
| `Workspace` developer example | `VERIFIED` | `test_developer_example_runs` |
| Model provenance and deployment eligibility (D-19): records inside every corpus, checkpoint, export, quantized, fused and packaged artifact; eligibility recomputed from the registers; product packaging and `models.json` promotion refuse missing, modified, unknown or research-only lineage; test parts exposed in a lineage are skipped | `IMPLEMENTED` | `tests/test_provenance.py`; Kaggle `ru-provenance-20261126` (spaCy) and `ru-transformer-lineage-20261126` (transformer); maintainer tooling, not part of the application |
| Maintainer tools: persistent storage, Kaggle runner, budgeted corpus preparation with controlled scaling, corpus audit, continued spaCy training, development error analysis, paired test samples, model register | `IMPLEMENTED` | `tests/test_storage.py`, `tests/test_ml_pipeline.py`; all ran on Kaggle in ROADMAP 6 ([quality §5.6](quality/README.md#56-roadmap-6-agreed-data-scale-and-kazakh-organizations)); not part of the application (`SR-15`, `SR-16`) |
| Colab maintainer workflow: pinned hosted environment, stage snapshots and restoration, development plan | `IMPLEMENTED` | Full end-to-end hosted Tesla T4 execution completed across two sessions (`audit`, `prepare`, `baselines`, all 6 screens, `spacy`, Optuna 6/6, `seed0`–`seed2`, `export`, parity, error analysis, and `development-selection.json`), plus CPU snapshot recovery verifying all 11 snapshots and SHA-256 corpus reproduction. Maintainer tooling, not part of the application (`SR-16`). |
| Human annotation intake and registered document releases | `IMPLEMENTED` | E2 checks for full independent review, adjudication, offsets, hashes, source leakage, existing corpus preparation and document scoring. [Runbook](developer/api.md#human-annotation-and-admission). |

## 2. Measurements

Records and receipts: [quality/README.md](quality/README.md).

- Colab Russian NER development ([quality §14](quality/README.md#14-colab-russian-ner-development)): full T4 cycle completed on the 97,321-line deployable Russian corpus. Tuned DistilBERT reached 0.7935 / 0.7631 / 0.7505 FactRuEval dev macro overlap F1 across seeds 0–2 (spread 0.0430); ONNX `fp32` (542.0 MB, 100.0% parity) exceeds the 250 MB `QR-07` size budget and dynamic `int8` (138.1 MB) dropped to 90.95% parity (<99%). Neither `spacy/package` nor `export/int8` passed the development screen (`selected_for_qualification: null`); production models remain unchanged and independent Russian qualification remains `NOT_EVALUATED`.
- Deployable Russian data ([quality §13](quality/README.md#13-deployable-russian-data-and-model-provenance)): deployable Russian learning lines 482 → 97,321 (482 complete human labels, 79,840 WikiNER and 16,999 RusLawOD lines with partial `PERSON`/`ORGANIZATION` labels); WikiNER now deployable under CC BY-SA obligations, RusLawOD shard 11 admitted. Supervised Russian data and the 105 development lines are unchanged; no fresh native-Russian test cohort. No candidate was trained or measured; quality unchanged.
- Evidence-driven data policy ([quality §12](quality/README.md#12-evidence-driven-data-policy)): without the retired quotas the deployable prepared corpus has 98,978 training lines (kk 73,819, en 24,677, ru 482; previously 21,100) and 16,425 development lines; WikiNER Russian adds 199,433 research-only partial lines, 79,844 of them usable by transformer training. No model was trained; quality unchanged.
- Russian corpus expansion (H7): no newly admitted gold source. Restoring the official FactRuEval test boundary removed previously exposed documents from training and development. The reproducible prepared corpus has 482 Russian training lines (target 10,000) and 105 development lines. Three candidate source artifacts await rights review and human annotation. [Corpus audit and allocations](quality/README.md#11-russian-corpus-expansion).
- Real-data intake: three public source captures, two source groups, zero newly admitted gold cohorts. Kaggle audited 14 registered inputs and reproduced 21,100 training and 6,429 development lines after preparation. [Coverage, prerequisites and versioned evidence](quality/README.md#10-real-data-intake-and-qualification-readiness). Recognition quality for the new scopes remains `NOT_EVALUATED`.
- ROADMAP 7, 1.4.0: none of the four repeat modes qualified for production; development and load results in [quality §9](quality/README.md#9-document-wide-name-consistency-roadmap-7). Independent recognition quality for document-wide repeats is `NOT_EVALUATED`.

- 1.4.0 (ROADMAP 4, [quality §8](quality/README.md#8-format-coverage-roadmap-4), [receipt](quality/format-1.4.0.json)): detection unchanged. Load against 1.3.0, Docker worker, one host, medians of three interleaved runs: CSV 12,000 rows unchanged (analysis 16.73 → 17.18 s, protection 12.33 → 12.34 s, restoration 11.99 → 11.35 s, RSS 520 → 519 MB); XLSX 5,000 shared-string rows 13.49 / 11.60 / 11.90 s (1.3.0 refused protection); with 10,000 formulas 19.94 / 14.01 / 13.99 s, 612 MB; PPTX 100 slides 2.76 / 3.82 / 6.02 s; PDF 30 ruled pages 2.82 s, protection 6.51 s.
- 1.3.0 (ROADMAP 6, [quality §5.6](quality/README.md#56-roadmap-6-agreed-data-scale-and-kazakh-organizations)): Kazakh `ORGANIZATION` F1 12.3 → 79.3 % on a fresh KazNERD part (precision 85.4 %, rules 80.0 %; fully hidden 6.0 → 72.3 %) and 12.8 → 75.5 % on KazNERD test (precision 82.0 %, rules 87.0 %, −4.9 points within `QR-07`); `PERSON` and every other part identical to 1.2.1. `QR-07` `PASS` for the routed configuration.
- 1.2.0 → 1.2.1, unchanged: KazNERD `PERSON` F1 94.6 % (rules 33.8 %); TAB, UNER EWT, UNER PUD, WNUT-17 `PERSON` and `ORGANIZATION` recall 0.2–9.6 % (rules only).
- `NOT_EVALUATED`: Kazakh quality outside KazNERD's television news (development error analysis: organizations seen in training 90.7 % found, unseen 28.8 %); formal identifiers, phones, e-mail, postal addresses, commercial terms on real data.

## 3. Test runs

| Run | Date | Result |
| --- | --- | --- |
| Colab source-tree preflight | 2026-11-26 | 409 passed, 16 skipped (13 need Docker and 3 need installed AppContainer). |
| Colab integration, Docker `sha256:b6fbc3bc…` and fresh 1.4.0 AppContainer runtime | 2026-11-26 | 428 passed, 0 failed, 0 skipped. Three targeted Colab tests passed again after the snapshot inventory check. Pinned Structurizr `validate`, production provenance, notebook cell compilation and new links passed. |
| Colab completion (receipts, register, docs; `src/` unchanged) | 2026-11-27 | Source-tree suite: 412 passed, 0 failed, 16 skipped (`NOT_VERIFIED` for this docs-only commit: 13 need Docker, 3 need installed AppContainer; `src/` unchanged since 428/428 run). `provenance.py check` PASS; 0 broken relative Markdown links. |
| Colab recovery lock update, Docker and fresh 1.4.0 AppContainer runtime | 2026-11-27 | Source-only preflight 412 passed, 16 skipped (13 need Docker and 3 need installed AppContainer). Full suite 428 passed, 0 failed, 0 skipped. |
| Provenance cycle source-tree preflight | 2026-11-26 | 380 passed, 16 skipped (13 require Docker and 3 require an installed AppContainer runtime). |
| Provenance cycle final suite, Docker `sha256:b6fbc3bc…` and fresh 1.4.0 AppContainer runtime (scratch install, `src/` unchanged) | 2026-11-26 | **425 passed, 0 failed, 0 skipped**. Pinned Structurizr `validate` passed on the updated C4 model. `provenance.py check` PASS. Kaggle: `ru-provenance-20261126` (audit, two identical preparations, spaCy lineage checks), `ru-transformer-lineage-20261126` (CPU; GPU quota exhausted), `ru-lineage-strip-20261126`. |
| Data policy source-tree preflight | 2026-11-26 | 380 passed, 16 skipped (13 require Docker and 3 require an installed AppContainer runtime). |
| Data policy final suite, Docker `sha256:768a0454…` and 1.4.0 AppContainer runtime (scratch install, `src/` unchanged) | 2026-11-26 | **396 passed, 0 failed, 0 skipped**. Pinned Structurizr `validate` passed. |
| Russian corpus source-tree preflight | 2026-11-26 | 378 passed, 16 skipped (13 require Docker and 3 require an installed AppContainer runtime). |
| Russian corpus final suite, Docker `sha256:f2019a70…` and fresh 1.4.0 AppContainer runtime | 2026-11-26 | **395 passed, 0 failed, 0 skipped**. |
| Shared development MCP configuration | 2026-11-26 | Source tree: 379 passed, 16 skipped (`NOT_VERIFIED`: 13 need Docker, 3 need installed AppContainer runtime). Codex loaded both default servers from the generated configuration. Native Windows MCP initialization and tool discovery passed for Serena, Context7, Playwright, and Task Master. The Claude Code client and the on-demand HTTP endpoints were not exercised. |
| Real-data intake source-tree preflight | 2026-11-26 | 368 passed, 16 skipped (13 require Docker and 3 require the installed AppContainer runtime). |
| Real-data intake final suite, Docker `sha256:f2019a70…` and fresh 1.4.0 AppContainer runtime | 2026-11-26 | **394 passed, 0 failed, 0 skipped**. Pinned Structurizr `validate` and `inspect` passed on the updated C4 model. |
| ROADMAP 7 source tree, no worker | 2026-11-26 | Preflight with repeat experiment: 383 passed, 16 skipped. Final production tree: 368 passed, 16 skipped. The 16 real-worker cases need `PRIVACYGUARD_TEST_IMAGE` (13) and `PRIVACYGUARD_RUNTIME` (3). |
| ROADMAP 7 experimental screening, full suite with Docker and AppContainer | 2026-11-26 | 399 passed, 0 failed, 0 skipped before the surname follow-up. The follow-up's detection and ML pipeline suite passed all 53 tests. |
| ROADMAP 7 final production tree with Docker `sha256:f2019a70…` and fresh 1.4.0 AppContainer installation | 2026-11-26 | **384 passed, 0 failed, 0 skipped**. Installed self-check 5/5 ready. Installed detector sources and model digests matched the production tree. |
| ROADMAP 4 source tree, no worker (preflight) | 2026-11-26 | 330 passed, 14 skipped (need `PRIVACYGUARD_TEST_IMAGE` or `PRIVACYGUARD_RUNTIME`) |
| ROADMAP 4 full suite with `PRIVACYGUARD_TEST_IMAGE` (Docker image `sha256:d686323a…`) and `PRIVACYGUARD_RUNTIME` (AppContainer, final 1.4.0 tree installed as an upgrade over 1.3.0 into a scratch folder) | 2026-11-26 | **384 passed, 0 failed, 0 skipped** |
| C4 model `docs/workspace.dsl` (pinned Structurizr container, loopback) | 2026-11-26 | `validate` OK |
| Relative links and anchors of all Markdown files | 2026-11-26 | 0 broken |

## 4. Limitations and blockers

User-visible (disclosed in [README](../README.md#limitations), the [user guide](user/guide.md), and the window help):
- Names and organization names in Russian and English text are mostly missed. The models read only text with Kazakh letters; a name alone in Russian letters gets rules only.
- Kazakh quality is measured on television news from the training collection; rare organization names are missed far more often, and contracts, letters, and forms are not measured.
- Formal identifiers, phones, e-mail, addresses, and commercial terms are `NOT_EVALUATED` (→ ROADMAP 3); the external profile stays `BLOCK`.
- Images, scans, charts, diagrams, media, embedded objects, Excel formulas that refer to other files, sites or add-ins, PDF curves, annotations and layers are not read (verified TXT only); a value found outside a formula's string literal or in a sheet name gives TXT only. Stored formula results are removed (Excel recalculates them). Text drawn as shapes in a PDF is not text and is not found.
- PDF protection is irreversible; restoration works only in the same Windows account for 365 days; UI is Russian only.
- Installer and `.cmd` launcher are unsigned (→ ROADMAP 5).

Engineering:
- ROADMAP 3 remains blocked for non-public contractual data under `SR-16`. This applies to both authorized research providers (`QR-13`).
- Colab H7 research: the full frozen development plan completed on hosted Tesla T4 across two sessions (audit, four controlled corpus arms reproducing 97,321 deployable Russian learning lines, baselines, six transformer screens, spaCy, Optuna 6/6, three confirmation seeds, ONNX `fp32`/`int8` export, parity, error analysis, and development selection). Neither `spacy/package` nor `export/int8` passed the development screen (`selected_for_qualification: null`); production retains `spacy-ner-v2` and `spacy-k50`. Independent Russian qualification remains `NOT_EVALUATED`. [Quality §14](quality/README.md#14-colab-russian-ner-development).
- Kazakh text is analysed slower than other text: two spaCy pipelines read every Kazakh segment (prose 1.65× of 1.2.1).
- Data blockers for T1 (hypothesis H7): deployable Russian learning data has 482 supervised lines plus 96,839 partially labeled lines (WikiNER, RusLawOD; label precision without human estimate); development has 105 Russian lines; there is no fresh native Russian test cohort. Unresolved dependency: genuine human annotation (two independent reviews, adjudication) of native Russian documents, for example RusLawOD shards 01–10 outside shard 11's act families, to open a development and held_out cohort. A production model with WikiNER in its lineage must ship under CC BY-SA 4.0 with the attributions in `datasets.json`. English web-text precision fails. There is no public Kazakh business text with human entity annotation. KazNERD test is `reported_before` and the fresh KazNERD part has qualified `spacy-k50`, so a successor needs new Kazakh test data.
- Seed spread of the organization model's recipe on development: `ORGANIZATION` F1 75.5–78.0 %, `PERSON` 92.5–95.0 %.
- `IbanRecognizer` keeps Presidio's internal 60 s timeout on one candidate of at most 34 characters; the scan itself is bounded by the 2 s fail-closed pass.

## 5. Model artifacts

[models.json](../evaluation/models.json) is authoritative. Verified on 2026-11-26:
- `spacy-k50` packaged pipeline: repository `src/privacyguard/models/ner-org` and persistent storage `models/checkpoints/spacy-k50-packaged-7cc5b442` (directory digest checked); unreduced `model-best` of every spaCy run of this cycle (k10, k30, k50 seeds 0–2, k50-init) in its Kaggle job output only (its string store holds training tokens).
- MiniLM checkpoints (12, 3, 2 layers) and their ONNX artifacts: persistent storage `models/checkpoints/` and Kaggle outputs, as before.
- Both shipped spaCy pipelines can start continued training (`train_ner.py train --init`).
- Kaggle retains older Optuna SQLite studies (`tune`, `tune-2b`, `tune-2b-k2`). The completed Colab DistilBERT Optuna study (6/6 trials), three-seed checkpoints (`seed0`–`seed2`), and ONNX `fp32`/`int8` export snapshots are verified in persistent storage under `experiments/colab-ru-ner/f4d3530db284862ccedee4d866340c20ec6dcb59/` (`tune-1d5e26b4…`, `seed0-70b8e56f…`, `seed1-a78aba99…`, `seed2-a2c4e5ce…`, `export-214f33db…`). [Completed study](quality/ml/colab-ru-ner-20261126/tune-complete-study.json), [selection](quality/ml/colab-ru-ner-20261126/development-selection.json).
- Unavailable: the unreduced spaCy `model-best` of 1.2.0; checkpoints of screened-only models; seeds 1–2 of every transformer.

## 6. Backup

| Field | Value |
| --- | --- |
| Identifier | `cycle-20261127-colab-complete` |
| Commit | `3298743ace9682dc8ffed31282afde426e471f17` |
| Location | `G:\Мой диск\PrivacyGuard\backups\source` (`.zip`, `.zip.sha256`, `.meta.json`) |
| Restoration check | `backup-source` verified Git tree `0b9f0a8bce73d964c5c354dbb1492e8b4d6e864f`. `restore-source` extracted the archive with SHA-256 `42c0b2510f73f419163124897db830bbf670c9411667434fc124b19155ee62e1`. |

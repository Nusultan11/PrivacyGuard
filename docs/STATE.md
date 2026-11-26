# PrivacyGuard Project State

Type: status. Facts of the current version only; labels follow [QUALITY §1](QUALITY.md#1-status-vocabulary). Earlier states: Git history.

| Field | Value |
| --- | --- |
| Version | 1.2.1 (`pyproject.toml`, `src/privacyguard/__init__.py`, `installer/install.ps1`) |
| Last cycle | 2026-11-26 — repository consolidation: agent instructions, architecture specification, skills (9 → 8), MCP policy and defaults, agreed data budget enforced, model register and checkpoint preservation, continued-training support; no product behaviour change |
| Detection policy | `detection.v6` |
| Production model | `spacy-ner-v2` ([models.json](../evaluation/models.json)): `privacyguard/models/ner`, 9.3 MB, SHA-256 `1c8d71e582555739499f46c85c9854c453271c42d7bca513b30cbae2c244bb07`; `PERSON` on text with Kazakh letters only (D-12) |
| Runtime | Windows 10/11 x64, Python 3.12.10 embeddable, 58 hash-locked packages (7 direct), 314.5 MiB installed |

## 1. Functions and verification status

"Installed program": 1.2.1 installed by `installer/install.ps1` with shortcuts into a test folder as an upgrade over 1.2.0, started by its desktop shortcut, and exercised in Microsoft Edge 158 (Playwright `msedge`, loopback) on 2026-11-25. "Installed runtime": `tests/test_product.py` with `PRIVACYGUARD_RUNTIME` on a fresh install (§3). Rows naming an earlier version keep that version's installed evidence; the code of those functions has not changed since.

| Function | Status | Evidence |
| --- | --- | --- |
| Personal names in Kazakh text found by the model, shown as «вероятно», kept or hidden, protected, restored | `VERIFIED` | Installed program; `test_kazakh_names_from_the_model_are_reviewed_protected_and_restored`, `tests/test_ner.py` |
| Missing, altered, or extra model file stops analysis with a plain message; reinstall repairs it | `VERIFIED` | Installed program (self-check «ПРОБЛЕМА … NER_MODEL_UNAVAILABLE», window message, reinstall); `test_altered_model_is_refused_and_blocks_analysis`, `test_missing_model_never_downloads` |
| Model inference failure or missing output blocks the segment (`SR-12`) | `VERIFIED` (E2) | `test_inference_failure_blocks_the_segment`, `test_missing_artifacts_are_not_a_clean_scan` |
| Column suggestion covers a whole cell also when the model found part of it; result counts only kept values | `VERIFIED` | Installed program (CSV «ФИО»); `test_column_suggestion_covers_a_cell_the_detector_found_only_in_part`, `test_result_counts_only_what_the_person_kept` |
| Install without admin rights, upgrade, self-check | `VERIFIED` | Fresh install 44.6 s; upgrade over 1.2.0 44.6 s; doctor and window self-check 5/5 |
| Two jobs at once (two job threads) | `VERIFIED` | Installed program (six analyses at once); `test_appcontainer_workers_started_at_once_all_succeed`; [receipt](quality/app-1.2.1.json) |
| Shortcuts, «Apps & features» entry, uninstall | `VERIFIED` | Both `.lnk` files run `runtime\pythonw.exe -I -m privacyguard.app`; HKCU entry `DisplayVersion 1.2.1`; `uninstall.ps1 -KeepData` removed all |
| Shortcut launch opens the Edge app window | `VERIFIED` | Windows shell launch started `pythonw.exe` and `msedge --app=http://127.0.0.1:<port>/#…`; window content exercised through Playwright Edge (screen access to Edge declined) |
| Intake: file choice, pasted text, drag-and-drop | `VERIFIED` | Installed program (CSV, text); drag-and-drop and DOCX/XLSX/PDF intake: 1.1.0 installed program and installed runtime |
| Image files refused with a plain explanation | `VERIFIED` | 1.1.1 installed program (PNG); `test_rejected_inputs_have_plain_codes` |
| Review: highlights, keyboard navigation, keep by click or list, locked categories, manual mark everywhere | `VERIFIED` | Installed program; 1.1.1 installed program; `test_preview_pages_cover_every_element_once`, `test_review_keep_add_and_locked` |
| Active review keeps its session; unattended session expires after 30 min with an explanation | `VERIFIED` | 1.1.1 installed program; `test_window_ping_keeps_an_active_review` |
| Reversible protection with output verification (TXT, DOCX, XLSX, CSV) | `VERIFIED` | Installed program (TXT, CSV); installed runtime (DOCX, XLSX, CSV) |
| Confirmations: keep readable, irreversible mode, text-only export, delete keys, show restored values | `VERIFIED` | Installed program; 1.1.1 and 1.1.0 installed programs |
| PDF protection (irreversible); incomplete coverage gives verified TXT; detection failure in such a document blocks | `VERIFIED` | Installed runtime; 1.1.0 installed program; `test_detection_failure_in_incomplete_document_is_not_hidden` |
| Before/after comparison, result facts, download; downloads and unfetched results expire after 15 min | `VERIFIED` | Installed program; 1.1.1 installed program; `test_window_downloads_and_results_expire` |
| Restoration of a protected file and of labeled text | `VERIFIED` | Installed program (labeled text); installed runtime (files) |
| History list; deletion tombstones the scope; a failed tombstone keeps the record | `VERIFIED` | 1.1.1 installed program; `test_forget_fails_closed_when_the_scope_cannot_be_tombstoned` |
| Self-check («Справка» → «Проверить», `privacyguard-doctor`) | `VERIFIED` | Installed program: 5 checks ready |
| 375 px layout without horizontal scroll, visible focus, reduced motion; console free of errors and CSP violations | `VERIFIED` | Installed program at 375×812; 0 console errors and warnings |
| AppContainer isolation; window server token, Host, Origin, CSP, bounded inputs | `VERIFIED` | Installed runtime (`test_appcontainer_denies_network_files_and_processes`); `test_window_api_requires_token_host_and_origin`, `test_window_api_full_flow` |
| Docker document worker (`--network none`) | `VERIFIED` | Docker-backed document and Vault tests (§3) |
| `Workspace` developer example | `VERIFIED` | `test_developer_example_runs` |
| Maintainer tools: persistent storage, Kaggle runner (refuses to replace an existing job), budgeted corpus preparation, corpus audit, continued spaCy training, model register | `IMPLEMENTED` | `tests/test_storage.py`, `tests/test_ml_pipeline.py`; not part of the application (`SR-15`, `SR-16`). The new corpus audit and continued training have not yet run on Kaggle (ROADMAP 6a, 6c) |

## 2. Measurements

Records and receipts: [quality/README.md](quality/README.md).

- Real test sets, 1.1.1 → 1.2.0 on the same samples: KazNERD `PERSON` F1 33.8 → 94.6 %, recall 20.3 → 93.5 %, fully hidden 20.0 → 92.8 %, precision 100 → 95.7 % (paired bootstrap −5.6 to −3.1 points). Other sets and categories unchanged: TAB, UNER EWT, UNER PUD `PERSON` recall 0.2–9.6 %; `ORGANIZATION` recall 0–7.2 % everywhere. `QR-07` `PASS` for the shipped configuration.
- `NOT_EVALUATED`: Kazakh quality outside KazNERD's news domain; formal identifiers, phones, e-mail, postal addresses, commercial terms on real data.
- ML candidates after 1.2.0 (MiniLM 12, 3, and 2 layers): all rejected (resources on prose, or −14.3 points organization precision on KazNERD test); results per model in [models.json](../evaluation/models.json).
- Load, 1.2.1 against 1.2.0 on one host ([receipt](quality/app-1.2.1.json)): CSV analysis 33.61 → 33.74 s; protection and restoration unchanged; prose fixture 9.86 s.

## 3. Test runs

| Run | Date | Result |
| --- | --- | --- |
| Source tree, no worker (preflight of this cycle) | 2026-11-26 | 319 passed, 14 skipped (need `PRIVACYGUARD_TEST_IMAGE` or `PRIVACYGUARD_RUNTIME`) |
| Full suite with `PRIVACYGUARD_TEST_IMAGE` (Docker image `sha256:5c6428d7…`) and `PRIVACYGUARD_RUNTIME` (AppContainer, this tree installed into a scratch folder) | 2026-11-26 (consolidation) | **339 passed, 0 failed, 0 skipped** (6 new tests: agreed budget, per-language training cap, Kaggle job guard, model register, continued spaCy training, corpus audit) |
| C4 model `docs/workspace.dsl` (pinned Structurizr container, loopback JSON-RPC; the MCP client did not reconnect) | 2026-11-26 | `validate` OK; `inspect` reports only missing embedded documentation and decisions (kept in ARCHITECTURE.md) |
| Relative links and anchors of all Markdown files | 2026-11-26 | 0 broken |
| Detector snapshot | 2026-11-26 | Not run: no detection code changed (only an unused Windows structure and unused storage properties were removed) |

Installed-program verification (`QR-09`) does not apply to this cycle: no user-visible function changed. Version 1.2.1 evidence is §1.

## 4. Limitations and blockers

User-visible (disclosed in [README](../README.md#limitations), the [user guide](user/guide.md), and the window help):
- Names in Russian and English text and organization names in all languages are mostly missed. The name model reads only text with Kazakh letters; a name alone in Russian letters gets rules only.
- Kazakh name quality is measured on television news from the training collection; contracts, letters, and forms are not measured.
- Formal identifiers, phones, e-mail, addresses, and commercial terms are `NOT_EVALUATED` (→ ROADMAP 3); the external profile stays `BLOCK`.
- Images, scans, Excel formulas, embedded objects, and special PDF elements are not read (verified TXT only; → ROADMAP 4).
- PDF protection is irreversible; restoration works only in the same Windows account for 365 days; UI is Russian only.
- Installer and `.cmd` launcher are unsigned (→ ROADMAP 5).

Engineering:
- Kazakh text is analysed about 10× slower than other text (about 23,000 characters per second per thread).
- The shipped model saw 306 short KazNERD training sentences equal to KazNERD test sentences; they are excluded from scoring. `prepare` now drops such duplicates.
- Data blockers for T1 (ROADMAP 6): Russian learning data is FactRuEval-2016 only (about 1,100 lines; the 10,000 quota cannot be filled); no fresh `held_out` Kazakh part exists for organizations; English web-text learning data is thin.
- `IbanRecognizer` keeps Presidio's internal 60 s timeout on one candidate of at most 34 characters; the scan itself is bounded by the 2 s fail-closed pass.

## 5. Model artifacts

[models.json](../evaluation/models.json) is authoritative. Verified on 2026-11-26:
- PyTorch seed-0 checkpoints of the 12-, 3-, and 2-layer MiniLM candidates were copied from the Kaggle job outputs (`train`, `train-2b`, `train-2b-k2`) to persistent storage `models/checkpoints/*-pytorch-seed0-*` with SHA-256 verification; ONNX artifacts of all four exported variants are there too. They can start continued training (`train_transformer.py --model <checkpoint>`).
- The shipped spaCy pipeline can start continued training (`train_ner.py train --init`; the sourced pipeline gives identical entities, `test_spacy_training_can_continue_from_the_packaged_model`).
- Optuna studies (`optuna.db`) exist only in the Kaggle outputs of `tune`, `tune-2b`, `tune-2b-k2` (SQLite is refused by persistent storage); every trial is in the committed `tune.json` receipts.
- Unavailable: the unreduced spaCy `model-best` of 1.2.0; checkpoints of screened-only models (XLM-R base, DistilBERT, MiniLM@4); seeds 1–2 of every transformer (only seed 0 is saved).

## 6. Backup

| Field | Value |
| --- | --- |
| Identifier | `cycle-20261126-consolidation` |
| Commit | `c974cff` |
| Location | `G:\Мой диск\PrivacyGuard\backups\source` (`.zip`, `.zip.sha256`, `.meta.json`) |
| Restoration check | `backup-source` verified Git tree `edfb15c` against `HEAD^{tree}`; `restore-source` extracted the archive into a scratch folder with SHA-256 `84e9a4c71b4912a8...` matched |

# PrivacyGuard Project State

Type: status. Records facts of the latest version only. Status labels follow [QUALITY.md §1](QUALITY.md#1-status-vocabulary). Earlier versions: [history/README.md](history/README.md).

| Field | Value |
| --- | --- |
| Version | 1.1.1 (`pyproject.toml`, `src/privacyguard/__init__.py`, `installer/install.ps1`) |
| Product release commit | `c910edc` — feat(product): PrivacyGuard 1.0 desktop app on Presidio |
| Last recorded cycle | 2026-11-24 — engineering review and stabilization (1.1.1): fail-closed Presidio patterns, window lifecycle, storage policy, verification gaps of ROADMAP #1 |
| Policy version | detection `detection.v5` (findings byte-identical; see §5) |
| Runtime | Windows 10/11 x64, Python 3.12.10 embeddable, 58 hash-locked packages (`7` direct deps), 305 MB installed |

## 1. Functions and verification status

"Installed program" means version 1.1.1 installed by `installer/install.ps1` with shortcuts into a test folder (fresh install 235 s, then an upgrade install over it), exercised in the application window (Edge via Playwright, loopback) on 2026-11-24, then removed by `uninstall.ps1`. "Installed runtime" means `tests/test_product.py` with `PRIVACYGUARD_RUNTIME` pointing to that installation (37/37 passed).

| Function | Status | Evidence |
| --- | --- | --- |
| Install without admin rights, upgrade, self-check | `VERIFIED` | Fresh install 235 s, 305 MB; upgrade install over it 42 s; self-check passed (1.1.1) and no longer depends on persistent storage |
| Shortcuts (desktop, Start menu), «Apps & features» entry, uninstall | `VERIFIED` | Both `.lnk` files point to `runtime\pythonw.exe -I -m privacyguard.app`; HKCU uninstall entry `DisplayVersion 1.1.1`; `uninstall.ps1 -KeepData` removed shortcuts, entry and program folder |
| Intake: file choice, pasted text | `VERIFIED` | Installed program (TXT, pasted text); drag-and-drop and DOCX/XLSX/PDF intake unchanged since 1.1.0 (`VERIFIED` there) and covered by the installed runtime |
| Images and scans (PNG, JPG, TIFF…) refused with a plain explanation | `VERIFIED` | Installed program (PNG); `test_rejected_inputs_have_plain_codes` |
| Review: highlights, keyboard navigation, keep by click or list, locked categories | `VERIFIED` | Installed program; `test_preview_pages_cover_every_element_once`, `test_review_keep_add_and_locked` |
| Active review keeps its session (activity ping); unattended session expires after 30 min with an immediate explanation | `VERIFIED` | Installed program (ping after keyboard activity → `active`); `test_window_ping_keeps_an_active_review` |
| Manual mark hides every occurrence | `VERIFIED` | Installed program |
| Column suggestions from table headers | `VERIFIED` | 1.1.0 installed program (XLSX); `test_column_header_suggests_cells_for_review` |
| Reversible protection with output verification (TXT, DOCX, XLSX) | `VERIFIED` | Installed program (TXT); installed runtime (DOCX, XLSX, CSV) |
| Confirmations: keep readable, irreversible mode, text-only export, delete keys, show restored values | `VERIFIED` | Installed program (keep readable, delete keys, restore); 1.1.0 installed program (irreversible, text-only) |
| PDF protection (text removed, irreversible only); incomplete coverage → verified TXT | `VERIFIED` | Installed runtime; 1.1.0 installed program |
| Detection failure in a document with incomplete coverage blocks analysis | `VERIFIED` | `test_detection_failure_in_incomplete_document_is_not_hidden` (E2) |
| Before/after comparison and result facts (author removal reported only when a field was cleared; no history entry when nothing was protected) | `VERIFIED` | Installed program; `test_nothing_to_protect_keeps_no_restore_record`, `test_docx_keeps_markup_and_clears_author` |
| Download of the protected file; downloads and unfetched results expire after 15 min | `VERIFIED` | Installed program; `test_window_downloads_and_results_expire` |
| Restoration of a protected file and of labeled text from a history record | `VERIFIED` | Installed program (TXT file, 5 values; text, 3 values, unknown label kept) |
| History list, deletion tombstones the scope; failed tombstone keeps the record | `VERIFIED` | Installed program (restore after deletion → «Не найдены данные для восстановления»); `test_forget_fails_closed_when_the_scope_cannot_be_tombstoned` |
| Self-check («Справка» → «Проверить», `privacyguard-doctor`) | `VERIFIED` | Installed program: 5 checks ready |
| Responsive layout (1280 px, 375 px without horizontal scroll, all four sections visible), visible focus, reduced motion | `VERIFIED` | Installed program at 375×812: start, review, restore, history, help without overflow |
| Window console free of errors and CSP violations | `VERIFIED` | Installed program: 0 errors, 0 warnings |
| AppContainer isolation (no net/files/procs, memory limit) | `VERIFIED` | Installed runtime (`test_appcontainer_denies_network_files_and_processes`) |
| Window server token, Host, Origin, CSP checks, bounded inputs | `VERIFIED` | `test_window_api_requires_token_host_and_origin`, `test_window_api_full_flow`, `test_window_ping_keeps_an_active_review` |
| Docker document worker (`--network none`) | `VERIFIED` | Image `sha256:f4efd407…` from `containers/parser.Dockerfile`; 74 Docker-backed document and Vault tests passed |
| `Workspace` developer example | `VERIFIED` | `test_developer_example_runs` |
| Persistent storage for maintainer tools (datasets, reports, source backups) | `VERIFIED` (development tool) | `tests/test_storage.py` (9/9); the application no longer reads or writes it (`SR-15`), so it is not a function of the installed program |
| Shortcut launch of the window | `NOT_VERIFIED` | The window was opened with `--no-window` and Playwright; the shortcut target and arguments were checked, not double-clicked |

## 2. Measurements

Details and raw JSON: [quality/README.md](quality/README.md).

- Real data (TAB, UNER EWT, UNER PUD, KazNERD): `PERSON` precision 86.7–100 %, recall 0.2–21.8 %; `ORGANIZATION` recall 0–7.1 %. Unchanged in 1.1.1: findings are byte-identical to 1.1.0 on 19,668 text × 4 language-mode scans.
- Formal identifiers, phones, e-mail, postal addresses, commercial terms on real data: `NOT_EVALUATED`.
- Application load (CSV, 112,004 cells, i.e. above the 100,000-record target, AppContainer, 1.1.1 vs. `016921d` on one host): analysis 32.7–33.1 s (baseline 36.4–38.2 s), protection 21.9–23.1 s, restoration 16.5–18.1 s (noise), RSS 983 MB ([receipt](quality/app-large-csv-1.1.1.json)).

## 3. Test status

| Run | Date | Result |
| --- | --- | --- |
| Full suite with `PRIVACYGUARD_TEST_IMAGE` (Docker) and `PRIVACYGUARD_RUNTIME` (AppContainer, installed 1.1.1) | 2026-11-24 (this cycle) | **268 passed, 0 failed, 0 skipped** |
| `tests/test_product.py` on the installed 1.1.1 runtime | 2026-11-24 (this cycle) | 37 passed, 0 skipped |
| Source tree only (no Docker image, no runtime) | 2026-11-24 (this cycle) | 255 passed, 13 skipped (11 need `PRIVACYGUARD_TEST_IMAGE`, 2 need `PRIVACYGUARD_RUNTIME`) |
| C4 model `docs/workspace.dsl` (Structurizr MCP, local container) | 2026-11-24 (this cycle) | `validate` OK; `inspect` reports only missing embedded documentation and decisions (kept in ARCHITECTURE.md) |

## 4. Known limitations and open problems

Disclosed in [README](../README.md#limitations) and [user guide](user/guide.md):
- Names and organizations in narrative text are mostly missed (no statistical NLP recognizer yet → ROADMAP #2).
- Formal identifiers, phones, e-mail, addresses, commercial terms are `NOT_EVALUATED` on real data (→ ROADMAP #3; external/cloud profile remains `BLOCK` under `SR-09` and `QR-06`).
- Image files are refused; images, scans, Excel formulas, embedded objects, and special PDF elements inside documents are not read (verified TXT export only; → ROADMAP #4).
- PDF protection is irreversible; restoration works only in the same Windows account for 365 days; UI is Russian only (dynamic strings are centralized for localization).
- Installer and `.cmd` launcher are unsigned (SmartScreen warning; → ROADMAP #5).
- The window is verified in Microsoft Edge (Chromium); other browsers are `NOT_VERIFIED`.

Engineering limitations (not user-visible):
- Presidio Analyzer imports spaCy at module load, so the runtime carries spaCy, thinc, numpy and their dependencies (most of the 58 packages and of the 305 MB) although no NLP model is loaded (`NoOpNlpEngine`). Removing them would require patching Presidio; not done.
- `IbanRecognizer`'s country-format check keeps Presidio's internal 60 s timeout on one candidate of at most 34 characters; the scan of the text itself is bounded by the 2 s fail-closed pass.

## 5. Changes in 1.1.1

| Area | Defect | Correction | Evidence |
| --- | --- | --- | --- |
| Detection (`SR-12`) | Presidio predefined recognizers (card, IBAN, crypto, IP) caught regex timeouts after 60 s, logged them and returned partial results as complete | PrivacyGuard pattern pass with Presidio's patterns, flags, checksums and scores; 2 s timeout propagates (D-11) | `test_presidio_recognizer_timeout_blocks_instead_of_dropping`; snapshot byte-identical |
| Diagnostics (`SR-11`) | `IbanRecognizer` logs rejected candidates verbatim to the console | Presidio loggers disabled | `test_presidio_loggers_cannot_print_values` |
| Policy (`PR-07`) | With incomplete coverage, a failed element scan was hidden behind `COVERAGE_INCOMPLETE`; review showed "nothing found" there and protection later failed with `REVIEW_INVALID` | Element block reasons are reported first; analysis stops with the real code | `test_detection_failure_in_incomplete_document_is_not_hidden` |
| Vault (`SR-14`) | `forget` removed the history record even when the tombstone failed | Record is kept and the error reported | `test_forget_fails_closed_when_the_scope_cannot_be_tombstoned` |
| Window (`SR-07`) | Download expiry was checked only when a new file was created; unfetched job results stayed until exit | Expiry on access and every 2 s in the idle loop | `test_window_downloads_and_results_expire` |
| Window (UX) | Review choices live in the window, so an active review of more than 30 min lost its session at «Защитить» | Activity-based keep-alive; unattended sessions still expire and are explained at once | `test_window_ping_keeps_an_active_review`; installed program |
| Workspace | Manual mark during a running protection could change the item dict being read | Items are copied under the Workspace lock | Code review |
| Result screen | «Удалены сведения об авторе» shown when nothing was cleared; empty history record and Vault scope when nothing was protected | Fact reported only for a cleared field; no record without restorable labels | `test_nothing_to_protect_keeps_no_restore_record` |
| Storage (AGENTS.md §3, `SR-15`) | Encrypted Vault/history snapshots could be uploaded to a synced cloud folder; a per-user pointer made the installed self-check (and so installation) depend on the cloud drive | Vault snapshot backup/restore, per-user pointer and storage self-check removed; storage refuses every database | `tests/test_storage.py`, `test_self_check_never_touches_persistent_storage` |
| UI | On a 375 px window «Справка» was scrolled out of the top bar without a cue; clipboard failure unhandled; retention text inaccurate | Compact tabs below 420 px; plain error for copy failure; retention wording in help and README | Installed program |
| Code | Dead code (`VaultAuthority.vault_metadata`, `is_scope_active`, unused imports, `privacyguard-storage` entry point) | Removed | pyflakes clean |
| Docs | STATE 1.1.0 listed `workspace.dsl` as removed while it was kept and referenced | C4 model updated (maintainer tools container) and validated | §3 |

## 6. Backup

| Field | Value |
| --- | --- |
| Identifier | `cycle-20261124-stabilize-final` (supersedes `cycle-20261124-stabilize` of `7cade53`) |
| Commit | `4908cbb` |
| Location | `G:\Мой диск\PrivacyGuard\backups\source` (`cycle-20261124-stabilize-final.zip`, `.sha256`, `.meta.json`) |
| Restoration check | `restore-source` extracted the archive; Git tree `b3e04dc` matched `HEAD^{tree}`; SHA-256 `b8193a206b368ec1...` matched |

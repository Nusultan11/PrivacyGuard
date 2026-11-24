# PrivacyGuard Project State

Type: status. Records facts of the latest version only. Status labels follow [QUALITY.md §1](QUALITY.md#1-status-vocabulary). Earlier versions: [history/README.md](history/README.md).

| Field | Value |
| --- | --- |
| Version | 1.1.0 (`pyproject.toml`, `src/privacyguard/__init__.py`, `installer/install.ps1`) |
| Product release commit | `c910edc` — feat(product): PrivacyGuard 1.0 desktop app on Presidio |
| Last recorded cycle | 2026-11-24 — web application rework on the Presidio core (1.1.0); agent procedure as checklists, `evaluation/load_app.py` and `evaluation/detection_snapshot.py` |
| Policy version | detection `detection.v5` |
| Runtime | Windows 10/11 x64, Python 3.12.10 embeddable, 58 hash-locked packages (`7` direct deps) |

## 1. Functions and verification status

"Installed program" means version 1.1.0 installed by `installer/install.ps1` (fresh install, then an upgrade install over it) and exercised end to end in the application window on 2026-11-24. "Installed runtime" means `tests/test_product.py` with `PRIVACYGUARD_RUNTIME` pointing to that installation (31/31 passed).

| Function | Status | Evidence |
| --- | --- | --- |
| Install without admin rights, upgrade, self-check | `VERIFIED` | Fresh install 54 s, 320 MB; upgrade install 239 s; self-check passed (1.1.0) |
| Shortcuts, «Apps & features» entry, uninstall | `VERIFIED` (1.0); 1.1.0 `NOT_VERIFIED` | 1.1.0 was installed with `-NoShortcuts`; the installer and uninstaller code paths for them are unchanged since 1.0 |
| Intake: drag-and-drop or file choice, pasted text | `VERIFIED` | Installed program (DOCX, XLSX, PDF, TXT text) |
| Images and scans (PNG, JPG, TIFF…) refused with a plain explanation | `VERIFIED` | Installed program; `test_rejected_inputs_have_plain_codes` |
| Review: highlights, paged preview, keyboard navigation, keep by click or list, locked categories | `VERIFIED` | Installed program; `test_preview_pages_cover_every_element_once`, `test_review_keep_add_and_locked` |
| Manual mark hides every occurrence | `VERIFIED` | Installed program |
| Column suggestions from table headers | `VERIFIED` | Installed program (XLSX); `test_column_header_suggests_cells_for_review` |
| Reversible protection with output verification (TXT, DOCX, XLSX) | `VERIFIED` | Installed program; installed runtime |
| Irreversible protection with confirmation | `VERIFIED` | Installed program |
| PDF protection (text removed, irreversible only) | `VERIFIED` | Installed program |
| PDF with incomplete coverage → confirmed verified TXT export | `VERIFIED` | Installed program |
| Before/after comparison with exact replaced ranges | `VERIFIED` | Installed program; `test_window_api_full_flow` |
| Download of the protected file | `VERIFIED` | Installed program |
| Restoration of a protected file | `VERIFIED` | Installed program (DOCX, 6 values); installed runtime |
| Restoration of labeled text, opened from a history record | `VERIFIED` | Installed program |
| History list, search, deletion tombstones scope | `VERIFIED` | Installed program (restore after deletion → «Не найдены данные для восстановления»); `test_forget_makes_restore_impossible` |
| Self-check (`privacyguard-doctor`, «Справка» → «Проверить») | `VERIFIED` | Installed program |
| Responsive layout (desktop, 375 px mobile width), visible keyboard focus, reduced motion | `VERIFIED` | Development window at 1280×800 and 375×812; no horizontal overflow |
| AppContainer isolation (no net/files/procs, memory limit) | `VERIFIED` | Installed runtime (`test_appcontainer_denies_network_files_and_processes`) |
| Window server token, Host, Origin, CSP checks, bounded preview offset | `VERIFIED` | `test_window_api_requires_token_host_and_origin`, `test_window_api_full_flow`; no CSP violations in the window console |
| Docker document worker (`--network none`) | `VERIFIED` | `PRIVACYGUARD_TEST_IMAGE` built from `containers/parser.Dockerfile`; 11 Docker tests passed |
| `Workspace` developer example | `VERIFIED` | `test_developer_example_runs` |
| Opt-in persistent cloud storage, consistent Vault/history backup & restore, bounded local cache (`privacyguard.storage`) | `VERIFIED` (dev/Google Drive); installed app `NOT_VERIFIED` | `tests/test_storage.py` (9/9), live DPAPI Vault round-trip + source restore + 4 real datasets on Google Drive (`SR-15`) |

## 2. Measurements

Details and raw JSON: [quality/README.md](quality/README.md).

- Real data (TAB, UNER EWT, UNER PUD, KazNERD): `PERSON` precision 86.7–100 %, recall 0.2–21.8 %; `ORGANIZATION` recall 0–7.1 %. Unchanged in 1.1.0: findings are byte-identical to 1.0 on 19,692 text × language scans.
- Formal identifiers, phones, e-mail, postal addresses, commercial terms on real data: `NOT_EVALUATED`.
- Application load (CSV, 112,004 cells, AppContainer, 1.1.0): analysis 34.8–35.4 s (1.0 on the same host: 42.4–43.0 s), protection 21.7 s, restoration 16.2 s, RSS 983 MB, first preview page 312 KB ([receipt](quality/app-large-csv-1.1.json)).

## 3. Test status

| Run | Date | Result |
| --- | --- | --- |
| Full suite with `PRIVACYGUARD_TEST_IMAGE` (Docker) and `PRIVACYGUARD_RUNTIME` (AppContainer) | 2026-11-24 (this cycle) | **260 passed, 0 failed, 0 skipped** |
| `tests/test_product.py` on the installed 1.1.0 runtime | 2026-11-24 (this cycle) | 31 passed, 0 skipped |
| Source tree only (no Docker image, no runtime) | 2026-11-24 (this cycle) | 247 passed, 13 skipped (11 need `PRIVACYGUARD_TEST_IMAGE`, 2 need `PRIVACYGUARD_RUNTIME`) |

## 4. Known limitations and open problems

Disclosed in [README](../README.md#limitations) and [user guide](user/guide.md):
- Names and organizations in narrative text are mostly missed (no statistical NLP recognizer yet → ROADMAP #2).
- Formal identifiers, phones, e-mail, addresses, commercial terms are `NOT_EVALUATED` on real data (→ ROADMAP #3; external/cloud profile remains `BLOCK` under `SR-09` and `QR-06`).
- Image files are refused; images, scans, Excel formulas, embedded objects, and special PDF elements inside documents are not read (verified TXT export only; → ROADMAP #4).
- PDF protection is irreversible; restoration works only in the same Windows account for 365 days; UI is Russian only (dynamic strings are centralized for localization).
- Installer and `.cmd` launcher are unsigned (SmartScreen warning; → ROADMAP #5).
- The window is verified in Microsoft Edge (Chromium); other browsers are `NOT_VERIFIED`.

## 5. Simplification summary (2026-11-24)

Removed unused legacy subsystems from stages 6–10 (`llm_gateway`, `llm_gate`, `_llm_*`, `_provider_*`, `computation`, `batch`, `cli`, `agent_plan`, `skills`, `containers/provider.Dockerfile*`, obsolete stage evaluation scripts, and redundant docs `workspace.dsl`, `agent-integration.md`, `developer/core-api.md`) and removed dead provider/computation hooks from `_sandbox.py`, `_parser_isolation.py`, `policies.py`, `vault.py`, and `_vault_store.py`.

| Metric | Before | After | Change |
| --- | ---: | ---: | ---: |
| Maintained tracked files | 136 | 104 | −32 (−23.5 %) |
| Source code (`src/`) | 52 files / 10,728 lines | 40 files / 8,622 lines | −12 files / −2,106 lines (−19.6 %) |
| Active documentation (`README`, `AGENTS`, `docs/` excl. `history/`) | 20 files / 2,442 lines / 180.9 KB | 17 files / 1,403 lines / 100.3 KB | −3 files / −1,039 lines (−44.6 % bytes) |
| Evaluation scripts (`evaluation/`) | 13 files / 2,542 lines | 3 files / 420 lines | −10 files / −2,122 lines (−83.5 %) |
| Test files (`tests/`) | 12 files / 3,670 lines | 7 files / 2,190 lines | −5 files / −1,480 lines (−40.3 %) |
| CLI entry points (`pyproject.toml`) | 4 | 2 | −2 (`privacyguard-chat`, `privacyguard-agent`) |
| Optional dependencies | `pytest`, `psutil` | `pytest` | −1 (`benchmark` / `psutil`) |

## 6. Backup

| Field | Value |
| --- | --- |
| Identifier | `cycle-20261124-procedure` |
| Commit | `dfbd3ec` |
| Location | `G:\Мой диск\PrivacyGuard\backups\source` (`cycle-20261124-procedure.zip`, `.sha256`, `.meta.json`) |
| Restoration check | Extracted archive produced Git tree `8db62a3`; SHA-256 `a1406537cad8e550...` matched |

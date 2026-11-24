# PrivacyGuard Project State

Type: status. Records facts of the latest version only. Status labels follow [QUALITY.md §1](QUALITY.md#1-status-vocabulary). Earlier versions: [history/README.md](history/README.md).

| Field | Value |
| --- | --- |
| Version | 1.0.0 (`pyproject.toml`, `src/privacyguard/__init__.py`) |
| Product release commit | `c910edc` — feat(product): PrivacyGuard 1.0 desktop app on Presidio |
| Last recorded cycle | 2026-11-24 — pinned least-privilege development MCP environment ([api.md §8](developer/api.md#8-development-mcp-servers)) |
| Policy version | detection `detection.v5` |
| Runtime | Windows 10/11 x64, Python 3.12.10 embeddable, 58 hash-locked packages (`7` direct deps) |

## 1. Functions and verification status

"Installed program" means a fresh installation by `installer/install.ps1` exercised in the application window at the 1.0 release (2026-11-24). "Installed runtime" means `tests/test_product.py` with `PRIVACYGUARD_RUNTIME` set (28/28 passed at 1.0).

| Function | Status | Evidence |
| --- | --- | --- |
| Install without admin rights, self-check, shortcuts, uninstall | `VERIFIED` | Fresh install 4 min 13 s, 305 MB, self-check passed (1.0) |
| Analysis of pasted text, CSV, DOCX | `VERIFIED` | Installed program; installed runtime |
| PDF with incomplete coverage → verified TXT export | `VERIFIED` | Installed program |
| Protection of XLSX, TXT, PDF | `VERIFIED` (worker); window `NOT_VERIFIED` | Installed runtime (`test_appcontainer_full_protection`) |
| Manual mark hides every occurrence | `VERIFIED` | Installed program |
| Review: keep items, locked categories, column suggestions | `IMPLEMENTED` | `test_review_keep_add_and_locked`, `test_column_header_suggests_cells_for_review`; window `NOT_VERIFIED` |
| Reversible protection with output verification | `VERIFIED` | Installed program; installed runtime |
| Irreversible protection | `IMPLEMENTED` | `test_irreversible_mode_stores_nothing`; window `NOT_VERIFIED` |
| Restoration of labeled text | `VERIFIED` | Installed program |
| Restoration of a protected file | `VERIFIED` (worker); window `NOT_VERIFIED` | Installed runtime |
| History list / deletion tombstones scope | `VERIFIED` (list); `IMPLEMENTED` (delete) | Installed program (list); `test_forget_makes_restore_impossible` (delete) |
| Self-check (`privacyguard-doctor`, «Помощь» → «Проверить») | `VERIFIED` | Installed program |
| AppContainer isolation (no net/files/procs, memory limit) | `VERIFIED` | Installed runtime (`test_appcontainer_denies_network_files_and_processes`) |
| Window server token, Host, Origin, CSP checks | `IMPLEMENTED` | `test_window_api_requires_token_host_and_origin`, `test_window_api_full_flow` |
| Docker document worker (`--network none`) | `IMPLEMENTED` | Skipped without `PRIVACYGUARD_TEST_IMAGE` (last full Docker run: 0.10.3) |
| `Workspace` developer example | `VERIFIED` | `test_developer_example_runs` |
| Opt-in persistent cloud storage, consistent Vault/history backup & restore, bounded local cache (`privacyguard.storage`) | `VERIFIED` (dev/Google Drive); installed app `NOT_VERIFIED` | `tests/test_storage.py` (9/9), live DPAPI Vault round-trip + source restore + 4 real datasets on Google Drive (`SR-15`) |

## 2. Measurements

Details and raw JSON: [quality/README.md](quality/README.md).

- Real data (TAB, UNER EWT, UNER PUD, KazNERD): `PERSON` precision 86.7–100 %, recall 0.2–21.8 %; `ORGANIZATION` recall 0–7.1 %.
- Formal identifiers, phones, e-mail, postal addresses, commercial terms on real data: `NOT_EVALUATED`.
- Application load (CSV, 112,004 cells, AppContainer): analysis 45.5 s, protection 23.0 s, restoration 18.0 s, RSS 980 MB.

## 3. Test status

| Run | Date | Result |
| --- | --- | --- |
| Source tree, no Docker, no installed runtime | 2026-11-24 (this cycle) | **244 passed, 0 failed, 13 skipped** (11 need `PRIVACYGUARD_TEST_IMAGE`, 2 need `PRIVACYGUARD_RUNTIME`) |
| `tests/test_product.py` on installed runtime | 2026-11-24 (1.0 release) | 28 passed, 0 skipped |

## 4. Known limitations and open problems

Disclosed in [README](../README.md#limitations) and [user guide](user/guide.md):
- Names and organizations in narrative text are mostly missed (no statistical NLP recognizer yet → ROADMAP #2).
- Formal identifiers, phones, e-mail, addresses, commercial terms are `NOT_EVALUATED` on real data (→ ROADMAP #3; external/cloud profile remains `BLOCK` under `SR-09` and `QR-06`).
- Images, scans, Excel formulas, embedded objects, and special PDF elements are not read (verified TXT export only; → ROADMAP #4).
- PDF protection is irreversible; restoration works only in the same Windows account for 365 days; UI is Russian only.
- Installer and `.cmd` launcher are unsigned (SmartScreen warning; → ROADMAP #5).
- Window flows for XLSX, file restoration, irreversible protection, keep/column suggestions, and history deletion are `NOT_VERIFIED` in the installed program; Docker worker tests were not re-run in this cycle (→ ROADMAP #1).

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
| Identifier | `cycle-20261124-mcp-env` |
| Commit | `0eaf033` |
| Location | `G:\Мой диск\PrivacyGuard\backups\source` (`cycle-20261124-mcp-env.zip`, `.sha256`, `.meta.json`) |
| Restoration check | Extracted archive produced Git tree `88563dc`; SHA-256 `ad4e0cbe2b463476...` matched |

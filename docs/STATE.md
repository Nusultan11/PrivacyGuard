# PrivacyGuard Project State

Type: status. This document records the facts of the latest version only. Status labels follow [QUALITY.md §2](QUALITY.md#2-status-vocabulary). Earlier versions are summarized in [history/README.md](history/README.md).

| Field | Value |
| --- | --- |
| Version | 1.0.0 (`pyproject.toml`, `src/privacyguard/__init__.py`) |
| Product release commit | `c910edc` — feat(product): PrivacyGuard 1.0 desktop app on Presidio |
| Last recorded cycle | 2026-11-24, documentation restructuring (no product behavior change) |
| Policy versions | detection `detection.v5`, computation `stage6.v1`, gateway `stage7.v1` |
| Runtime | Windows 10/11 x64, Python 3.12.10 embeddable, 58 locked packages |

## 1. Functions and verification status

"Installed program" means a fresh installation by `installer/install.ps1`, exercised in the application window, recorded at the 1.0 release (2026-11-24). "Installed runtime" means `tests/test_product.py` run with `PRIVACYGUARD_RUNTIME` set (28 of 28 passed at the 1.0 release).

| Function | Status | Evidence |
| --- | --- | --- |
| Installation without administrator rights, self-check, shortcuts, uninstall entry | `VERIFIED` | Fresh install 4 min 13 s, repeat 2 min 48 s, 305 MB, self-check passed |
| Analysis of pasted text | `VERIFIED` | Installed program |
| Analysis and protection of CSV and DOCX | `VERIFIED` | Installed program; installed runtime |
| PDF with incomplete coverage → verified text export | `VERIFIED` | Installed program |
| Protection of XLSX, TXT, and PDF | `VERIFIED` (worker); window flow `NOT_VERIFIED` | Installed runtime (`test_appcontainer_full_protection`) |
| Manual mark hides every occurrence | `VERIFIED` | Installed program |
| Review: keep items, locked categories | `IMPLEMENTED` | `test_review_keep_add_and_locked`; not recorded in the installed program |
| Column header suggestions | `IMPLEMENTED` | `test_column_header_suggests_cells_for_review`; not recorded in the installed program |
| Reversible protection with output verification | `VERIFIED` | Installed program; installed runtime |
| Irreversible protection | `IMPLEMENTED` | `test_irreversible_mode_stores_nothing`; not recorded in the installed program |
| Restoration of labeled text | `VERIFIED` | Installed program |
| Restoration of a protected file | `VERIFIED` (worker); window flow `NOT_VERIFIED` | Installed runtime |
| History list | `VERIFIED` | Installed program |
| History deletion makes restoration impossible | `IMPLEMENTED` | `test_forget_makes_restore_impossible`; not recorded in the installed program |
| Self-check («Помощь» → «Проверить», `privacyguard-doctor`) | `VERIFIED` | Installed program |
| AppContainer isolation denies profile read, write, loopback, DNS, process start, 600 MB allocation | `VERIFIED` | Installed runtime (`test_appcontainer_denies_network_files_and_processes`) |
| Window server token, Host, and Origin checks | `IMPLEMENTED` | `test_window_api_requires_token_host_and_origin` |
| Docker document worker | `IMPLEMENTED`; not run in the 1.0 cycle | Docker tests skip without `PRIVACYGUARD_TEST_IMAGE` |
| Lower-level library: Vault, computation, `LocalBatch`, `LLMGateway` with mock, operator console, agent plan | `IMPLEMENTED`; Docker-dependent tests not run in the 1.0 cycle | Last full Docker run: release 0.10.3, 361 tests ([history](history/README.md#stage-13--error-analysis-0103)) |
| `Workspace` developer example | `VERIFIED` | `test_developer_example_runs` |

## 2. Measurements

Details and raw results are in the [quality report](quality/README.md).

- Real data (TAB, UNER EWT, UNER PUD, KazNERD): `PERSON` precision 86.7–100 %, recall 0.2–21.8 %; `ORGANIZATION` recall 0–7.1 %.
- Formal identifiers, phones, e-mail, postal addresses, commercial terms on real data: `NOT_EVALUATED`.
- `LocalBatch`, 100,000 CSV records, AppContainer: 88.6 s, 0 rejected, 0 unprocessed, peak RSS 237 MB.
- Application, CSV of 112,004 cells: analysis 45.5 s, protection 23.0 s, restoration 18.0 s, RSS 980 MB.

## 3. Test status

| Run | Date | Result |
| --- | --- | --- |
| Source tree, no Docker, no installed runtime | 2026-11-24 (this cycle) | 350 passed, 45 skipped. Skips: 43 need Docker image IDs (`PRIVACYGUARD_TEST_IMAGE`, `PRIVACYGUARD_TEST_PROVIDER_IMAGE`), 2 need `PRIVACYGUARD_RUNTIME` |
| `tests/test_product.py` on the installed runtime | 2026-11-24 (1.0 release) | 28 of 28 passed |
| Full suite with real Docker workers | Last run at release 0.10.3 | 361 passed, 0 skipped |

## 4. Known limitations

These affect users and are disclosed in the [README](../README.md#limitations) and the [user guide](user/guide.md).

- Names and organizations in narrative text are mostly missed (section 2). Review before protection is required.
- Quality for IIN, BIN, document numbers, SNILS, accounts, cards, phones, and e-mail on real documents is not measured.
- Images, scans, Excel formulas, embedded objects, and special PDF elements are not read. Such documents are saved only as verified text.
- PDF protection is irreversible; PDF restoration is unavailable.
- Restoration works only in the Windows account that protected the document, for 365 days.
- The interface is in Russian only.

## 5. Open technical problems

| Problem | Impact | Next step |
| --- | --- | --- |
| No statistical recognizer for `PERSON` and `ORGANIZATION` | Low recall in free text | ROADMAP item 1 |
| No admissible real data for formal identifiers | `QR-06` cannot be evaluated; cloud profile stays `BLOCK` | ROADMAP item 2 |
| Installer and `.cmd` are not code-signed | SmartScreen warning; no publisher verification | ROADMAP item 4 |
| Window flows for XLSX, file restoration, irreversible protection, review keep, column suggestions, and history deletion not recorded in the installed program | `QR-09` not met for these functions | Verify at the next installed-program run |
| Docker-dependent tests not run since 0.10.3 | Library and console profile not re-verified on 1.0 | Run with `PRIVACYGUARD_TEST_IMAGE` and `PRIVACYGUARD_TEST_PROVIDER_IMAGE` |
| `docs/workspace.dsl` not validated by Structurizr in this environment | Model syntax unverified | Validate with Structurizr CLI |

## 6. Closed capabilities

| Capability | Status | Condition to open |
| --- | --- | --- |
| Cloud or external provider profile, HTTPS route | `BLOCK` (`ROUTE_UNQUALIFIED`) | [`SR-09`](security-model.md#sr-09-external-communication) and [`QR-06`](QUALITY.md#qr-06-external-profile-qualification) |
| Projections or results for Claude Code, Codex, or other native AI clients | `BLOCK` | `SR-09` |
| OS-level egress restriction of the trusted process | `NOT_EVALUATED` | Qualification under `SR-09` |

## 7. Backup

| Field | Value |
| --- | --- |
| Identifier | `stage-14-20261124` |
| Commit | `c910edc` |
| Location | `C:\Users\nurs\backups\privacyguard` (`stage-14-20261124.zip`, `.sha256` receipt, `privacyguard_ai-1.0.0-py3-none-any.whl`) |
| Restoration check | Extracted archive produced Git tree `81988cc`; checksums matched |

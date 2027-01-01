# Mixed-format folder export checks for 1.40.1

Scope: [D-53, D-62](../decisions/0053-folder-export.md), roadmap item 10, on synthetic E2/E4 fixtures across all six supported formats (TXT, CSV, DOCX, XLSX, PPTX, PDF). Detection rules, recognition models, thresholds and `detection.v40` did not change, and no ML recognition-quality claim follows from these checks.

## Engineering fixes

| Area | Finding and resolution |
| --- | --- |
| History concurrency | `_History._connect()` in `src/privacyguard/_history.py` opened `history.db` (`synchronous=EXTRA`, `isolation_level=IMMEDIATE`) without an in-process lock, risking SQLite lock contention (`VAULT_UNAVAILABLE`, counted toward `MAX_FAULTS`) when up to 16 bulk workers record masked markers concurrently. Added a `threading.Lock` matching `AuditLog`. |
| Resume memory & admission | `bulk.py` `admit()` previously read full file bytes into RAM before checking whether a verified output copy already existed and before draining in-flight bytes (`MAX_IN_FLIGHT`). Verified copies on resume now verify source integrity via pinned streaming `_stream_digest()` without allocating file blobs, and unsaved files drain `pending` against `lstat().st_size` before reading `blob` (re-checked authoritatively after read). |
| 100,000-file snapshot handle spike | Observed during Run 1 of the 100,000-file run (`parent_handles_peak = 100,301` vs `893–896` during processing): `ThreadPoolExecutor.map()` eagerly materialized all 100,000 `Future` objects at once, each holding a synchronization handle on Windows. `_manifest()` now batches `map()` in 1,000-entry chunks matching the progress notice cadence. |

## Scale and recovery (100,000 mixed-format files)

Synthetic `bulk-all-formats-v1` corpus ([receipt](bulk-100000-all-1.40.1.json)): **100,000 distinct supported files** (60,000 TXT, 20,000 CSV, 7,000 DOCX, 5,000 XLSX, 4,000 PPTX, 4,000 PDF; 70.63 MB input, 619,889 spreadsheet cells) on a fresh scratch installation of `1.40.1` (`ebdee4c`, Windows AppContainer worker, 12 workers).

Host: AMD Ryzen 7 5800HS (16 logical processors), 15.4 GB RAM, Windows 11 Pro (`10.0.26300`), shared workstation (not a dedicated host).

| Run of the same command | Rechecked | Saved | Wall time | Throughput (saved/s) | Peak parent / tree RSS | Peak handles | Workers left |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 · Fresh start, killed at 8 | 0 | 8 | 180.6 s (178.9 s snapshot) | 0.04 | 1.91 / 1.99 GiB | 100,301 (fixed after run) | 0 |
| 2 · Resumed, killed at 30,000 | 8 | 29,992 | 9,210.8 s | 3.26 | 2.50 / 2.95 GiB | 893 | 0 |
| 3 · Resumed, killed at 60,000 | 30,000 (87.1 s) | 30,000 | 9,415.4 s | 3.19 | 2.60 / 3.04 GiB | 895 | 0 |
| — · Unplanned server restart at 60,496 | — | 496 | — | — | — | — | 0 (0 `.partial`) |
| 4 · Resumed (`--resume`), exit 0 | 60,496 (526.3 s) | 39,504 | 12,437.2 s | 3.18 | 2.62 / 2.87 GiB | 896 | 0 |
| 5 · Full recheck, exit 0 | 100,000 | 0 | 1,482.1 s | — | 227.7 / 211.1 MiB | 566 | 0 |

- **Reconciliation and integrity:** all 100,000 outputs verified by format (TXT/CSV line counts and zero fixture addresses; DOCX/XLSX/PPTX valid ZIP/XML with `Ref` preserved, fixture address removed, author metadata cleared; PDF readable via PyMuPDF with `Ref` preserved, fixture address and personal name redacted, author metadata cleared). Result: **0 mismatches, 0 failed files, 0 `.partial` leftovers, 0 orphan workers**.
- **Stability:** throughput remained flat across the entire 100,000-file run (`1,486–1,569 s` per 5,000 mixed files; ~3.18–3.38 files/s). Host CPU averaged 81.3–85.4 %. Rechecking 30,000 mixed files after kill #2 took 87.1 s (~344 files/s) vs 814 s on TXT/CSV in `1.34.0`.
- **Storage at 100,000 files:** outputs `80.37 MB`; local data folder `116.88 MB` (`journal.db` `69.64 MB`, `audit.db` `41.50 MB`, `history.db` `5.71 MB`, `vault` `33.3 KB` constant).

## Verification

- Automated tests in [test_folder_export.py](../../tests/test_folder_export.py) cover all six formats (including partial-coverage PDF fallback to verified TXT, duplicates, damaged PDF/Office, and post-export deletion), mid-job and cross-resume organization policy changes (`ORG_POLICY_INVALID`, `BULK_OTHER_RULES`), streaming resume recheck (`SOURCE_CHANGED`, `BULK_COPY_KEPT`), 16-thread `_History` concurrency, and `_manifest()` future batching.
- Full test suite verified on the fresh `1.40.1` scratch AppContainer installation and Linux Docker worker (`privacyguard-parser:test`), plus `evaluation/provenance.py check` (`PASS`).

`NOT_VERIFIED`: physical sleep and dedicated Windows host (run executed on a shared workstation). Post-fix 100,000-file snapshot handle consumption was subsequently verified on `1.40.1` (`parent_handles_peak = 1,580` vs `100,301`, [receipt](bulk-100k-manifest-handles-1.40.1.json)).

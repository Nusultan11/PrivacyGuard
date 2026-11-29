---
name: verification-release
description: Test, measure, package, and document PrivacyGuard changes, and optimize speed or memory only with evidence. Use when writing or choosing tests, checking regressions, verifying an installed build, profiling or benchmarking with evaluation/load_app.py, changing installer/, the lock file, runtime dependencies, the Docker image, versions, doctor self-checks, or updating STATE, ROADMAP, specifications, guides, or the source backup. Recognition quality belongs to ml-data-evaluation.
---

# Verification and Release

## Purpose
Every claim has evidence of the right class; every release is reproducible, pinned, and documented once.

## Activate when
- A change needs evidence, concerns speed, memory, or start-up, affects what ships or how it installs, or a document must change with the code.

## Decision rules
1. Choose the test level by risk: unit for pure logic; real worker (Docker or AppContainer) for formats, isolation, and Vault; installed program for user-visible flows (`QR-09`).
2. Test behaviour and contracts, not internals: normal, boundary, and adverse input; each rejection asserts its code and that no content leaked. Mock only what is external and slow.
3. One test per behaviour; delete a test only for removed behaviour or equivalent retained coverage.
4. Performance: profile first (`cProfile`, `tracemalloc`, `perf_counter`); remove work, then improve the algorithm, then batch I/O, then bounded caching; parallelism last, within worker limits.
5. Measure with the median of at least three interleaved `load_app.py` runs on one host (`QR-10`).
6. Runtime dependencies go in `installer/runtime-requirements.in`, are locked by `installer/lock.py`, and are checked by `privacyguard.doctor`; justify installed-size growth.
7. Documentation: update the owning document in place (AGENTS.md §2), link instead of restating, delete obsolete text; new files only for measurement receipts.

## Requirements
- Release gate `QR-12`, plus an upgrade over the previous version and an uninstall.
- Installer and image follow `SR-13`; version bumped in three files together.
- Research-pipeline E2 fixtures verify admission, role separation, leakage and stage recovery contracts. Hosted execution evidence names the provider and actual runtime (QR-13). E1 requires independent cohorts. Status uses the [QUALITY §1](../../../docs/QUALITY.md#1-status-vocabulary) vocabulary with its evidence.

## Prohibited
- A flaky test, an assertion on incidental text, or a weakened assertion to pass.
- An optimization that weakens a check, limit, or fail-closed path, or changes findings.
- Comparing timings across hosts or isolation profiles; verifying in the source tree what only the installed program proves.
- An unpinned or run-time-downloaded package; editing `docs/history/`.

## Verification
- Use `--require-no-skips` with both Docker and AppContainer for the release gate. Record unavailable checks as `NOT_VERIFIED` in STATE. The [CI matrix](../../../docs/developer/api.md#6-tests-and-verification) assigns each integration test to its own platform.
- Every relative link and anchor resolves; STATE records test runs and the verified backup.

---
name: verification-release
description: Test, measure, package, and document PrivacyGuard changes, and optimize speed or memory only with evidence. Use when writing or choosing tests, checking regressions, verifying an installed build, profiling or benchmarking with evaluation/load_app.py, changing installer/, the lock file, runtime dependencies, the Docker image, versions, doctor self-checks, or updating STATE, ROADMAP, specifications, guides, or the source backup. Recognition quality belongs to ml-data-evaluation.
---

# Verification and Release

## Purpose
Every claim has matching evidence; every release is reproducible, pinned, verified on an installed build, and documented once.

## Activate when
- Verifying a change, profiling or benchmarking performance, changing dependencies or the installer, bumping versions, or updating STATE, ROADMAP, and guides.

## Decision rules
1. Match test level to risk: unit tests for logic; real worker (Docker or AppContainer) for formats, isolation, and Vault; installed program for user-visible or model changes (`QR-09`).
2. Test behaviour and contracts on normal, boundary, and adverse input; assert error codes and zero content leakage.
3. Profile before optimizing (`cProfile`, `tracemalloc`, `perf_counter`); compare medians of ≥ 3 interleaved `load_app.py` runs on the same host (`QR-10`).
4. Runtime dependencies go in `installer/runtime-requirements.in`, locked by `installer/lock.py`, verified by `privacyguard.doctor`.
5. Update the owning document in place (AGENTS.md §2), link instead of duplicating, and delete obsolete text.

## Requirements
- Meet `QR-12` release criteria: tests pass (unavailable environments recorded as `NOT_VERIFIED`), fresh install passes `tests/test_product.py` and affected UI flows, `QR-08` holds, limitations and evidence class are disclosed.
- Installer and Docker image stay hash/digest-pinned (`SR-13`); bump version in `pyproject.toml`, `src/privacyguard/__init__.py`, and `installer/install.ps1` together.
- Installer scopes: per-user install is verifiable without rights; machine scope, managed policy installation and `QuietUninstallString` need an elevated account and stay `NOT_VERIFIED` without one. Measure enterprise load with `evaluation/load_enterprise.py`.
- Use [QUALITY §1](../../../docs/QUALITY.md#1-status-vocabulary) status labels honestly.

## Prohibited
- Flaky tests, weakened assertions, or reporting skipped/unrun checks as passes.
- Unpinned or runtime-downloaded packages or models (`SR-13`).
- Comparing timings across different hosts or isolation profiles.

## Verification
- Run full suite (`--require-no-skips` when both Docker and AppContainer are available; otherwise record unavailable checks as `NOT_VERIFIED` in STATE).
- Verify links, update STATE, and record a verified source backup (`python -m privacyguard.storage backup-source`).

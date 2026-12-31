---
name: verification-release
description: Verification and Release. Use for release qualification, profiling, packaging or installed verification.
---

# Verification and Release

## Purpose
Every claim has matching evidence; every release is reproducible, pinned, verified on an installed build, and documented once.

## Activate when
Use for environment coverage, dependencies, benchmarks or release evidence. Routine edits follow AGENTS §4.

## Decision rules
Map changed contracts to fast tests, installed paths and the two hosted workflows. Reject CI drift, floating actions and job credentials beyond the task. Require [QR-12](../../../docs/QUALITY.md#qr-12-release-criteria) before production.
1. Test behaviour and contracts on normal, boundary, and adverse input; assert error codes and zero content leakage.
2. Profile before optimizing (`cProfile`, `tracemalloc`, `perf_counter`); compare medians of ≥ 3 interleaved `load_app.py` runs on the same host (`QR-10`).
3. Runtime dependencies go in `installer/runtime-requirements.in`, locked by `installer/lock.py`, verified by `privacyguard.doctor`.

## Requirements
- Installer and Docker image stay hash/digest-pinned (`SR-13`); generate SHA-256 pins from runtime inputs only. Exclude training packages.
- Installer scopes: per-user install is verifiable without rights; machine scope, managed policy installation and `QuietUninstallString` need an elevated account and stay `NOT_VERIFIED` without one. Measure enterprise load with `evaluation/load_enterprise.py`.
- Use [QUALITY §1](../../../docs/QUALITY.md#1-status-vocabulary) status labels honestly.

## Prohibited
- Flaky tests, weakened assertions, or reporting skipped/unrun checks as passes.
- Unpinned or runtime-downloaded packages or models (`SR-13`).
- Comparing timings across different hosts or isolation profiles.

## Verification
Use [AGENTS §4](../../../AGENTS.md#4-engineering-autonomy-and-workflow) for suite, installed and recovery triggers. Record build, environment, skips and receipt. Keep development signatures separate from publisher trust, download reputation and managed deployment.

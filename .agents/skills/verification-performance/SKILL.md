---
name: verification-performance
description: Test, verify, and measure PrivacyGuard changes, and optimize speed or memory only with evidence. Use when writing or choosing tests, checking regressions, verifying security controls or an installed build, profiling, benchmarking with evaluation/load_app.py, or changing code for performance.
---

# Verification and Performance

## Activate when

- Any change needs evidence, or a task concerns speed, memory, or start-up time. Commands: [api.md §6](../../../docs/developer/api.md#6-tests-and-verification).

## Tests

1. Pick the level by risk: unit for pure logic; real worker (Docker or AppContainer) for formats, isolation, and Vault; installed program for user-visible flows (`QR-09`).
2. Cover normal, boundary, and adverse input: malformed, oversized, hostile file, forged reference, timeout. Each rejection asserts its code and that no content leaked.
3. Test security controls against the real mechanism, not mocks (`QR-08`).
4. Bug fix: write the failing test first. Detection refactor: byte-identical `evaluation/detection_snapshot.py` against the previous commit in a detached worktree.
5. Fixtures are synthetic and never real personal data; they prove correctness, not recognition quality (`QR-02`).
6. A skip is not a pass; a flaky test is a defect. Report counts and reasons.

## Performance

7. Profile before changing code (`cProfile`, `tracemalloc`). Optimize only the measured hotspot.
8. Order of fixes: algorithm (no quadratic scans over cells or segments), then batched I/O (one Vault transaction, D-06), then caching.
9. Measure with `evaluation/load_app.py` on the same host and isolation profile against the previous commit; median of at least three runs; record wall time, peak memory, counts, host (`QR-10`); store the receipt in `docs/quality/`.
10. Reject any optimization that weakens a check, limit, or fail-closed path, or changes findings.

## Critical failure modes

- Verifying in the source tree what only the installed program proves.
- Comparing timings across hosts or isolation profiles.

## Done when

Full suite with Docker image and runtime: 0 failures, 0 skips, or the gap recorded as `NOT_VERIFIED` in STATE.

Sources: Google, *Software Engineering at Google* ch. 11–14; Knuth, Computing Surveys 1974; Gregg, USE Method; Python profiling documentation.

---
name: verification-performance
description: Test, verify, and measure PrivacyGuard changes, and optimize speed or memory only with evidence. Use when writing or choosing tests, checking regressions, verifying security controls or an installed build, profiling, benchmarking with evaluation/load_app.py, or changing code for performance. Recognition quality belongs to ml-data-evaluation.
---

# Verification and Performance

## Activate when

- A change needs evidence, or a task concerns speed, memory, or start-up time. Commands: [api.md §6](../../../docs/developer/api.md#6-tests-and-verification); gates: AGENTS.md §6.

## Tests

1. Choose the level by risk: unit for pure logic; real worker (Docker or AppContainer) for formats, isolation, and Vault; installed program for user-visible flows (`QR-09`).
2. Test behaviour and contracts, not internals. Cover normal, boundary, and adverse input: malformed, oversized, hostile file, forged reference, timeout. Each rejection asserts its code and that no content leaked.
3. Test security controls against the real mechanism (`QR-08`). Mock only what is external and slow.
4. Deterministic tests only; a flaky test is a defect. No duplicate test of the same behaviour; no assertion on incidental text.

## Performance

5. Profile with `cProfile`, `tracemalloc`, `perf_counter`.
6. Fix order: remove work, then algorithm, then batched I/O (one Vault transaction, D-06), then bounded caching with an invalidation rule. Parallelism last, within worker limits.
7. Median of at least three `evaluation/load_app.py` runs per commit (`QR-10`).
8. Reject any optimization that weakens a check, limit, or fail-closed path, or changes findings.

## Critical failure modes

- Verifying in the source tree what only the installed program proves.
- Comparing timings across hosts or isolation profiles.

Sources: Winters et al., *Software Engineering at Google* ch. 11–14; Knuth, Computing Surveys 1974; Gregg, USE Method; Python profiling docs.

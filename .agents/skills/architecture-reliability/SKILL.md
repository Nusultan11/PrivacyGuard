---
name: architecture-reliability
description: Design and change PrivacyGuard structure simply and reliably. Use when adding a feature or module, refactoring across modules, choosing a dependency or design, recording a decision, or changing error handling, timeouts, resource limits, concurrency, transactions, start-up, shutdown, or recovery.
---

# Architecture and Reliability

## Activate when

- A change spans modules, adds a component or dependency, or alters failure, lifecycle, or concurrency behaviour.

## Procedure

1. Understand first: read the owning spec sections and trace the code path end to end. Name the requirement ID the change serves.
2. Make the smallest complete change. Extend an existing extension point (`Workspace`, `RecognizerRegistry`, worker RPC, `storage`) before adding a module. No layer, option, or abstraction without a second real caller.
3. Reuse the standard library and existing dependencies. A new dependency needs a `D-*` decision and a lock entry.
4. Keep boundaries: trusted process, worker, window. Data crosses only as validated schema (DocumentIR, API JSON). `Workspace` stays the single product API.
5. Bound everything: every wait has a timeout, every buffer a size limit ([ARCHITECTURE.md §6](../../../docs/ARCHITECTURE.md#6-resource-limits)).
6. Make multi-step state changes atomic or compensated: one transaction, tombstone before delete, delete the new Vault scope on failed verification. A crash leaves no partial output.
7. Recover idempotently at start (verify Vault, purge expired). No retry that hides a failure.
8. Concurrency: shared state guarded; short SQLite transactions with lock timeouts; jobs finish before shutdown.
9. One stable error code per failure mode, with a plain message in `messages.py`.
10. Record decisions as `D-*` in ARCHITECTURE.md and update `workspace.dsl` with it.
11. Delete dead code and outdated text in the same change; each fact lives in one document.

## Critical failure modes

- Speculative generality or a parallel path beside an existing one.
- Silent degradation instead of a coded failure.
- Memory proportional to file size without a limit.

## Done when

Design, code, specs, and tests agree; failure paths are tested; no unused code remains.

Sources: Ousterhout, *A Philosophy of Software Design*; Parnas, CACM 1972; Google SRE Book ch. 22; Nygard, *Release It!* (timeouts, fail fast).

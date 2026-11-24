---
name: architecture-reliability
description: Design, build, and debug PrivacyGuard backend structure simply and reliably. Use when adding a feature, module, or dependency, refactoring across modules, recording a decision, changing Workspace or worker contracts, SQLite or Vault transactions, schema or migrations, error handling, timeouts, limits, concurrency, start-up, shutdown, recovery, or when investigating a failure.
---

# Architecture, Backend, Storage, Reliability

## Activate when

- A change spans modules, alters a contract, persistence, lifecycle, or failure behaviour, or a defect needs a root cause.

## Design

1. Read the owning spec section; trace the code path end to end; name the requirement ID served. No requirement: stop.
2. Extend an existing extension point (`Workspace`, `RecognizerRegistry`, worker RPC, `storage`) before adding a module. No layer, option, or abstraction without a second real caller.
3. Reuse the standard library and locked dependencies. A new dependency needs a `D-*` decision and a lock entry.
4. Keep trust boundaries: trusted process, worker, window. Data crosses only as validated schema (DocumentIR, API JSON). `Workspace` stays the single product API.
5. Bound every wait, buffer, and loop ([limits](../../../docs/ARCHITECTURE.md#6-resource-limits)). Avoid quadratic scans over cells or segments.
6. One stable error code per failure mode; plain message in `messages.py`.
7. Record decisions as `D-*` in ARCHITECTURE.md and update `workspace.dsl` with them. Delete dead code and stale text in the same change.

## Storage

8. Multi-step state changes: one SQLite transaction or compensation (tombstone before delete; delete the new Vault scope on failed verification). A crash leaves no partial output.
9. Short transactions with lock timeouts; batch reads (D-06). Keep rollback journals (`journal_mode=delete`): the Vault's multi-file atomic commit does not work under WAL. Schema change: versioned, forward migration tested on a copy of the old schema; never drop data silently.
10. Store a field only with a purpose and an expiry. Synced folders are not databases: Vault and history stay on the local volume (D-08, `SR-15`).

## Reliability and debugging

11. Reproduce first; write the failing test; find the root cause; fix it there. No symptom patch, silent `except`, or retry that hides a failure.
12. Recover idempotently at start (verify Vault, purge expired). Jobs finish before shutdown.
13. Diagnostics carry codes and counts, never content (`SR-11`).

## Critical failure modes

- Parallel path beside an existing one; speculative generality.
- Silent degradation instead of a coded failure.
- Memory proportional to input without a limit.

## Done when

Design, code, specs, and tests agree; each failure path and the regression are tested; no unused code remains.

Sources: Ousterhout, *A Philosophy of Software Design*; Parnas, CACM 1972; Google SRE Book ch. 12, 22; Nygard, *Release It!*; SQLite docs: atomic commit, WAL, "How to Corrupt"; Zeller, *Why Programs Fail*.

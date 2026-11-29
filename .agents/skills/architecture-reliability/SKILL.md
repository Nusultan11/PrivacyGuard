---
name: architecture-reliability
description: Design, build, and debug PrivacyGuard backend structure simply and reliably. Use when adding a feature, module, or dependency, refactoring across modules, recording a decision, changing Workspace or worker contracts, SQLite or Vault transactions, schema or migrations, error handling, timeouts, limits, concurrency, start-up, shutdown, recovery, or when investigating a failure.
---

# Architecture, Backend, Reliability

## Purpose
Keep the system small, bounded, and correct under failure; find root causes.

## Activate when
- A change spans modules, alters a contract, persistence, lifecycle, or failure behaviour, or a defect needs a root cause.

## Decision rules
1. Read the owning section of [ARCHITECTURE.md](../../../docs/ARCHITECTURE.md); trace the code path end to end; name the requirement served.
2. Extend an existing extension point (`Workspace`, `RecognizerRegistry`, worker RPC, `storage`) before adding a module. `Workspace` stays the single product API.
3. A new dependency or an enduring trade-off needs a `D-*` decision.
4. Data crosses trust boundaries (trusted process, worker, window) only as validated schema (DocumentIR, API JSON).
5. One stable error code per failure mode; plain message in `messages.py`.
6. Use one SQLite transaction or idempotent compensation. Tombstone before delete and revoke new scopes on any failure before publishing the history record. A crash leaves no partial output.
7. Short transactions with lock timeouts; batch reads (D-06); rollback journal (`journal_mode=delete`), never WAL for the Vault.
8. Schema change: versioned forward migration tested on a copy of the old schema.
9. Debugging: reproduce, write the failing test, fix where the fault originates.

## Requirements
- Bound every wait, buffer, queue, and loop ([limits](../../../docs/ARCHITECTURE.md#12-resource-limits)). Check admission and idle cleanup separately. Avoid quadratic scans over cells or segments.
- Start-up recovery is idempotent (verify the Vault, purge expired scopes); jobs finish before shutdown.
- Delete dead code in the same change. Scope research resource limits to the operation or run. Share evaluation code across research providers and verify stage artifacts on recovery (D-20). Dataset eligibility belongs to QUALITY.md.

## Prohibited
- A parallel path beside an existing one.
- Silent degradation, bare `except`, or a retry that hides a failure.
- Memory proportional to input without a limit; synced folders used as databases (D-08).

## Verification
- Tests for the normal path and every new failure mode, including crash or interruption points.
- Architecture change: `workspace.dsl` and ARCHITECTURE.md updated together and validated (AGENTS.md §4.3).

---
name: architecture-reliability
description: Architecture, Backend, Reliability. Use for backend contracts, transactions, bounded resource use or failure recovery.
---

# Architecture, Backend, Reliability

## Purpose
Keep the system small, bounded, and correct under failure; find root causes.

## Activate when
Trace a failing path or a change across modules, lifecycle or schema.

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
- Specify compatibility for API, schema and worker changes. Test unknown fields, limits, cancellation races and stale responses through the caller. Keep presentation, policy decisions and persistence in their owning modules.
- Bound every wait, buffer, queue, and loop ([limits](../../../docs/ARCHITECTURE.md#12-resource-limits)). Check admission and idle cleanup separately. Avoid quadratic scans over cells or segments.
- Start-up recovery is idempotent (verify the Vault, purge expired scopes); jobs finish before shutdown.
- Delete dead code in the same change. Scope research resource limits to the operation or run. Share evaluation code across research providers (D-20). Dataset eligibility belongs to QUALITY.md.

## Prohibited
- A parallel path beside an existing one.
- Silent degradation, bare `except`, or a retry that hides a failure.
- Memory proportional to input without a limit; synced folders used as databases (D-08).

## Verification
- Tests for the normal path and every new failure mode, including crash or interruption points.
- Architecture change: `workspace.dsl` and ARCHITECTURE.md updated together and validated (AGENTS.md §4).

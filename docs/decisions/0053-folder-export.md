# 53. Save explicitly authorized folder exports one document at a time

Date: 2026-12-16

## Status

Accepted

## Context

The interactive queue retains inputs and results for review. Large exports must survive restarts without storing those inputs or creating restoration rights.

## Decision

The installed folder command uses Workspace one file at a time, with explicit irreversible export to a separate local directory. It shares the server lifetime lock. SQLite in the local data folder holds input SHA-256, ordinal, DPAPI-sealed job binding and receipts. A verified output is saved inside the chosen directory and linked without replacement after flushing.

## Consequences

Resume rechecks input and output digests and retries missing outputs. No durable document queue, additional restore authority or background service. Version 2 seals an ordered snapshot of relative path and input hashes before publication. A missing source keeps its ordinal. Identical bytes share a receipt only within one extension. The binding includes destination identity, account (DPAPI), language, package and policy. The CLI reloads policy before processing and publication. Windows directory handles deny deletion during traversal. Only the sealed random partial name is eligible for cleanup. Reconcile a complete fragment by SHA-256 or regenerate after a short write. Never adopt a pre-existing output without its receipt. Version 1 lacks a complete snapshot and cannot be migrated safely. Window review retains its existing limits.

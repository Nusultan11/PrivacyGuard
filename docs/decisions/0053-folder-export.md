# 53. Save explicitly authorized folder exports one document at a time

Date: 2026-12-16

## Status

Accepted

## Context

The interactive queue retains inputs and results for review. Large exports must survive restarts without storing those inputs or creating restoration rights.

## Decision

The installed folder command uses Workspace one file at a time, with explicit irreversible export to a separate local directory. It shares the server lifetime lock. SQLite in the local data folder holds input SHA-256, ordinal, DPAPI-sealed job binding and receipts. A verified output is saved inside the chosen directory and linked without replacement after flushing.

## Consequences

Resume rechecks input and output digests and retries missing outputs. No durable document queue, additional restore authority or background service. A crash can leave a partial save in that directory. Window review retains its existing limits.

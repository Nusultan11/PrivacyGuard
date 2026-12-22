# 53. Save explicitly authorized folder exports one document at a time

Date: 2026-12-16. Extended 2026-12-22 (D-62, 1.34.0)

## Status

Accepted

## Context

The interactive queue retains inputs and results for review. Large exports must survive restarts without storing those inputs or creating restoration rights.

## Decision

The installed folder command uses Workspace one file at a time, with explicit irreversible export to a separate local directory. It shares the server lifetime lock. SQLite in the local data folder holds input SHA-256, ordinal, DPAPI-sealed job binding and receipts. A verified output is saved inside the chosen directory and linked without replacement after flushing.

## Consequences

- Resume rechecks input and output digests and retries missing outputs. No durable document queue, additional restore authority or background service.
- An ordered snapshot of relative path and input hashes is sealed before publication. A missing source keeps its ordinal. Identical bytes share a receipt only within one extension.
- Only the sealed random partial name is eligible for cleanup. Reconcile a complete fragment by SHA-256 or regenerate after a short write. Never adopt a pre-existing output without its receipt.
- The CLI reloads policy before processing and publication.

## Extension of 1.34.0 (D-62)

- **Binding.** Snapshot version 3 is bound to both folders, the destination identity, the account (DPAPI), language, detection rules version and organization policy, no longer to the application version. An update that keeps the detection rules continues the job. Version 2 jobs of 1.31.0–1.33.0 continue under `detection.v34`. A version 1 job lacks a complete snapshot and cannot be migrated safely.
- **Scope of a failure.** A failure of one document stays with that document. A failure that every later file would share ends the run at once: an unusable journal, a changed policy, less than 256 MiB free, or 16 failures of the computer without a saved copy between them. Nothing after that point is reported as processed.
- **Completion.** Exit 0 means that every document of the snapshot has a verified copy, nothing was added since and every folder could be read. A copy whose source was deleted later stays valid and is reported as such.
- **Pinning.** Windows ignores the sharing mode of a handle that asks for attributes only. Folders are held with `FILE_TRAVERSE` and files with `FILE_READ_DATA`, so neither can be renamed, replaced or written while it is read.
- **Bounds.** Documents in flight are limited by count (twice the workers) and by source bytes (64 MiB). Publication stays ordered in one thread.

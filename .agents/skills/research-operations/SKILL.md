---
name: research-operations
description: MLOps and research storage. Use for provider selection, submission, persistence, resumption, recovery or cleanup.
---

# Research operations

## Purpose
Make each run replayable without depending on the workstation or a provider session.

## Activate when
Moving an artifact, scheduling research or changing a runner. Use `ml-data-evaluation` for admission and `ml-modeling` for candidate decisions.

## Decision rules
1. Check [SR-15/16](../../../docs/security-model.md#sr-15-persistent-storage-development-only), role, rights and digest before transfer. Check active jobs and reservations first.
2. Follow [execution](../../../docs/developer/api.md#research-execution). Reuse the shared pipeline. Choose a compatible provider and device by measured cost per useful result.
3. Bind attempts to [QR-13](../../../docs/QUALITY.md#qr-13-autonomous-ml-engineering-and-experiment-records). Change identity on recipe changes. Resume only from verified state.
4. If blocked, record the failed stage and next safe retry in STATE. Continue unaffected work.

## Requirements
Use [recovery procedures](../../../docs/developer/api.md#7-research-storage-and-recovery). Separate local staging, remote verification, clean recovery and cleanup decisions.

## Prohibited
No broad Drive mount, shared credentials, heavy local fallback, unreviewed uploads, mutable releases, silent retries or deleting unique outputs.

## Verification
Match provider status, exact attempt, source, command, environment, terminal exit, accepted partitions and every output pin. Test interruption, changed inputs, partial writes, quota loss and corrupt recovery. A successful transfer never confers qualification.

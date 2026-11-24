---
name: mlops-reproducibility
description: Keep PrivacyGuard ML data, models, configurations, and results traceable, reproducible, safely stored, and replaceable. Use when recording an experiment, versioning or hashing datasets and models, storing checkpoints or reports, checking a model artifact for memorized training text, replacing or rolling back a model, or cleaning up ML artifacts.
---

# MLOps and Reproducibility

## Activate when

- A task records, stores, ships, replaces, or deletes an ML artifact or result.

## Record per experiment (one JSON receipt plus one line in STATE)

- Objective and the decision it resolves; baseline.
- `QR-11` metadata: package and policy version, rule inventory SHA-256, commit and dirty flag, Python, platform, dataset IDs and hashes, method, command.
- Config hash, seeds, locked dependency versions, model digest, results, decision. Record failures too.

## Rules

1. Use Git, JSON receipts, and `privacyguard.storage`. No experiment-tracking service, orchestrator, or registry.
2. Fix seeds in every library used; state the reproducibility tolerance for nondeterministic kernels.
3. Store datasets, checkpoints, and reports under the storage root (`SR-15`), never in the repository; only an accepted model enters the package.
4. Never store user documents, Vault data, keys, or extracted values with ML artifacts.
5. Memorization: before shipping, scan the artifact (vocabulary, string store, metadata) for training text and prune it.
6. Document the shipped model once in the quality report: training data, licence, metrics, limits, intended scope.
7. Replacing a model: new digest, `POLICY_VERSION` bump (`PR-10`), detection snapshot diff, full quality re-run. Rollback restores the previous commit's artifact and digest.
8. After packaging, delete non-selected checkpoints and work directories; keep receipts.
9. Never edit published measurements; add a new receipt.
10. Automate a step only when it recurs or prevents a known error.

## Critical failure modes

- Result without commit, data hash, or seed.
- Model artifact carrying training sentences or names.
- Silent model swap with an unchanged policy version.

## Done when

The result can be re-run from its receipt, the artifact hash matches, and no stray artifact remains.

Sources: Mitchell et al., *Model Cards*, FAT* 2019; Pineau et al., ML Reproducibility Checklist, JMLR 2021; Carlini et al., USENIX Security 2019 (memorization).

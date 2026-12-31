---
name: presidio-engineering
description: Presidio Engineering. Use for recognizers, validators, policy decisions, overlap or rendering.
---

# Presidio Engineering

## Purpose
Detection and rendering stay on Presidio's registry and anonymizer, deterministic, and fail-closed.

## Activate when
- A change affects what is found, how it is decided, or how it is rendered ([ARCHITECTURE §6](../../../docs/ARCHITECTURE.md#6-detection-and-presidio-integration)).

## Decision rules
1. Reuse first: Presidio predefined recognizers through the PrivacyGuard pattern pass (D-11). Write a local rule only for what Presidio lacks (KZ/RU validators, source-mapped Unicode).
2. Gain precision by validation, not score tuning: checksum or structure for identifiers; context only from labeled fields.
3. New category: `categories.py` entry with plain names in Russian, Kazakh and English, tag, and `locked` decision (`PR-09`). Tags are the restoration contract: never rename one.
4. Organization vocabulary enters only as `corporate.py` recognizers (`corp.*`, `PR-13`); the default detector without a policy must stay byte-identical.
5. Register every recognizer for every language mode; the execution plan must list it (`PR-07`).
6. Match on `DetectionText`; map spans to the source; assert `text[start:end]`.
7. Keep all evidence until resolution; overlaps merge by union (`PR-05`).

## Requirements
- `regex` module, 2 s timeout per pass (`SR-12`); bounded quantifiers; letter-aware boundaries for Cyrillic; prefilters skip only provably empty scans.
- Unconfirmed matches receive at least `MASK` (`PR-03`); unknown categories block (`PR-04`).
- Decision change: `POLICY_VERSION` bump (`PR-10`) and regression with `real_data.py` under SR-16 (`ml-data-evaluation`).

## Prohibited
- Routing detection through `AnalyzerEngine.analyze` (D-09).
- A swallowed recognizer error or a partial result returned as complete.
- Nested or overlapping repetition that backtracks on long digit or space runs.
- Changing a threshold on evaluation data.

## Verification
- Verify evidence, overlap and source offsets through Workspace and exported copies. Apply QR-07.7 before recognition replacement.
- Keep the AnonymizerEngine cross-check. E2 tests for normal and adverse input (malformed, long, mixed script).
- For refactors follow AGENTS §4.

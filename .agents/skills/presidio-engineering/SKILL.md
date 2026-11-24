---
name: presidio-engineering
description: Use Microsoft Presidio correctly in PrivacyGuard detection and rendering. Use when adding or changing a recognizer, rule, validator, regex, context logic, category, protection policy, overlap handling, label rendering, or how findings flow from DetectionText to protected output. Model training and quality measurement belong to the ML skills.
---

# Presidio Engineering

## Activate when

- A change affects what is found, how it is decided, or how it is rendered ([ARCHITECTURE.md §5](../../../docs/ARCHITECTURE.md#5-detection-and-presidio-integration)).

## Rules

1. Reuse first. Check Presidio predefined recognizers; reuse their patterns, flags, scores, and `validate_result`/`invalidate_result` through the PrivacyGuard pattern pass (D-11). Write a local rule only for what Presidio lacks (KZ/RU validators, source-mapped Unicode).
2. Register every recognizer for every language mode; the execution plan must list it (`PR-07`).
3. New category: `categories.py` with plain Russian name, tag, and `locked` decision (`PR-09`). Unknown categories block (`PR-04`).
4. Gain precision by validation, not score tuning: checksum or structure for identifiers; context only from labeled fields; unconfirmed matches at least `MASK` (`PR-03`).
5. Regex: `regex` module, 2 s timeout (`SR-12`); bounded quantifiers; no nested or overlapping repetition; letter-aware boundaries for Cyrillic. A prefilter may skip only provably empty scans.
6. Match on `DetectionText`; map spans to the source; assert `text[start:end]`.
7. Keep all evidence until resolution; overlaps merge by union (`PR-05`).
8. Render only through `AnonymizerEngine` (`replace`, `redact`) with the existing cross-check.
9. Decision change: bump `POLICY_VERSION` (`PR-10`) and re-measure (`ml-data-evaluation`).

## Critical failure modes

- Swallowed recognizer error or partial result returned as complete.
- Catastrophic backtracking on long digit or space runs.

Sources: Presidio docs — adding recognizers, `RecognizerRegistry`, anonymizer operators, NLP engine configuration; Presidio source (`PatternRecognizer`, `AnalyzerEngine`); OWASP ReDoS.

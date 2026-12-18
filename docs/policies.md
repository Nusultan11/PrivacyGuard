# PrivacyGuard Protection Policy

Type: normative. Owns protection decision rules `PR-*` (implemented in `src/privacyguard/policies.py`, `ingestion.py`, `categories.py`, `organization.py`, and `corporate.py`).

## PR-01 Actions and precedence
Spans receive one action: `ALLOW` (readable), `TOKENIZE` (reversible reference), `MASK` (irreversible label/removal), or `BLOCK` (operation stops). Strictest wins: `BLOCK` > `MASK` > `TOKENIZE` > `ALLOW`. Rule order MUST NOT affect results. Document decision is the strictest element decision.

## PR-02 Profiles
- `strict`: `MASK` all known categories.
- `financial_analysis` (used by Desktop app and `Workspace` in `local` channel): `TOKENIZE` confirmed values; irreversible mode and PDF render labels without Vault storage.
- `basic_pii`: `TOKENIZE` confirmed direct identifiers; commercial categories (`COMMERCIAL_AMOUNT`, `COMMERCIAL_TERMS`) `BLOCK` unless an explicit `CategoryRule` is given.

Trusted `CategoryRule` entries MAY only strengthen actions (per `PR-01`).

## PR-03 Unconfirmed matches
Confirmed = `CHECKSUM_VALID`, `STRUCTURE_VALID`, or `CONTEXTUAL` from a trusted schema field (`field.*`), review (`review.*`), or the organization's own dictionary or pattern (`corp.*`, [`PR-13`](#pr-13-corporate-dictionaries-and-patterns)). Unconfirmed matches MUST receive at least `MASK` (`MATCH_UNCONFIRMED`).

## PR-04 Unknown categories
Categories neither scanned by a registered recognizer nor listed in `categories.py` MUST `BLOCK` (`CATEGORY_UNKNOWN`).

## PR-05 Overlapping findings
Overlaps MUST merge into one span covering the full union (no unprotected tail). If evidence disagrees on category or the primary match does not cover the full span, `requires_mask=True` and action is at least `MASK` (`OVERLAP_REQUIRES_MASK`). Primary evidence is selected by priority, validation rank, length, rule ID, and offsets.

## PR-06 External channel
External channel decisions MUST `BLOCK` unless access is granted, projection is approved, coverage is complete, all scanned/required categories and rules ran, and the field is schema-approved public or whole-value covered by a trusted `field.*` finding (`FIELD_UNVERIFIED`). `ALLOW` requires an approved public field with no findings. External dispatch remains closed under [`SR-09`](security-model.md#sr-09-external-communication).

## PR-07 Detection failure
Regex timeout, missing/failing recognizer, or unrun required category/rule MUST `BLOCK` the segment (`DETECTION_TIMEOUT`, `COVERAGE_INCOMPLETE`, `RECOGNIZER_COVERAGE_INCOMPLETE`).

## PR-08 Human review
`ingestion.apply_review` applies user decisions (keep, confirm, or add non-overlapping range):
- Confirmed/added spans receive `review.confirmed.v1` / `review.added.v1` (`CONTEXTUAL`), superseding automated evidence for that exact range without widening it (`REVIEW_INVALID`).
- Keeping a locked category fails with `REVIEW_LOCKED`. Overlapping additions fail with `REVIEW_OVERLAP`.
- A finding may be `replaced` by added ranges that overlap it (a corrected boundary, a split, a merge or another category). A locked finding is replaced only when added ranges of its own category cover it whole (`REVIEW_LOCKED`); a replaced finding without an overlapping added range is `REVIEW_INVALID`. In `Workspace` the same holds for categories `mandatory` under the profile, an edit that replaces a locked or mandatory finding is itself locked, and removing an edit brings back what it replaced.
- Review on an analysis blocked only by `COVERAGE_INCOMPLETE` (`partial=True`) is allowed only for verified TXT export; the result stays unverified and cannot be tokenized or written in original format.
- In `Workspace`, typed text covers every exact occurrence not already inside a finding and grows over findings it overlaps; a range chosen in the document covers that range, or with "everywhere" every exact occurrence of its text.

## PR-09 Locked categories
Review MUST NOT keep these categories readable: `KZ_IIN`, `KZ_BIN`, `KZ_IDENTIFIER`, `DOCUMENT_NUMBER`, `RU_SNILS`, `RU_INN`, `RU_OGRN`, `RU_BANK_ACCOUNT`, `IBAN_CODE`, `CREDIT_CARD`, `CRYPTO`, plus any unknown category (`locked=True` in `categories.py`).

## PR-10 Policy versions
`POLICY_VERSION` in [policies.py](../src/privacyguard/policies.py) identifies the decision behavior. Decision behavior changes, including adding, replacing, or re-scoping a statistical recognizer, MUST increment the version. Older supported versions remain valid only for authorized local restoration. See [current build](STATE.md), [routing](ARCHITECTURE.md#73-routing) and [decision history](ARCHITECTURE.md#13-decisions). The [version ledger through v33](https://github.com/Nusultan11/PrivacyGuard/blob/0710cf9f91234d7d6d427dd5999d4b54b2c0b082/docs/policies.md#pr-10-policy-versions) records earlier compatibility ranges and changes.

## PR-11 Column header suggestions
The application MAY suggest whole cells under recognized first-row table headers (e.g. «ФИО», «Телефон», «ИИН»). Untrusted headers never alter policy directly; suggestions take effect only through human review. A cell whose findings are all parts of it in the header's own unlocked category (for example only a surname) is still suggested whole; a confirmed suggestion replaces those findings with the whole cell, and a kept suggestion leaves them in force.

## PR-12 Organization profiles
An organization policy ([`SR-18`](security-model.md#sr-18-organization-policy)) defines profiles (general, HR, finance, legal, procurement, IT, management, or its own). Each profile sets every selectable category to `mandatory` (never kept: review fails with `REVIEW_LOCKED`), `protect` (default behaviour), or `optional` (found and shown, readable by default, hidden on request), whether reversible protection is allowed, and the restoration term (1–365 days). Locked categories (`PR-09`) are always `mandatory`. The built-in profile changes nothing. A person may choose a profile only when the policy allows it; otherwise the default profile applies. Batch protection hides every finding except `optional` categories, then verifies each file (`SR-04`).

## PR-13 Corporate dictionaries and patterns
Dictionary terms (at most 8 words, 200 characters, 50,000 terms) and patterns (at most 64, 500 characters, refused if they match empty text or stall on probe input) are Presidio recognizers with rule IDs `corp.dict.<category>.v1` and `corp.pattern.<id>.v1`, priority 15 and validation `CONTEXTUAL`. A term matches whole words of the original segment (NFKC, case folding, «ё» = «е», separators of at most 3 characters, never across a line break); with word forms, each word also matches when it shares a stem left by removing one Russian or Kazakh case ending (at least four letters remain). One exact phrase cannot carry two categories (`DICTIONARY_CONFLICT`); when stems of different word-form terms coincide, the term listed first keeps the stem. Findings merge by union (`PR-05`) and a timeout blocks the segment (`PR-07`).

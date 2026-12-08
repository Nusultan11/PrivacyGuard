# PrivacyGuard Protection Policy

Type: normative. Owns protection decision rules `PR-*` (policy version `detection.v15`, implemented in `src/privacyguard/policies.py`, `ingestion.py`, and `categories.py`).

## PR-01 Actions and precedence
Spans receive one action: `ALLOW` (readable), `TOKENIZE` (reversible reference), `MASK` (irreversible label/removal), or `BLOCK` (operation stops). Strictest wins: `BLOCK` > `MASK` > `TOKENIZE` > `ALLOW`. Rule order MUST NOT affect results. Document decision is the strictest element decision.

## PR-02 Profiles
- `strict`: `MASK` all known categories.
- `financial_analysis` (used by Desktop app and `Workspace` in `local` channel): `TOKENIZE` confirmed values; irreversible mode and PDF render labels without Vault storage.
- `basic_pii`: `TOKENIZE` confirmed direct identifiers; commercial categories (`COMMERCIAL_AMOUNT`, `COMMERCIAL_TERMS`) `BLOCK` unless an explicit `CategoryRule` is given.

Trusted `CategoryRule` entries MAY only strengthen actions (per `PR-01`).

## PR-03 Unconfirmed matches
Confirmed = `CHECKSUM_VALID`, `STRUCTURE_VALID`, or `CONTEXTUAL` from a trusted schema field (`field.*`) or review (`review.*`). Unconfirmed matches MUST receive at least `MASK` (`MATCH_UNCONFIRMED`).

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
- Review on an analysis blocked only by `COVERAGE_INCOMPLETE` (`partial=True`) is allowed only for verified TXT export; the result stays unverified and cannot be tokenized or written in original format.
- In `Workspace`, a manual mark covers every non-overlapping exact occurrence in the document.

## PR-09 Locked categories
Review MUST NOT keep these categories readable: `KZ_IIN`, `KZ_BIN`, `KZ_IDENTIFIER`, `DOCUMENT_NUMBER`, `RU_SNILS`, `RU_INN`, `RU_OGRN`, `RU_BANK_ACCOUNT`, `IBAN_CODE`, `CREDIT_CARD`, `CRYPTO`, plus any unknown category (`locked=True` in `categories.py`).

## PR-10 Policy versions
Current detection policy is `detection.v15`: replaces the two Kazakh spaCy models (`spacy-ner-v2`, `spacy-k50`) with the unified Kazakh quantized ONNX encoder `e5-small-kk-screen-c-ai-20261207` (`ner-kk`, `PERSON` at `0.50`, `ORGANIZATION` at `0.70`, trained on KazNERD, WikiANN kk, and calibrated AI-verified legal corpus `kk-legal-ai-v1`), keeping `ner-multi` unchanged for non-Kazakh `PERSON` (D-34). `detection.v14` applied the Kazakh name model's capital-letter rule behind the composed router; `detection.v13` added Kazakh state-body and initialled-name rules; `detection.v8` introduced `ner-multi`; `detection.v9`–`v12` changed table structure words, Russian requisites, and repeated names. Decision behavior changes, including adding, replacing, or re-scoping a statistical recognizer, MUST increment the version. Older versions (`stage3.v1`, `detection.v2`–`detection.v14`) remain valid for authorized local restoration only.

## PR-11 Column header suggestions
The application MAY suggest whole cells under recognized first-row table headers (e.g. «ФИО», «Телефон», «ИИН»). Untrusted headers never alter policy directly; suggestions take effect only through human review. A cell whose findings are all parts of it in the header's own unlocked category (for example only a surname) is still suggested whole; a confirmed suggestion replaces those findings with the whole cell, and a kept suggestion leaves them in force.

# PrivacyGuard Protection Policy

Type: normative. Owns protection decision rules `PR-*` (policy version `detection.v23`, implemented in `src/privacyguard/policies.py`, `ingestion.py`, `categories.py`, `organization.py`, and `corporate.py`).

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
Current detection policy is `detection.v23`. It adds the selectable category `CONTRACT_NUMBER` (tag `ДОГОВОР`, `mandatory` in the built-in finance, legal, procurement and management profiles, `optional` in IT) for a contract number after its noun («Договор № 47/2026», «Контракт MIX-2026-015», "Contract No. NS-2026-048"; without a number sign only a letter code with a dash); reports only the percentage or term of an advance-payment clause, so the clause stays readable; finds a grouped sum with its currency before the commercial word of its sentence and Kazakh case forms of the tenge («2 450 000 теңгені төлейді»); never starts a patronymic name with a salutation or a Kazakh word in an oblique case («Жобаға», «Құрметті»); drops a model organization that is a capitalised generic document heading («ҚЫЗМЕТТІК ХАТ», "INTERNATIONAL PROJECT"); and ends a model name before the full stop of its sentence unless the last word is an abbreviation. Model weights, thresholds and routing are unchanged. Labels of one document number entities: spellings of one person, organization or term share a number and differ by a variant («[ИМЯ-1]», «[ИМЯ-1.2]», `linking.py`), and each spelling restores to itself. `detection.v22` recognizes grouped monetary amounts with currency, North American phone forms, supported digit confusables and checksum-valid bare IIN/BIN values. It separates identifier labels and legal affiliations from names and filters table headings. Model weights, thresholds and routing are unchanged. `detection.v21` added English court and government record names as unconfirmed `ORGANIZATION` and `PERSON` prose evidence: partner firms, government bodies and their units, judges in a panel or opinion heading, and the first party of a case citation; a registry case number in parentheses or as a joined range; and a short form defined in parentheses after a found name («(далее — «Береке»)», '("INS")'), propagated through the document like other repeats, also in a single-element document. The second word of "et al." is never a name (D-46). `detection.v20`: court case, complaint and application numbers after their label are `CASE_NUMBER` findings: unconfirmed (`MATCH_UNCONFIRMED`, at least `MASK`), selectable, `mandatory` in the built-in legal profile (D-45). `detection.v19` added `ner-kk-person` PERSON evidence on segments with Kazakh letters (D-43). Resolve overlapping evidence under PR-05. Before it, `detection.v18` with one trilingual `PERSON` encoder `ner-person` (`e5-small-person-v5c-20261211`, threshold `0.70`, `scope="all"`, `unglue-v1` input view) replaces `ner-multi` and the `PERSON` output of `ner-kk`, which now serves Kazakh `ORGANIZATION` only (D-41); organization findings are unchanged. `detection.v17` added the corporate categories `CORPORATE_PROJECT`, `CORPORATE_PRODUCT`, `CORPORATE_TERM`, `CORPORATE_ID` and organization-confirmed `corp.*` evidence (`PR-13`); without an organization policy every finding is identical to `detection.v16`, which composed the Russian and English organization encoder `ner-org` (D-35). `detection.v15` replaced the two Kazakh spaCy models (`spacy-ner-v2`, `spacy-k50`) with the unified Kazakh quantized ONNX encoder `e5-small-kk-screen-c-ai-20261207` (`ner-kk`, `PERSON` at `0.50`, `ORGANIZATION` at `0.70`, trained on KazNERD, WikiANN kk, and calibrated AI-verified legal corpus `kk-legal-ai-v1`), keeping `ner-multi` unchanged for non-Kazakh `PERSON` (D-34). `detection.v14` applied the Kazakh name model's capital-letter rule behind the composed router; `detection.v13` added Kazakh state-body and initialled-name rules; `detection.v8` introduced `ner-multi`; `detection.v9`–`v12` changed table structure words, Russian requisites, and repeated names. Decision behavior changes, including adding, replacing, or re-scoping a statistical recognizer, MUST increment the version. Older versions (`stage3.v1`, `detection.v2`–`detection.v22`) remain valid for authorized local restoration only.

## PR-11 Column header suggestions
The application MAY suggest whole cells under recognized first-row table headers (e.g. «ФИО», «Телефон», «ИИН»). Untrusted headers never alter policy directly; suggestions take effect only through human review. A cell whose findings are all parts of it in the header's own unlocked category (for example only a surname) is still suggested whole; a confirmed suggestion replaces those findings with the whole cell, and a kept suggestion leaves them in force.

## PR-12 Organization profiles
An organization policy ([`SR-18`](security-model.md#sr-18-organization-policy)) defines profiles (general, HR, finance, legal, procurement, IT, management, or its own). Each profile sets every selectable category to `mandatory` (never kept: review fails with `REVIEW_LOCKED`), `protect` (default behaviour), or `optional` (found and shown, readable by default, hidden on request), whether reversible protection is allowed, and the restoration term (1–365 days). Locked categories (`PR-09`) are always `mandatory`. The built-in profile changes nothing. A person may choose a profile only when the policy allows it; otherwise the default profile applies. Batch protection hides every finding except `optional` categories, then verifies each file (`SR-04`).

## PR-13 Corporate dictionaries and patterns
Dictionary terms (at most 8 words, 200 characters, 50,000 terms) and patterns (at most 64, 500 characters, refused if they match empty text or stall on probe input) are Presidio recognizers with rule IDs `corp.dict.<category>.v1` and `corp.pattern.<id>.v1`, priority 15 and validation `CONTEXTUAL`. A term matches whole words of the original segment (NFKC, case folding, «ё» = «е», separators of at most 3 characters, never across a line break); with word forms, each word also matches when it shares a stem left by removing one Russian or Kazakh case ending (at least four letters remain). One exact phrase cannot carry two categories (`DICTIONARY_CONFLICT`); when stems of different word-form terms coincide, the term listed first keeps the stem. Findings merge by union (`PR-05`) and a timeout blocks the segment (`PR-07`).


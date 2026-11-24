# PrivacyGuard Protection Policy

Type: normative. This document owns the protection decision rules `PR-*`. The policy is implemented in `src/privacyguard/policies.py` (detection decisions, version `detection.v5`), `src/privacyguard/ingestion.py` (document analysis and review), `src/privacyguard/categories.py` (categories), and `src/privacyguard/computation.py` (computation policy `stage6.v1`). Security requirements that depend on these rules are in [security-model.md](security-model.md).

## PR-01 Actions and precedence

Every protected span receives one action:

| Action | Meaning |
| --- | --- |
| `ALLOW` | The value stays readable in the channel where the policy permits it. |
| `TOKENIZE` | The value is replaced by a reversible reference. Restoration requires a separate right. |
| `MASK` | The value is replaced by a non-reversible label or removed. |
| `BLOCK` | The operation or release stops with a reason code. |

When several constraints apply, the strictest action MUST win: `BLOCK` > `MASK` > `TOKENIZE` > `ALLOW`. The order of rules MUST NOT change the result. The decision of a document is the strictest decision of its elements.

## PR-02 Profiles

| Profile | Action for a detected value |
| --- | --- |
| `strict` | `MASK` for every known category. |
| `financial_analysis` | `TOKENIZE` for structurally confirmed values and for values confirmed by a trusted schema field or by review. |
| `basic_pii` | `TOKENIZE` for confirmed direct identifiers. A commercial category (`COMMERCIAL_AMOUNT`, `COMMERCIAL_TERMS`) requires an explicit `CategoryRule`; without it the action is `BLOCK`. |

A trusted caller MAY add `CategoryRule` entries. A rule MAY make an action stricter; through `PR-01` it cannot make one weaker than another applicable constraint.

The desktop application and `Workspace` use the profile `financial_analysis` in the local channel. Irreversible protection and PDF output render every protected span as a label without storing the value.

## PR-03 Unconfirmed matches

A finding is confirmed when its validation is `CHECKSUM_VALID` or `STRUCTURE_VALID`, or when it is `CONTEXTUAL` and comes from a trusted schema field (`field.*`) or a review decision (`review.*`). In every profile, an unconfirmed finding MUST receive at least `MASK` (reason `MATCH_UNCONFIRMED`).

## PR-04 Unknown categories

A finding of a category that is neither scanned by a registered recognizer nor listed in `categories.py` MUST receive `BLOCK` (reason `CATEGORY_UNKNOWN`).

## PR-05 Overlapping findings

Overlapping findings MUST be merged into one span that covers the whole connected group, so that no unprotected tail remains. When the evidence disagrees on the category or the primary match does not cover the whole span, the finding MUST carry `requires_mask` and MUST receive at least `MASK` (reason `OVERLAP_REQUIRES_MASK`). The primary evidence is selected by rule priority, validation strength, length, rule identifier, and offsets, in that order.

## PR-06 External channel

A decision for the external channel MUST be `BLOCK` unless all of the following hold:

- access is granted by the trusted caller;
- the projection is approved;
- document coverage is complete;
- every scanned category was run and every required category and rule ran;
- the field is approved as public by the schema, or a trusted field finding covers the whole value except outer whitespace (otherwise reason `FIELD_UNVERIFIED`).

`ALLOW` in the external channel is possible only for an approved public field without findings. A local preview never serves as authorization for external dispatch. External dispatch additionally requires the Security Gate and the live `EGRESS` right ([`SR-09`](security-model.md#sr-09-external-communication)).

## PR-07 Detection failure

A regular-expression timeout, a missing recognizer, a failing recognizer, or a required category or rule that did not run MUST produce `BLOCK` for the segment (reasons such as `DETECTION_TIMEOUT` or `RECOGNIZER_COVERAGE_INCOMPLETE`). Recognizer coverage counts executed rules per language mode. A recognizer report for a segment does not certify document coverage or free-text recognition quality.

## PR-08 Human review

Review is applied by `ingestion.apply_review` to a verified analysis. A person can:

1. keep a finding readable;
2. confirm a finding (every finding that is not kept is confirmed);
3. add a range that the detector missed.

Rules:

- A confirmed or added range receives evidence `review.confirmed.v1` or `review.added.v1` with validation `CONTEXTUAL`. For that range the policy MUST consider only the review evidence. It supersedes automated evidence for the same range and MUST NOT widen it.
- Only findings whose evidence contains no locked category ([`PR-09`](#pr-09-locked-categories)) MAY be kept readable; otherwise `REVIEW_LOCKED`.
- Review evidence MUST match the finding range exactly; otherwise `BLOCK` (`REVIEW_INVALID`).
- Added ranges MUST NOT overlap any other remaining range (`REVIEW_OVERLAP`).
- A review of an analysis blocked only by incomplete coverage MAY be applied for the verified text export. The result stays unverified and MUST NOT be tokenized or written in the original format.

In the application, a manual mark covers every exact occurrence of the marked text that does not overlap an existing finding.

## PR-09 Locked categories

Review MUST NOT leave these categories readable: `KZ_IIN`, `KZ_BIN`, `KZ_IDENTIFIER`, `DOCUMENT_NUMBER`, `RU_SNILS`, `IBAN_CODE`, `CREDIT_CARD`, `CRYPTO`. An unknown category is treated as locked. The `locked` flag in `categories.py` is the implementation of this list.

## PR-10 Policy versions

The current detection policy version is `detection.v5`. A change to decision behavior MUST introduce a new version. The Security Gate MUST accept only projections of the current version. Projections of `stage3.v1`, `detection.v2`, `detection.v3`, and `detection.v4` remain valid for authorized local restoration only; a new outbound permit requires a fresh analysis of the source document.

## PR-11 Column header suggestions

The application MAY suggest whole table cells for protection when the first row of the column has a recognized header such as «ФИО», «Телефон», or «ИИН». A header read from a document is untrusted text. A suggestion MUST NOT change the policy by itself; it becomes protection only through review, in the same way as a manual mark.

## PR-12 Local computation

The computation policy is `stage6.v1`. It applies to `SecureComputation` in the lower-level library ([core-api.md](developer/core-api.md#secure-computation)).

- Computation MUST be allowed only for the `financial_analysis` profile in the local channel. Releasing an exact result additionally requires the `RESTORE` right and an explicit `release_approved` decision for the registered table.
- Operations are limited to `add`, `subtract`, `multiply`, `divide`, `percentage_change`, `sum`, `average`, `min`, `max`, and `count` over cells registered by the trusted caller. Free expressions, SQL, filters, joins, and caller-supplied literals are prohibited.
- Numbers MUST be parsed from the exact source lexeme into `Decimal`. Binary floating point MUST NOT be used. Ambiguous separators, NaN, infinity, excessive exponent or scale, and overflow MUST be rejected.
- Money requires the registered currency code. Currency conversion and unit guessing are prohibited.
- Division, percentage change, and average MUST be rounded once, from the exact rational value, with `HALF_EVEN` to the registered scale (0–12). Percentage change requires a strictly positive base.
- Multiplication is allowed for two scalars. Division of compatible quantities yields a scalar.
- A computation result inherits the scope and restrictions of its operands. A result reference MUST NOT be used as an operand or substituted for a value reference.
- The external channel MUST NOT receive a computation result, reference, or any outcome that depends on secret operands. In the gateway flow the model receives only a fixed receipt, and computation runs after the last provider round.

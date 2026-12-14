# Windows QA follow-up for 1.20.0

Scope: the 20 findings in the 14 December 2026 installed 1.19.0 report.
The local evidence directory is `20261214/recheck-120` under PrivacyGuard-QA.
The original evidence remains separate. These are functional checks on synthetic
fixtures (E2), with no independent recognition-quality claim. The production
model files, thresholds and router did not change.

| PG-QA | Cause and change | Regression and installed evidence |
| --- | --- | --- |
| 01 | Office theme attributes entered name detection. Recognize known formatting values in their fields and inspect custom text. | Structural and custom-style controls, Word, Excel and PowerPoint round trips. |
| 02 | Findings in non-writable theme fields prevented output. Keep format-only values structural and support writable text attributes. | PowerPoint opened the protected and restored slide deck. |
| 03 | Standard Word styles, settings and note markup made coverage partial. Inventory supported structures, including note text, comment authors and hyperlink targets. | Word reopened protected and restored plain and complex contracts. Unknown relationships remain partial. |
| 04 | Legacy note drawings and printer settings caused a fallback. Handle note geometry, remove opaque printer settings and references. | Excel reopened the workbook with a hidden sheet and a note. |
| 05 | Closed pagination attributes and some ReportLab objects fell outside the PDF grammar. Admit only supported values. | PDF fixture tests include rejection of alternate text. |
| 06 | Counters repeated across records. Bind reversible labels to a random marker and require separate confirmation for unbound legacy text. | Installed two-record test restored the right text and refused the other record and fabricated labels. |
| 07 | Commercial cues missed intervening words and stand-alone amounts. Match currency and grouped digits in context. | Date, IBAN, shop-price, multiple currencies, contract and slide cases. |
| 08 | Names absorbed identifier labels and affiliations. Separate BIN/IIN evidence and bound the English firm grammar. | Exact category and boundary tests for company, person and identifier spans. |
| 09 | Parenthesized North American numbers and supported digit lookalikes missed validation. Preserve source offsets. | Positive international and negative area-code tests. |
| 10 | Headings reached structured name detection. Check whole heading words and constrain bank field labels. | CSV headings and real names in the next row. |
| 11 | Missing formula caches were conflated with unsupported formulas. Check the formula itself, clear caches and request recalculation. | Excel reopened the protected and restored uncached SUM workbook. |
| 12 | A manual edit lost the pasted-text flag. Preserve the input type when refreshing review. | Pasted-text selection and permanent copy scenario. |
| 13 | CSV flags required escaping and categories used internal IDs. Use localized words, preserving formula-injection escaping for unsafe cells. | Batch CSV assertions cover a formula-like filename. |
| 14 | Server responses held one translation. Retain translations for existing errors and checks and localize policy descriptions. | Installed settings cycle in three languages. |
| 15 | Unmatched labels were counted as restored. Count actual substitutions and explain remaining labels and unavailable records. | Mixed-label, zero-match and wrong-record tests. |
| 16 | One generic message covered several failures. Distinguish malformed input, incomplete coverage, output restrictions and document limits. | Resource-limit, format and localized error tests. |
| 17 | Uninstall could remove the shared worker profile. Check registered and standard installation paths before removal. | Lifecycle guard test. |
| 18 | Unsupported folder entries existed only in a notification. Persist them for the batch list and CSV report. | Skipped-file endpoint and report assertions. |
| 19 | Successful policy application left a prior validation error on screen. Clear it on success. | Installed policy editor scenario. |
| 20 | Shared-host timing was inconclusive. Avoid expensive currency-context scans in cells without a currency. | See the performance notes below. |

The Word proofing-marker inventory mismatch also caused a worker response rejection.
The regression suite covers the supported marker and re-extraction contract.
The verification worker still rejects unknown inventory kinds.

## Evidence interpretation

The earlier QA script counts overlapping strings. Such a match cannot establish
exact boundaries. Author fields, printer settings, thumbnails and cached formula
results are intentionally removed. Compare restored values by locator separately
from whole-file bytes. An HTTP 400 during an intentional restoration rejection is
reported separately from script exceptions and CSP violations.

## Installed verification

The initial PowerPoint run reopened successfully but left four expected values
in slide text and notes. The final pass added amounts after a dash and a named
owner between a personal identifier heading and a number. On the final build
the original harness found 18/18 expected values in PowerPoint, 21/21 in the
plain Word contract and 25/25 in Excel, with no extra values in those three
fixtures. The protected copies contained none of those expected strings.
All six protected and restored copies opened and exported in Microsoft Office.
Three supported PDFs produced irreversible PDF copies.

The installed AppContainer matrix covered 22 inputs. The 18 reversible outputs
matched 3,710/3,710 original values by locator after the exclusions above.
Three PDFs and one negative control had no restore record. The initial verifier
used UTF-8 for a Windows-1251 CSV and one mixed TXT check encountered
`SANDBOX_UNAVAILABLE`. Both were repeated using the session reading options and
matched byte for byte. The reference for the complex Word contract includes a
surname absent from the original footnote in both Word and the worker. Keep
that mismatch separate from detector misses.

The upgrade restored the old TXT file and pasted labels exactly. Uninstall with
`-KeepData` preserved all seven test data files by SHA-256. A different registered
installation owns the Windows profile. Its shortcuts and registration were left
alone. The final-owner removal branch, native Explorer drag, system Send To,
machine scope, trusted signing and SmartScreen remain `NOT_VERIFIED`.

The installed runtime enforced Windows group membership for allowed and denied
groups and refused expired restoration with an advanced test clock. The loopback
API passed 19 explicit boundary checks. The installed settings, review and result
views had no horizontal overflow at 375 px. A failed policy pattern followed by
successful application cleared the earlier error.

## Performance notes

[Three interleaved pairs](load-1.20.0.json) used the same 4,004-cell synthetic
CSV, AppContainer and model digests. During concurrent work, median analysis
was 11.50 s on 1.19.0 and 11.64 s on 1.20.0. Protection was 2.16 s and 6.43 s,
respectively. All six runs restored exactly. Host contention and high variation
limit attribution. These measurements do not establish a speedup.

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

The recording shows a separate literal search after restoration: 17/18
PowerPoint, 24/25 Excel and 21/21 Word. Each absent name occurred only in
the original package's `docProps/core.xml`. Those author properties are
deliberately stripped and never restored. The counts above measure detection.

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
alone. An isolated Windows shortcut started the installed launcher with two
files, both received by the already open window.

On 15 December Explorer's real **Send To** menu passed a synthetic CSV and
TXT together to an already running installed 1.20.0 instance. The temporary
`PG-QA-120` shortcut used the installer arguments plus an isolated home.
Both names appeared in the batch list, with zero external requests. The
shortcut was removed. This verifies the handoff, not installer registration
in a fresh Windows account. The registered user installation stayed at 1.19.0.

Edge drag events with actual file paths loaded both files directly and via
their folder on the optimized build. Both batch lists contained both names
and neither run raised a script exception. The desktop driver rejected a
drag endpoint outside the Explorer window before sending the gesture. Native
cross-window drag remains `NOT_VERIFIED`. There was no disposable Windows
profile or Sandbox, elevated token or usable local signing certificate.
Last-owner data deletion, machine deployment, trusted signing and SmartScreen
remain `NOT_VERIFIED`.

The installed runtime enforced Windows group membership for allowed and denied
groups and refused expired restoration with an advanced test clock. The loopback
API passed 19 explicit boundary checks. The installed settings, review and result
views had no horizontal overflow at 375 px. A failed policy pattern followed by
successful application cleared the earlier error.

The all-categories TXT fixture matched 21 of 22 expected values automatically.
The reviewer added the missed court name manually. Two additional spans (an
agency and a payment term) were outside the fixture list. The protected copy
contained none of the expected strings and restoration recovered all 22.
This result depends on review. It does not qualify automatic recognition.

The final adverse run covered 23 inputs. The installed application rejected
encrypted Office and PDF files, a compressed bomb, traversal and external
entity fixtures, malformed files, and both size and row-limit cases.
The scan-only PDF reported incomplete coverage. The Windows DPAPI regression
terminated a subprocess inside a Vault write transaction and verified recovery
and restoration after restart. The batch run protected eight files and refused
two. Intentional negative operations generated HTTP 400/403 console entries.

## Regression runs and recordings

On 14 December a concurrent installer held the lifecycle mutex during three
tests (934 passed). All six release tests passed on retry. A later run passed
936 with one PDF sandbox availability failure. On 15 December the shared
working tree passed 935 tests and failed two provenance checks because its
modified dataset register invalidated leakage evidence. All 64 provenance
tests passed on the committed snapshot. This does not clear the modified
research register. An intermediate archive lacked a Git index for three
packaging tests and the runner supplied a Docker tag instead of an immutable
digest for 13 tests (921 passed). The final run used a local Git clone of
`6615636`, installed Windows runtime and Docker image
`sha256:967ae9426157e5ed6777ace3a21510a894167cb2f2c7c4f2ea68926be63265db`.
With `--require-no-skips`, all 937 tests passed in 198.35 s in one run.

The local `deliverables` folder contains the installed QA recording (28:39,
56 chapters) and demo (1:18, eight chapters). Both H.264 files passed full
decoding and chapter checks. Each has a timestamp list and SHA-256 receipt.
The final Office repeat starts at 10:04. The recorded browser sessions
reported no external requests, uncaught script exceptions or CSP violations.

## Performance notes

[Three interleaved pairs](load-1.20.0.json) used the same 4,004-cell synthetic
CSV, AppContainer and model digests. During concurrent work, median analysis
was 11.50 s on 1.19.0 and 11.64 s on 1.20.0. Protection was 2.16 s and 6.43 s,
respectively. All six runs restored exactly. Host contention and high variation
limit attribution. These measurements do not establish a speedup.

The [repeat without simultaneous QA recording](load-1.20.0-repeat.json)
used three more interleaved pairs. Median seconds for 1.19.0 → 1.20.0
were 8.77 → 8.85 for analysis, 2.01 → 2.26 for protection and 1.88 → 2.26
for restoration. Median peak RSS was 743 → 748 MiB. Every output restored
exactly. The host was shared throughout. The smaller workload cannot establish
an improvement on the original 20,000-row case.

On 15 December the installed window returned to the start screen 0.3 s
after cancellation during file opening. The next analysis of the same
20,000-row CSV took 118.3 s and displayed 60,000 occurrences. The first
recording under load took 385.4 s. Its script read an incomplete list and
reported zero despite the visible count. The repeat asserted the count on
the review button. These are single observations on 1.20.0 only.

## Repeated table cells, 15 December

Profiling 1,200 generated rows showed about 300,000 rule adapter calls.
An initial experiment changed short-pattern concurrency and minimum digit
checks. On three interleaved 3,000-row pairs its median analysis was 18.68 s
versus 15.52 s before. That experiment was discarded. The shipped detector,
model inputs, batching, rules and policy version are unchanged.

Commit `05cf1ad` reuses successful decisions for identical structured values
within one analysis chunk (at most 1,024 elements and 500,000 characters,
subject to individual element limits). Every occurrence retains its own
segment ID in the report, findings and policy spans. Trusted fields, supplied
engines, blocks and prose do not use the shortcut. The analysis still checks
for cancellation at every element and runs document-wide propagation after
the per-element decisions. Tests compare all decisions against independent
evaluation, including a trusted field between duplicates, a chunk boundary
and a failed first scan.

On the installed optimized build, the Edge review button reported 60,000
occurrences. The downloaded CSV retained 20,001 rows including the header
and four columns. Exactly 60,000 cells changed. None of the 40,006 distinct
original names, phones and emails remained as a whole cell. Downloading the
restored file reproduced all 1,582,601 input bytes. No script errors, console
errors or external requests were recorded. This synthetic test checks the
workflow and parity, not recognition quality.

The [installed comparison](load-1.20.0-cells.json) used the original synthetic
20,000-row CSV and fresh processes on the same shared machine. Of 80,004
cells, 39,447 repeated within a 1,024-element chunk. Pair 3 overlapped another
20,000-row run in Edge. Its analysis times were 111.55 s before and 85.09 s
after. Both observations are retained separately from the three comparable
pairs (1, 2 and 4). All eight runs matched the ordered decision digest and
restored exactly. Neither the workload nor the result represents unique prose.

| Median | 6615636 | 05cf1ad |
| --- | ---: | ---: |
| Analysis, s | 70.19 | 54.06 |
| First preview, s | 0.05 | 0.05 |
| Protection, s | 19.17 | 18.14 |
| Restoration, s | 13.32 | 13.11 |
| Per-run total excluding startup, s | 102.59 | 85.36 |
| Peak parent RSS, MiB | 1,167 | 1,160 |

Analysis time fell 23.0% and median total time fell 16.8%. The change targets
analysis only. The smaller differences in other stages are not evidence of
independent improvements. Under simultaneous load protection and restoration
took up to 64.72 s and 41.83 s. The clean clone passed 939 tests without
skips, including Docker and AppContainer. All 79 product tests also passed
with the installed package first on the import path.

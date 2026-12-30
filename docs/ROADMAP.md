# PrivacyGuard Roadmap

Type: plan. Remaining work only; completed items are in Git history, [STATE.md](STATE.md) and the [quality record](quality/README.md). Item numbers are stable identifiers.

| # | Item | Depends on | Exit criteria |
| --- | --- | --- | --- |
| 3 | Real documents and formal identifiers: de-identified KZ/RU documents with human annotation of IIN, BIN, document numbers, phones, email and accounts. Verification data only; validators stay deterministic (D-14) | Data agreement and a compliant research route. `SR-16` permits pinned public releases in authorized cloud runtimes; non-public data stays local. | Precision and recall with Wilson 95 % intervals (`QR-05`); [`QR-06`](QUALITY.md#qr-06-external-profile-qualification) recorded `PASS` or `FAIL` |
| 5 | Qualify the signed Windows distribution | Authorized publicly trusted code-signing identity with timestamp service, production Ed25519 key on a signing workstation, a clean Windows standard-user profile and the release download channel | Sign per the [signing procedure](admin/deployment.md#signed-releases-and-verified-updates) the commit that passed hosted Verify and Qualify lifecycle; independently verify publisher, chain and timestamp; install the downloaded Setup on clean Windows under a standard user and record Mark of the Web and actual SmartScreen or Smart App Control behaviour; run a signed update and removal; click the Explorer verbs and drag a file from Explorer by hand ([handoff scope](quality/windows-1.20.md)). |
| 9 | Qualify enterprise delivery through a deployment agent | A managed test device enrolled in Intune or Configuration Manager, the signed Setup (ROADMAP 5), Outlook | Deliver the signed Setup `--machine --policy` as a Win32 app and as a Configuration Manager application with `detect.ps1`, update and uninstall through the agent; the window's «Установить для всех» with a real UAC prompt; Outlook attachment drag recorded |
| 10 | Qualify recursive folder export and recovery (D-53) | Dedicated Windows host and local storage | Process 100,000 distinct supported files through the installed worker, record QR-10/11 measurements and verify recovery across reboot, disk exhaustion, missing sources and policy changes. [Met on a shared workstation](quality/bulk-1.34.md#scale-and-recovery) with TXT and CSV files. Remaining: the same on a dedicated host, with Office and PDF files. |
| 11 | Production readiness | Authorized deployment environment and participants | Independent security review, signed distribution, cross-domain leakage assessment and privacy-preserving pilot with completion, timing, correction and failure rates. |

Opening external communication is not planned; it requires item 3 with `QR-06` `PASS`, every condition of [`SR-09`](security-model.md#sr-09-external-communication), and a maintainer decision.

## Open ML directions (H7)

- **First priority · independent original-file evidence.** Retain V20. Complete the [one-use protocol](quality/ml/file-privacy-20261229/README.md) with rights-cleared, source-disjoint originals, independent double annotation, adjudication, clean leakage scan and powered frozen cells. Keep `v21-human-reserve-20261226` sealed. Expand the [V25 intake](quality/ml/v25-20261229/README.md) across KK/RU/EN/mixed finance, business, administration and law. Include negatives, aliases, identifiers, tables, metadata and all claimed formats. Check extraction and reviewer custody independently. Investigate original PDF rejections before claiming coverage.
- **Next learning experiment.** [V27](quality/ml/v27-20261230/README.md) found 38 correct standalone spans on 114 existing boundary errors, of which 16 survived union. Compare a single encoder with a whole-span objective and explicit PERSON and LOCATION contrasts against BIO on identical, domain-balanced draws. Audit the 878 unknown-bearing KK business lines for missing supervision first. Preserve separate miss and excess-masking gates. Keep the new DBT inventory blind.
- **Independent comparison.** Test [V26 Multi](quality/ml/v26-20261229/README.md) on new source-disjoint KK business groups with genuine adjacent organizations as negatives. Separate missing local anchors from fragments and residual literals elsewhere. Stratify repeats by aliases, case endings and ambiguity. Freeze the route, group sizes and risk limits before confirmation. Measure lost repeats, excess masking, RU/EN and mixed regressions, export, latency and restoration. Keep operator results separate. Require QR-07 before replacement. Exclude all six colliding CAP groups and verify effective draws before any fit.
- **Legal and business coverage.** Calibrate E1-AI annotation for additional [CAP volumes](quality/ml/cap-us-court-20261214/). Obtain rights-cleared correspondence and contracts, including Kazakh sources.
- **Kazakh organizations.** Confirm unseen organization recall and business precision independently while preserving KazNERD coverage. Private bilateral contracts and correspondence remain `NOT_EVALUATED`. Resolve SR-04 `OUTPUT_UNVERIFIED` on complete Kazakh PDFs.
- **Russian PERSON precision.** Require more complete parallel-news development data before a new precision claim. Keep the previously scored UNER PUD test out of selection ([replay](quality/ml/supervision-20261213/)).

## Hypotheses, not scheduled

| ID | Hypothesis | Class if opened | Opening evidence |
| --- | --- | --- | --- |
| H1 | Postal addresses beyond the grammars | Hybrid (T1 category) | Admitted real Kazakh or Russian text with address annotation showing misses the grammars cannot close |
| H2 | Contractual and commercial terms by clause classification | ML-assisted (suggestions for review) | A category defined in `PR-*` and an admitted Kazakh or Russian annotated contract corpus |
| H3 | Column suggestion without a header, from the share of cells already found | Deterministic over detector findings | User evidence of header-less tables |
| H4 | OCR for images and scans | ML-based extraction | An admitted real scanned Kazakh/Russian corpus with personal-data annotation, a verification method meeting `SR-04`/`SR-05` (verified TXT only), and a maintainer decision |
| H5 | Semantic categories (health, salary statements, quasi-identifiers) | Hybrid | A category defined in `PR-*` and admitted annotated data |
| H6 | Language-identification model | ML-assisted routing | A qualified recognizer whose passing scope cannot be expressed by script |

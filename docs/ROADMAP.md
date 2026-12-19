# PrivacyGuard Roadmap

Type: plan. Remaining work only; completed items are in Git history, [STATE.md](STATE.md) and the [quality record](quality/README.md). Item numbers are stable identifiers.

| # | Item | Depends on | Exit criteria |
| --- | --- | --- | --- |
| 3 | Real documents and formal identifiers: de-identified KZ/RU documents with human annotation of IIN, BIN, document numbers, phones, email and accounts. Verification data only; validators stay deterministic (D-14) | Data agreement and a compliant research route. `SR-16` permits pinned public releases in authorized cloud runtimes; non-public data stays local. | Precision and recall with Wilson 95 % intervals (`QR-05`); [`QR-06`](QUALITY.md#qr-06-external-profile-qualification) recorded `PASS` or `FAIL` |
| 5 | Qualify the signed Windows distribution | Authorized publicly trusted code-signing identity with timestamp service, production Ed25519 key on a signing workstation, a clean Windows standard-user profile and the release download channel | Sign per the [signing procedure](admin/deployment.md#signed-releases-and-verified-updates) the commit that passed hosted Verify and Qualify lifecycle; independently verify publisher, chain and timestamp; install the downloaded Setup on clean Windows under a standard user and record Mark of the Web and actual SmartScreen or Smart App Control behaviour; run a signed update and removal; click the Explorer verbs and drag a file from Explorer by hand ([handoff scope](quality/windows-1.20.md)). |
| 9 | Qualify enterprise delivery through a deployment agent | A managed test device enrolled in Intune or Configuration Manager, the signed Setup (ROADMAP 5), Outlook | Deliver the signed Setup `--machine --policy` as a Win32 app and as a Configuration Manager application with `detect.ps1`, update and uninstall through the agent; the window's «Установить для всех» with a real UAC prompt; Outlook attachment drag recorded |
| 10 | Qualify recursive folder export and recovery (D-53) | Dedicated Windows host and local storage | Process 100,000 distinct supported files through the installed worker, record QR-10/11 measurements and verify recovery across reboot, disk exhaustion, missing sources and policy changes. |
| 11 | Production readiness | Authorized deployment environment and participants | Independent security review, signed distribution, cross-domain leakage assessment and privacy-preserving pilot with completion, timing, correction and failure rates. |

Opening external communication is not planned; it requires item 3 with `QR-06` `PASS`, every condition of [`SR-09`](security-model.md#sr-09-external-communication), and a maintainer decision.

## Open ML directions (H7)

- **Russian and English organizations.** Measure informal and emerging entities, hard negatives (products, events, common nouns) and human-verified non-news Russian text. Compare with the [business encoder](quality/README.md#47-business-domain-and-legal-organization-encoder-v5-ner-org-in-1240-detectionv26-2026-12-15).
- **Legal and business coverage.** Calibrate E1-AI annotation for additional [CAP volumes](quality/ml/cap-us-court-20261214/). Obtain rights-cleared correspondence and contracts, including Kazakh sources.
- **Kazakh organizations.** Reduce false positives in original official news while preserving long-name coverage. Select using development data only. Require fresh publisher-separated news and eligible-only scoring after both document and sample checks. Keep [V8 confirmation](quality/ml/kk-org-v8-20261218/confirmation.json) out of selection and future qualification. Obtain rights-cleared Kazakh business correspondence and contracts. [V10](quality/ml/kk-org-v10-20261219/) shows that KazNERD-only hard negatives and positive-only teacher labels cannot fix the remaining errors. Next, obtain complete business and administrative labels with trusted negatives for generic heads, place names and maslikhat mentions. Also calibrate R2 on organization-dense lines before annotating the unscored `v10-reserve`.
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

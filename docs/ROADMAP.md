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

- **Russian and English organizations.** V20 (`1.39.0`, `xlmr-base-l12-org-v20-20261225`) remains the shipped operational baseline (with qualification gaps disclosed in [V23 audit](quality/ml/v23-multilingual-20261228/v20-qualification-audit.json)) after V21, V22, recovered 8-layer `xlmr-base-l8-org-v22-20261227` (`objective 0.6516`), and controlled V23 `xlmr-base-l12-org-v23-20261228` (rejected at dev screen: unregularized missing-`LOCATION` marginalization cut neural FPs `25%–31%` and lifted `mapa-en-dev`/`factrueval` full protection, but absorbed borderline legal orgs on `tab-echr-dev`, `-2.42 pp` F1; [V23 study](quality/ml/v23-multilingual-20261228/README.md)). Remaining gaps: two-reviewer human annotation of the untouched 38-document 4-language reserve `v21-human-reserve-20261226` (`NOT_EVALUATED`), explicit calibrated `LOCATION` annotation (or bounded prior) for `ru-ai-complete-v3`/`cuad`/`enron` so `LOCATION` contrast is preserved without legal-org recall loss, informal English recall/precision (`wnut16-test`, `tweebank-ner-test`, `wnut17-test`) without losing business/legal precision, general-news Russian coverage (`uner-ru-pud-test`), and QAT/distillation for faster offline inference within the `99%` parity gate. Untouched Human E1 `mapa-en-test` and `v21-human-reserve-20261226` remain unconsumed.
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

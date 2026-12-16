# PrivacyGuard Roadmap

Type: plan. Remaining work only; completed items are in Git history, [STATE.md](STATE.md) and the [quality record](quality/README.md). Item numbers are stable identifiers.

| # | Item | Depends on | Exit criteria |
| --- | --- | --- | --- |
| 3 | Real documents and formal identifiers: de-identified KZ/RU documents with human annotation of IIN, BIN, document numbers, phones, accounts. Verification data only; validators stay deterministic (D-14) | Data agreement and a compliant research route. `SR-16` permits pinned public releases in authorized cloud runtimes; non-public data stays local. | Precision and recall with Wilson 95 % intervals (`QR-05`); [`QR-06`](QUALITY.md#qr-06-external-profile-qualification) recorded `PASS` or `FAIL` |
| 5 | Qualify the signed Windows distribution | Authorized publicly trusted code-signing identity with timestamp service, production Ed25519 key on a signing workstation, a clean Windows standard-user profile and the release download channel | The development-signed lifecycle is verified on disposable runners ([record](quality/qa-1.22.md#release-qualification-for-1221)). Remaining: sign per the [signing procedure](admin/deployment.md#signed-releases-and-verified-updates) the commit that passed hosted Verify and Qualify lifecycle; independently verify publisher, chain and timestamp; install the downloaded Setup on clean Windows under a standard user and record Mark of the Web and actual SmartScreen or Smart App Control behaviour; run a signed update and removal; click the Explorer verbs and drag a file from Explorer by hand ([handoff scope](quality/windows-1.20.md)). |
| 9 | Qualify enterprise delivery through a deployment agent | A managed test device enrolled in Intune or Configuration Manager, the signed Setup (ROADMAP 5), Outlook | Machine scope, managed policy, ACLs, a standard employee, `detect.ps1`, rollback and `QuietUninstallString` are verified on disposable elevated runners ([record](quality/qa-1.22.md#release-qualification-for-1221)). Remaining: deliver the signed Setup `--machine --policy` as a Win32 app and as a Configuration Manager application with `detect.ps1`, update and uninstall through the agent; the window's «Установить для всех» with a real UAC prompt; Outlook attachment drag recorded |
| 10 | Qualify recursive folder export and recovery (D-53) | Dedicated Windows host and local storage | Process 100,000 distinct supported files through the installed worker, record QR-10/11 measurements and verify recovery across reboot, disk exhaustion, missing sources and policy changes. |
| 11 | Production readiness | Authorized deployment environment and participants | Independent security review, signed distribution, cross-domain leakage assessment and privacy-preserving pilot with completion, timing, correction and failure rates. |

Opening external communication is not planned; it requires item 3 with `QR-06` `PASS`, every condition of [`SR-09`](security-model.md#sr-09-external-communication), and a maintainer decision.

## Open ML directions (H7)

- **Russian and English organizations.** Balanced 50/50 V4 (`e5-small-l6-org-v4-bal50-ow15-20261215`, `detection.v25`, `1.23.0`) resolved the V2/V3 Russian data bottleneck and lifted fresh Russian E1-AI F1 to 87.3% (+17.3 pp) and E1 `factrueval-2016` F1 to 81.2% (+8.3 pp) while improving English E1 across domains ([quality §46](quality/README.md#46-balanced-russian-and-english-organization-encoder-v4-ner-org-in-1230-detectionv25-2026-12-15)). Remaining headroom: social/informal and emerging entities (`wnut17`, `btc-twitter`), non-news human-verified Russian E1 corpora, and hard negatives (common nouns, products, events).
- **Legal and business coverage.** EUR-Lex is closed: recovered extractor votes give positive PERSON proposals only, and 36 of 48 openings matched MAPA ([recovery](quality/ml/supervision-20261213/#recovered-extractor-votes-14-december-2026)). [US court records](quality/ml/cap-us-court-20261214/) (CAP, public domain) now give source-independent R2 development and confirmation references and drove `detection.v21`. Next: calibrated E1-AI annotation of further CAP volumes for learning, and rights-cleared contracts and correspondence, which remain unmeasured. Kazakh AI reserve labels share teachers with training. Keep development and confirmation separate at intake.
- **Russian PERSON precision.** The [new replay control](quality/ml/supervision-20261213/) reduced precision on FactRuEval development. Require more complete parallel-news development data before making a new precision claim. Keep the previously scored UNER PUD test out of selection.

## Hypotheses, not scheduled

| ID | Hypothesis | Class if opened | Opening evidence |
| --- | --- | --- | --- |
| H1 | Postal addresses beyond the grammars | Hybrid (T1 category) | Admitted real Kazakh or Russian text with address annotation showing misses the grammars cannot close |
| H2 | Contractual and commercial terms by clause classification | ML-assisted (suggestions for review) | A category defined in `PR-*` and an admitted Kazakh or Russian annotated contract corpus |
| H3 | Column suggestion without a header, from the share of cells already found | Deterministic over detector findings | User evidence of header-less tables |
| H4 | OCR for images and scans | ML-based extraction | An admitted real scanned Kazakh/Russian corpus with personal-data annotation, a verification method meeting `SR-04`/`SR-05` (verified TXT only), and a maintainer decision |
| H5 | Semantic categories (health, salary statements, quasi-identifiers) | Hybrid | A category defined in `PR-*` and admitted annotated data |
| H6 | Language-identification model | ML-assisted routing | A qualified recognizer whose passing scope cannot be expressed by script |

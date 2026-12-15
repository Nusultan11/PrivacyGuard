# PrivacyGuard Roadmap

Type: plan. Remaining work only; completed items are in Git history, [STATE.md](STATE.md) and the [quality record](quality/README.md). Item numbers are stable identifiers.

| # | Item | Depends on | Exit criteria |
| --- | --- | --- | --- |
| 3 | Real documents and formal identifiers: de-identified KZ/RU documents with human annotation of IIN, BIN, document numbers, phones, accounts. Verification data only; validators stay deterministic (D-14) | Data agreement and a compliant research route. `SR-16` permits pinned public releases in authorized cloud runtimes; non-public data stays local. | Precision and recall with Wilson 95 % intervals (`QR-05`); [`QR-06`](QUALITY.md#qr-06-external-profile-qualification) recorded `PASS` or `FAIL` |
| 5 | Qualify the signed Windows distribution and confirm the end-user lifecycle | Authorized publicly trusted signing identity, timestamp services, production Ed25519 key and clean Windows standard-user environment | Require successful [hosted verification](developer/api.md#6-tests-and-verification) of the release commit. Independently verify publisher and timestamp, signed install, update, recovery, removal of application components and both data choices. In a clean Windows profile verify native Explorer drag and the installer-created Send To entry, then test data removal with no other installation present. [Scope of the isolated handoff test](quality/windows-1.20.md). Record actual SmartScreen behavior on the downloaded Setup. [Signing procedure](admin/deployment.md#signed-releases-and-verified-updates). |
| 9 | Qualify enterprise deployment in an administrator environment | An elevated Windows account or a managed test device (Intune or Configuration Manager); Structurizr for `workspace.dsl` validation | Machine-scope install, `--machine --policy` Setup, managed policy through `privacyguard.admin install-policy` and the window's UAC path, trust check of the installed `%ProgramData%` ACL, `detect.ps1`, `QuietUninstallString`, update and `-AllowDowngrade` rollback recorded in STATE; Explorer verbs clicked by hand in Explorer; Outlook attachment drag recorded |

Opening external communication is not planned; it requires item 3 with `QR-06` `PASS`, every condition of [`SR-09`](security-model.md#sr-09-external-communication), and a maintainer decision.

## Open ML directions (H7)

- **Russian and English organizations.** Require broader complete labels for common nouns, products, organizations and events in the same contexts. The [script-specific v3 screen](quality/ml/consolidation-20261213/selection.json) lost Russian PERSON F1. The [masked supervision study](quality/ml/supervision-20261213/) found lower organization coverage after continuation. Compare a new source on development data with document-level checks before opening a new confirmation cohort.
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

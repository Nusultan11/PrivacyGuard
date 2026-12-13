# PrivacyGuard Roadmap

Type: plan. Remaining work only; completed items are in Git history, [STATE.md](STATE.md) and the [quality record](quality/README.md). Item numbers are stable identifiers.

| # | Item | Depends on | Exit criteria |
| --- | --- | --- | --- |
| 3 | Real documents and formal identifiers: de-identified KZ/RU documents with human annotation of IIN, BIN, document numbers, phones, accounts. Verification data only; validators stay deterministic (D-14) | Data agreement and a compliant research route. `SR-16` permits pinned public releases in authorized cloud runtimes; non-public data stays local. | Precision and recall with Wilson 95 % intervals (`QR-05`); [`QR-06`](QUALITY.md#qr-06-external-profile-qualification) recorded `PASS` or `FAIL` |
| 5 | Qualify the signed Windows distribution and confirm the end-user lifecycle | Authorized publicly trusted signing identity, timestamp services, production Ed25519 key and clean Windows standard-user environment | Require successful [hosted verification](developer/api.md#6-tests-and-verification) of the release commit. Independently verify publisher and timestamp, signed install, update, recovery, removal of application components and both data choices. Record actual SmartScreen behavior on the downloaded Setup. [Signing procedure](admin/deployment.md#signed-releases-and-verified-updates). |
| 9 | Qualify enterprise deployment in an administrator environment | An elevated Windows account or a managed test device (Intune or Configuration Manager); Structurizr for `workspace.dsl` validation | Machine-scope install, `--machine --policy` Setup, managed policy through `privacyguard.admin install-policy` and the window's UAC path, trust check of the installed `%ProgramData%` ACL, `detect.ps1`, `QuietUninstallString`, update and `-AllowDowngrade` rollback recorded in STATE; Explorer verbs clicked by hand in Explorer; Outlook attachment drag recorded |

Opening external communication is not planned; it requires item 3 with `QR-06` `PASS`, every condition of [`SR-09`](security-model.md#sr-09-external-communication), and a maintainer decision.

## Open ML directions (H7)

Use the [large 1.16.1 baseline](quality/load-1.16.1-scale.json) for the next encoder change. Repeat the interleaved 28,000-row and 3,000-paragraph runs, including process CPU and peak memory. Kazakh CSV analysis still costs 1.33× the 1.15.0 time with the two required encoder passes. Freeze the same source groups and document denominators for both sides of each paired comparison.

- **Russian and English `ORGANIZATION` refinement:** `ner-org` (`e5-small-l6-org-v2-fresh-20261207`, `t=0.90`, shipped in 1.14.0 `detection.v16`, D-35; [quality §37](quality/README.md#37-russian-and-english-organization-encoder-ner-org-integration-in-1140-detectionv16-d-35-2026-12-08)) closed the rules-only gap across Russian news (`factrueval-2016` 73.4% F1 / 93.7% P), R2 Russian admin (`67.8%` F1 / `89.9%` P), English legal (`tab-echr-test` 68.0% F1 / 94.4% P), financial (`ener-sec-filings-test` 58.4% F1 / 80.3% P), and general/news/web domains (50–79% F1); the v3 candidate trained with 97,711 `QR-15` Russian rows was rejected at development: English precision stayed below the floor, and the gain on Russian protection did not carry over ([quality §42](quality/README.md#42-russian-and-english-organization-v3-candidate-2026-12-13)). Next: add English and Russian hard negatives (common nouns, product and event names) or a per-language threshold, then retrain from the same corpus. Targets remain `uner-ru-pud-test` precision (currently 59.7%) and social-media precision (`wnut17-test` 66.3%).
- **Legal `PERSON` coverage after `ner-person` (1.16.0, D-41):** English EU judgments recall 75 % at 73 % precision (`mapa-en-test`, E1, now `reported_before`). Keep the planned English EUR-Lex caselaw QR-15 evaluation (`annotate_run.py --stage en-legal --profile english-gpu`, 60 acts) as a fresh English legal held-out part once Kaggle GPU quota allows. [Kazakh v6](quality/ml/kk-person-v6-20261212/) leaves 10/54 names exposed on R2 and 10/22 PERSON predictions unmatched on the repeated AI-labeled reserve. Acquire rights-cleared, source-independent legal, business and correspondence cohorts for boundary and precision checks. Separate the next development set from the confirmation set before any further training. Do not tune on either scored legal cohort.
- **Russian `PERSON` precision on parallel news:** `uner-ru-pud-test` precision fell 90.4 → 84.8 % in 1.16.0; calibrated Russian news `PERSON` data can restore it.

## Hypotheses, not scheduled

| ID | Hypothesis | Class if opened | Opening evidence |
| --- | --- | --- | --- |
| H1 | Postal addresses beyond the grammars | Hybrid (T1 category) | Admitted real Kazakh or Russian text with address annotation showing misses the grammars cannot close |
| H2 | Contractual and commercial terms by clause classification | ML-assisted (suggestions for review) | A category defined in `PR-*` and an admitted Kazakh or Russian annotated contract corpus |
| H3 | Column suggestion without a header, from the share of cells already found | Deterministic over detector findings | User evidence of header-less tables |
| H4 | OCR for images and scans | ML-based extraction | An admitted real scanned Kazakh/Russian corpus with personal-data annotation, a verification method meeting `SR-04`/`SR-05` (verified TXT only), and a maintainer decision |
| H5 | Semantic categories (health, salary statements, quasi-identifiers) | Hybrid | A category defined in `PR-*` and admitted annotated data |
| H6 | Language-identification model | ML-assisted routing | A qualified recognizer whose passing scope cannot be expressed by script |

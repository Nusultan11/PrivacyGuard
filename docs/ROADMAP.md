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

- **Russian and English organizations.** V18 (`1.37.0`, `detection.v37`, [study](quality/ml/v18-multilingual-20261223/)) consolidated 33 canonical KK/RU/EN datasets into a globally deduplicated `contamination-scan.v3` corpus and upgraded non-Kazakh `ner-org` to 12-layer `e5-small-l12-org-v18-20261223`, cutting residual ORG mentions by `76.9%` on fresh EN SEC notices, `39.7%` on CUAD contracts, `25.6%` on US court opinions, `21.0%` on FactRuEval, and `17.5%` on UNER EN EWT while raising `wnut17-test` ORG precision (`0.6628 → 0.7473`). Remaining open gaps: (1) commercial-contract and Russian KASE ORG FP density (`cuad` `9.39/1k`, `ru-v18-biz-confirm` `14.34/1k`) via hard negatives (corporate role phrases, ticker descriptors, common nouns), (2) human-verified non-news Russian business text, and (3) a new independent KK/RU/EN confirmation reserve after consuming `{kk,ru,en}-v18-biz-confirm-r2-20261223`.
- **Legal and business coverage.** Calibrate E1-AI annotation for additional [CAP volumes](quality/ml/cap-us-court-20261214/). Obtain rights-cleared correspondence and contracts, including Kazakh sources.
- **Kazakh organizations.** V17 (`1.36.0`, `detection.v36`, [study](quality/ml/kk-org-v17-20261223/)) retains the qualified V15 encoders (`e5-small-l12-kk-org-v15-20261222`) and substantially closes Kazakh morphological repeat propagation and entity-linking gaps (`21 → 2` E2E repeat misses on historical V16 confirm, `0` repeat misses on fresh V17 confirm `kk-v17-biz-confirm-r2-20261223`, `+19.23 pp` repeat protection consistency, `+12.59 pp` linking consistency). Remaining open gaps: (1) business-domain ORG precision / FP density (`~10 FP/1k` on V15/V17) without regressing unseen ORG or E1 `kaznerd-test`, (2) non-public bilateral private-sector contracts/correspondence (`NOT_EVALUATED`) and a new independent confirmation reserve after consuming `kk-v17-biz-confirm-r2-20261223`, and (3) PDF redaction verification alignment for complete Kazakh PDFs hitting SR-04 `OUTPUT_UNVERIFIED`.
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

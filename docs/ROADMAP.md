# PrivacyGuard Roadmap

Type: plan. Remaining work only; completed items are in Git history and [STATE.md](STATE.md); item 6 (T1 at the agreed data scale) closed in 1.3.0 with the Kazakh organization model ([quality §5.6](quality/README.md#56-roadmap-6-agreed-data-scale-and-kazakh-organizations)); item 4 (format coverage) closed in 1.4.0 ([quality §8](quality/README.md#8-format-coverage-roadmap-4)). Item numbers are stable identifiers. Each item, or each lettered step, is one work cycle ([AGENTS.md §4](../AGENTS.md#4-task-procedure)).

Item 7 (document-wide name consistency) ended at development screening. A new trial requires independent licensed documents with human annotation of repeated names across segments. [Quality §9](quality/README.md#9-document-wide-name-consistency-roadmap-7).

| # | Item | Depends on | Exit criteria |
| --- | --- | --- | --- |
| 3 | Real documents and formal identifiers: contractually de-identified KZ/RU documents with human annotation of IIN, BIN, document numbers, phones, accounts. Verification data only; validators stay deterministic (D-14) | Data agreement and a compliant research route. SR-16 permits pinned public releases in authorized cloud runtimes. A non-public route needs separately approved requirements. | Precision and recall with Wilson 95 % intervals (`QR-05`); [`QR-06`](QUALITY.md#qr-06-external-profile-qualification) recorded `PASS` or `FAIL` |
| 5 | Qualify the signed Windows distribution and confirm the end-user lifecycle | Authorized publicly trusted signing identity, timestamp services, production Ed25519 key and clean Windows standard-user environment | Require successful [hosted verification](developer/api.md#6-tests-and-verification) of the release commit. Independently verify publisher and timestamp, signed install, update, recovery, removal of application components and both data choices. Record actual SmartScreen behavior on the downloaded Setup. [Signing procedure](admin/deployment.md#signed-releases-and-verified-updates). |

Opening external communication is not planned; it requires item 3 with `QR-06` `PASS`, every condition of [`SR-09`](security-model.md#sr-09-external-communication), and a maintainer decision.

Public data acquisition and annotation now have an [intake procedure](developer/api.md#human-annotation-and-admission). The [coverage matrix](quality/README.md#10-real-data-intake-and-qualification-readiness) tracks the evidence still required for item 3, repeated names, and remaining H7 scopes.

H7 Russian and English `PERSON` recognition closed in 1.5.0 with the `QR-07`-qualified `e5-small-l6-v4-20261128` ONNX model. [Quality §16](quality/README.md#16-multilingual-e5-small6-qualification-and-150-release-qr-07-pass). The v5 controlled experiment closed with no promotion. The next T1 corpus adds partial Russian administrative and literary-reference data and reserves the human-annotated English CrossNER Music cohort for its encyclopedic scope. A 120-document Russian administrative and legal held-out cohort is selected from the unexposed RusLawOD reserve and has no labels yet ([quality §20](quality/README.md#20-held-out-russian-administrative-and-legal-cohort)). The `QR-15` AI-assisted workflow is implemented for training and R1 reference use and needs GPU budget to run; E1 held-out use still needs human review ([quality §21](quality/README.md#21-ai-assisted-annotation-of-the-russian-administrative-cohort)). Russian business correspondence and contracts, representative English business held-out data, and non-news Kazakh business documents remain open. The v5 CrossNER AI and Literature results and the v4 English PUD and WNUT17 organization results are historical. [T1 corpus](quality/README.md#19-t1-corpus-expansion-after-v5) · [v5 qualification decision](quality/README.md#17-privacyguard-v5-development-diagnostics).

## Hypotheses, not scheduled

Each becomes an item only when its opening evidence exists ([ARCHITECTURE §7.1](ARCHITECTURE.md#71-capability-map)).

| ID | Hypothesis | Class if opened | Opening evidence |
| --- | --- | --- | --- |
| H1 | Postal addresses beyond the grammars | Hybrid (T1 category) | Admitted real Kazakh or Russian text with human address annotation showing misses the grammars cannot close |
| H2 | Contractual and commercial terms by clause classification | ML-assisted (suggestions for review) | A category defined in `PR-*` and an admitted Kazakh or Russian annotated contract corpus |
| H3 | Column suggestion without a header, from the share of cells already found | Deterministic over detector findings | User evidence of header-less tables |
| H4 | OCR for images and scans | ML-based extraction | An admitted real scanned Kazakh/Russian corpus with personal-data annotation, a verification method meeting `SR-04`/`SR-05` (verified TXT only), and a maintainer decision |
| H5 | Semantic categories (health, salary statements, quasi-identifiers) | Hybrid | A category defined in `PR-*` and admitted annotated data |
| H6 | Language-identification model | ML-assisted routing | A qualified recognizer whose passing scope cannot be expressed by script |
| H7 | T1 beyond 1.5.0: Russian and English organizations, Kazakh business documents, fresh native-Russian business/administrative held-out cohorts, and a successor of the Kazakh name model | Hybrid | Russian/English `PERSON` closed in 1.5.0 ([quality §16](quality/README.md#16-multilingual-e5-small6-qualification-and-150-release-qr-07-pass)). Remaining `ORGANIZATION` and non-news Kazakh coverage needs admitted human-annotated cohorts outside television news (`QR-01`–`QR-04`, `SR-16`). |

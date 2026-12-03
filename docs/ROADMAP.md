# PrivacyGuard Roadmap

Type: plan. Remaining work only; completed items are in Git history, [STATE.md](STATE.md) and the [quality record](quality/README.md). Item numbers are stable identifiers. Each item, or each lettered step, is one work cycle ([AGENTS.md §4](../AGENTS.md#4-task-procedure)).

| # | Item | Depends on | Exit criteria |
| --- | --- | --- | --- |
| 3 | Real documents and formal identifiers: contractually de-identified KZ/RU documents with human annotation of IIN, BIN, document numbers, phones, accounts. Verification data only; validators stay deterministic (D-14) | Data agreement and a compliant research route. SR-16 permits pinned public releases in authorized cloud runtimes. A non-public route needs separately approved requirements. | Precision and recall with Wilson 95 % intervals (`QR-05`); [`QR-06`](QUALITY.md#qr-06-external-profile-qualification) recorded `PASS` or `FAIL` |
| 5 | Qualify the signed Windows distribution and confirm the end-user lifecycle | Authorized publicly trusted signing identity, timestamp services, production Ed25519 key and clean Windows standard-user environment | Require successful [hosted verification](developer/api.md#6-tests-and-verification) of the release commit. Independently verify publisher and timestamp, signed install, update, recovery, removal of application components and both data choices. Record actual SmartScreen behavior on the downloaded Setup. [Signing procedure](admin/deployment.md#signed-releases-and-verified-updates). |

Opening external communication is not planned; it requires item 3 with `QR-06` `PASS`, every condition of [`SR-09`](security-model.md#sr-09-external-communication), and a maintainer decision.

Data acquisition follows the [intake procedure](developer/api.md#human-annotation-and-admission); the [coverage matrix](quality/README.md#10-real-data-intake-and-qualification-readiness) lists the evidence still required.

Open research within H7 (no scheduled item): Russian and English organization recognition (every candidate so far failed `QR-07` precision; the v6b checkpoint trained on quarantined truncated `kz-legal-corpus` and is kept as a rejected research reference only, [quality §24](quality/README.md#24-streamed-leakage-scan-and-v6-measurements-2026-12-02), [§26](quality/README.md#26-data-leakage-audit-and-remediation-v2-2026-12-03)); two-reviewer human E1 annotation of the reselected Russian administrative cohort `ru-admin-reselect-20261202` (annotated and evaluated as an R2 single-agent diagnostic reference only, [quality §25](quality/README.md#25-direct-single-agent-r2-annotation-and-diagnostic-evaluation-of-ru-admin-reselect-20261202-2026-12-03), while E1 still needs two reviewers, an adjudicator, and an approved rights record); an external-custody **Independent Blind Test** (`QR-04`), which needs independent human annotation and evaluator custody outside the repository and `PRIVACYGUARD_STORAGE_ROOT`. Long-document evaluation: under `contamination-scan.v3` only 1/127 `tab-echr-test` and 5/120 `ru-admin-reselect-20261202` documents are free of rare name-bearing context shared with learning text ([quality §27](quality/README.md#27-leakage-policy-v3-entity-context-strict-learning-side-parse-completeness-2026-12-03)); mention-level scoring (learned versus unseen mentions inside one document) or a cohort without such context is needed before any long-document quality claim. **Zero** unexposed public `held_out` parts remain in `evaluation/datasets.json` (`crossner-music-test` and `ener-sec-filings-test` were evaluated 6 times in `v11`/`v12` before/after runs and reclassified to `reported_before` on 2026-12-03).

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

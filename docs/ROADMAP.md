# PrivacyGuard Roadmap

Type: plan. Remaining work only; completed items are in Git history, [STATE.md](STATE.md) and the [quality record](quality/README.md). Item numbers are stable identifiers.

| # | Item | Depends on | Exit criteria |
| --- | --- | --- | --- |
| 3 | Real documents and formal identifiers: de-identified KZ/RU documents with human annotation of IIN, BIN, document numbers, phones, accounts. Verification data only; validators stay deterministic (D-14) | Data agreement and a compliant research route. `SR-16` permits pinned public releases in authorized cloud runtimes; non-public data stays local. | Precision and recall with Wilson 95 % intervals (`QR-05`); [`QR-06`](QUALITY.md#qr-06-external-profile-qualification) recorded `PASS` or `FAIL` |
| 5 | Qualify the signed Windows distribution and confirm the end-user lifecycle | Authorized publicly trusted signing identity, timestamp services, production Ed25519 key and clean Windows standard-user environment | Require successful [hosted verification](developer/api.md#6-tests-and-verification) of the release commit. Independently verify publisher and timestamp, signed install, update, recovery, removal of application components and both data choices. Record actual SmartScreen behavior on the downloaded Setup. [Signing procedure](admin/deployment.md#signed-releases-and-verified-updates). |

Opening external communication is not planned; it requires item 3 with `QR-06` `PASS`, every condition of [`SR-09`](security-model.md#sr-09-external-communication), and a maintainer decision.

## Open ML directions (H7)

- **Russian and English `ORGANIZATION` recognition:** `e5-small-l6-org-v2-fresh-20261207` (`t=0.95`, trained with `masc-3.0.0-train` and calibrated AI-verified `ru-ai-complete-v1`, archived at `models/checkpoints/e5-small-l6-org-v2-fresh-onnx-61c71542`, `load-v2-fresh.json` E4 PASS; [quality §36](quality/README.md#36-russian-and-english-organization-corpus-expansion-and-v2-candidate-evaluation-2026-12-08)) raised R2 Russian admin precision `70.1 → 96.7%` (42.9% R, 59.4% F1, 15 NER FPs), SEC filings F1 `35.3 → 45.6%` (83.6% P), and `wnut17-test` P `66.2 → 75.5%` with zero PERSON/Kazakh regression, but stayed `rejected` out of `src/` due to `uner-ru-pud-test` (`67.8% < 85%`), `wnut17-test` (`75.5% < 80%`), and `crossner-literature-test` (`75.8% < 85%`); next step is higher-precision Russian general-news/business `QR-15` scaling to close the 28:1 EN:RU training imbalance.
- **English legal `PERSON` recall:** MAPA EUR-Lex English recall is 31% (`mapa-en-test`, E1); domain-diverse legal training data can improve coverage.
- **Kazakh non-news scaling:** `ner-kk` (`e5-small-kk-screen-c-ai-20261207`, 1.13.0) closed the Kazakh legal over-protection gap using 809 AI-verified `kk-legal-ai-v1` sentences; expanding calibrated AI-verified Kazakh legal/business corpora can further raise Kazakh legal `PERSON` recall (currently 46% on R2 `kk-adilet-r2-20261204` at 92.6% precision).

## Hypotheses, not scheduled

| ID | Hypothesis | Class if opened | Opening evidence |
| --- | --- | --- | --- |
| H1 | Postal addresses beyond the grammars | Hybrid (T1 category) | Admitted real Kazakh or Russian text with address annotation showing misses the grammars cannot close |
| H2 | Contractual and commercial terms by clause classification | ML-assisted (suggestions for review) | A category defined in `PR-*` and an admitted Kazakh or Russian annotated contract corpus |
| H3 | Column suggestion without a header, from the share of cells already found | Deterministic over detector findings | User evidence of header-less tables |
| H4 | OCR for images and scans | ML-based extraction | An admitted real scanned Kazakh/Russian corpus with personal-data annotation, a verification method meeting `SR-04`/`SR-05` (verified TXT only), and a maintainer decision |
| H5 | Semantic categories (health, salary statements, quasi-identifiers) | Hybrid | A category defined in `PR-*` and admitted annotated data |
| H6 | Language-identification model | ML-assisted routing | A qualified recognizer whose passing scope cannot be expressed by script |

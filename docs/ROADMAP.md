# PrivacyGuard Roadmap

Type: plan. Remaining work only; completed items are in Git history and [STATE.md](STATE.md); item 6 (T1 at the agreed data scale) closed in 1.3.0 with the Kazakh organization model ([quality §5.6](quality/README.md#56-roadmap-6-agreed-data-scale-and-kazakh-organizations)); item 4 (format coverage) closed in 1.4.0 ([quality §8](quality/README.md#8-format-coverage-roadmap-4)). Item numbers are stable identifiers. Each item, or each lettered step, is one work cycle ([AGENTS.md §4](../AGENTS.md#4-task-procedure)).

Item 7 (document-wide name consistency) ended at development screening. A new trial requires independent licensed documents with human annotation of repeated names across segments. [Quality §9](quality/README.md#9-document-wide-name-consistency-roadmap-7).

| # | Item | Depends on | Exit criteria |
| --- | --- | --- | --- |
| 3 | Real documents and formal identifiers: contractually de-identified KZ/RU documents with human annotation of IIN, BIN, document numbers, phones, accounts. Verification data only; validators stay deterministic (D-14) | Data agreement and a compliant research route. SR-16 permits pinned public releases in authorized cloud runtimes. A non-public route needs separately approved requirements. | Precision and recall with Wilson 95 % intervals (`QR-05`); [`QR-06`](QUALITY.md#qr-06-external-profile-qualification) recorded `PASS` or `FAIL` |
| 5 | Signed release: signed installer (MSIX or signed PowerShell) and signature-verified updates | A code-signing certificate | Install without a SmartScreen warning; reproducible build; updater rejects unsigned or altered packages |

Opening external communication is not planned; it requires item 3 with `QR-06` `PASS`, every condition of [`SR-09`](security-model.md#sr-09-external-communication), and a maintainer decision.

Public data acquisition and annotation now have an [intake procedure](developer/api.md#human-annotation-and-admission). The [coverage matrix](quality/README.md#10-real-data-intake-and-qualification-readiness) tracks the evidence still required for item 3, repeated names and H7.

H7 Russian and English development uses 97,321 deployment-eligible Russian lines (mostly partial labels, [quality §13](quality/README.md#13-deployable-russian-data-and-model-provenance)) and admitted `uner-en-ewt-train` (11,445 lines). A compact `cointegrated/rubert-tiny2` ONNX export (40.24 MB, 99.40 % parity, 30,410 chars/s, `scope=non_kazakh`, `PERSON`, `t=0.98`) passed all 12 development checks and 5 of 7 held-out test parts (`tab-echr-test`, `uner-en-ewt-test`, `btc-twitter/held_out`, `factrueval-2016/reported_before`, `kaznerd`), but failed `QR-07` criterion 2 precision on `uner-ru-pud-test` (87.58 % vs 1/1 rules 100 %) and `wnut17-test` (78.75 % vs 10/10 rules 100 %); production retains 1.4.0 ([quality §15](quality/README.md#15-compact-multilingual-ner-and-independent-qualification)). H7 qualification and production integration still require fresh representative held-out cohorts and every `QR-07`/`QR-14` gate. See [Russian corpus expansion](quality/README.md#11-russian-corpus-expansion) for the corrected partition and gaps by domain.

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
| H7 | T1 beyond 1.3.0: names and organizations in Russian and English text, Kazakh business documents, a successor of the Kazakh name model | Hybrid | Russian development is open as described above. English trials need admitted learning and development evidence relevant to observed errors. New Kazakh coverage needs public, licensed human annotations outside KazNERD's television news for a fresh held-out cohort (`QR-01`–`QR-04`, `SR-16`). |

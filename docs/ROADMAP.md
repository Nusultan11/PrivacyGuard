# PrivacyGuard Roadmap

Type: plan. Remaining work after version 1.2.1. Completed stages are in [history/README.md](history/README.md); item 1 (verification gaps of 1.1.0) closed in 1.1.1; item 2 (shared name and organization recognizer, task T1) narrowed in 1.2.0 (model for personal names in Kazakh text) and closed on 2026-11-26 with every further candidate rejected on measurements and the data blockers recorded ([STATE §2](STATE.md#2-measurements), [quality §5](quality/README.md#5-name-model-why-which-and-where)); reopening conditions are hypothesis H7. Item numbers are stable identifiers. Each item is one work cycle ([AGENTS.md §4–7](../AGENTS.md#4-preflight)).

| # | Item | Scope | Exit criteria |
| --- | --- | --- | --- |
| 3 | Real documents and formal identifiers | Obtain contractually de-identified real KZ/RU documents with human annotation of IIN, BIN, document numbers, phones, and accounts (stored outside repo). Verification data only: the validators stay deterministic (D-14). | Precision/recall with Wilson 95% CIs (`QR-05`); [`QR-06`](QUALITY.md#qr-06-external-profile-qualification) recorded as `PASS` or `FAIL`. |
| 4 | Format coverage | Excel formulas; PDF redaction graphics; PPTX. Deterministic extraction and writing (D-14); OCR is hypothesis H4. | Each format passes `SR-04` verification; unverifiable parts still block original-format output (`SR-05`). |
| 5 | Signed release | Signed installer (MSIX or signed PowerShell) and signature-verified updates. | Install without SmartScreen warning; reproducible build; updater rejects unsigned/altered packages. |

Opening external/cloud communication is not on the roadmap; it requires item 3 with `QR-06` = `PASS`, every condition of [`SR-09`](security-model.md#sr-09-external-communication), and a maintainer decision.

## Hypotheses, not scheduled

Not justified now ([ARCHITECTURE §9.1](ARCHITECTURE.md#91-capability-map-d-14)). Each becomes a roadmap item only when its opening evidence exists.

| ID | Hypothesis | Class if opened | Opening evidence |
| --- | --- | --- | --- |
| H1 | Postal addresses beyond the grammars | Hybrid (T1 category) | Admitted real Kazakh or Russian text with human address annotation showing misses the grammars cannot close |
| H2 | Contractual and commercial terms by clause classification | ML-assisted (suggestions for review) | A defined category in `PR-*` and an admitted Kazakh or Russian annotated contract corpus |
| H3 | Column suggestion without a header, from the share of cells already found | Deterministic over detector findings | User evidence of header-less tables; E2 tests and installed verification (suggestions act only through review) |
| H4 | OCR for images and scans | ML-based extraction | An admitted real scanned Kazakh/Russian corpus with personal-data annotation, a verification method meeting `SR-04`/`SR-05` (verified TXT only), and a maintainer decision |
| H5 | Semantic categories (health, salary statements, quasi-identifiers) | Hybrid | A category defined in `PR-*` and admitted annotated data |
| H6 | Language-identification model | ML-assisted routing | A qualified model whose passing scope cannot be expressed by script |
| H7 | Transformer recognizer for organizations (and names) beyond D-12, task T1 | Hybrid | Any one of: (a) admitted licensed human-annotated learning data where precision failed (Russian organizations, English web text: none found, [register](../evaluation/datasets.json) `excluded`); (b) a public licensed Kazakh business text annotated by people, as a fresh `held_out` part (contractual documents cannot be evaluated: `QR-13` puts evaluation on Kaggle, `SR-16` forbids uploading them); (c) a maintainer decision on `QR-07` for a measured case — the 2-layer encoder beside the name model met resources and raised KazNERD test organization F1 11.9 → 63.5 % but lost 14.3 points of precision against rules whose precision rests on about ten findings ([quality §5.4](quality/README.md#54-shallower-encoder-roadmap-2b)). Not repeated without new evidence: 12-layer MiniLM (prose 7.2×), 3-layer beside spaCy (prose 2.18×), 2-layer at the same threshold, XLM-R base (size), `en_core_web_sm`, the spaCy model on all text or for organizations, silver-trained third-party models (D-02), distillation, synthetic or template data (`QR-02`) |

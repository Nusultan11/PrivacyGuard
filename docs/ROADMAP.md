# PrivacyGuard Roadmap

Type: plan. Remaining work only; completed items are in Git history and [STATE.md](STATE.md). Item numbers are stable identifiers. Each item, or each lettered step, is one work cycle ([AGENTS.md §4](../AGENTS.md#4-task-procedure)).

| # | Item | Depends on | Exit criteria |
| --- | --- | --- | --- |
| 3 | Real documents and formal identifiers: contractually de-identified KZ/RU documents with human annotation of IIN, BIN, document numbers, phones, accounts (stored outside the repository). Verification data only; validators stay deterministic (D-14) | A data agreement | Precision and recall with Wilson 95 % intervals (`QR-05`); [`QR-06`](QUALITY.md#qr-06-external-profile-qualification) recorded `PASS` or `FAIL` |
| 4 | Format coverage: Excel formulas, PDF redaction graphics, PPTX; deterministic extraction and writing | — | Each format passes `SR-04`; unverifiable parts still block original-format output (`SR-05`) |
| 5 | Signed release: signed installer (MSIX or signed PowerShell) and signature-verified updates | A code-signing certificate | Install without a SmartScreen warning; reproducible build; updater rejects unsigned or altered packages |
| 6 | T1 recognizer at the agreed data scale, reusing existing models (steps below) | Kaggle | Every step's receipt committed and [models.json](../evaluation/models.json) updated; either a replacement qualified (`QR-07`), integrated, and installed-verified (`QR-14`, `QR-09`), or a rejection recorded with measurements |

Opening external communication is not planned; it requires item 3 with `QR-06` `PASS`, every condition of [`SR-09`](security-model.md#sr-09-external-communication), and a maintainer decision.

## Item 6 steps

Rules: [ARCHITECTURE §7](ARCHITECTURE.md#7-statistical-recognition-hybrid-architecture), [`QR-03`](QUALITY.md#qr-03-dataset-roles-splits-and-budgets), [`QR-07`](QUALITY.md#qr-07-statistical-model-qualification), [`QR-13`](QUALITY.md#qr-13-ml-computation-and-experiment-records), [`QR-14`](QUALITY.md#qr-14-model-lifecycle-and-reuse). The earlier corpus held 9,999 training lines (kk 4,450, ru 1,100, en 4,449); the agreed budget allows 10,000 per language, so steps 6a–6c have new data for Kazakh and English. Russian stays limited to FactRuEval-2016 until a licensed corpus is admitted.

| Step | Work | Exit criteria |
| --- | --- | --- |
| 6a Data | `data_audit.py`; `train_ner.py prepare` at the register budget; `data_audit.py --corpus` | Audit, prepare, and corpus-audit receipts; per-language counts and the Russian shortfall reported; every preprocessing step tied to an audit count |
| 6b Baselines | Rules only, the shipped `spacy-ner-v2`, and every registered checkpoint unchanged (`minilm-l12-ft`, `-k3-ft`, `-k2-ft`) on the new development parts | Development receipts per language and category; error analysis of each |
| 6c Reuse versus retraining | For the families that 6b shows can close a gap: continued training from the registered checkpoint (`train_ner.py train --init`, `train_transformer.py --model <checkpoint>`) against training from the pretrained initialization, same recipe; learning curve 10,000 → 30,000; Optuna only where the objective falls; three seeds | Comparison receipt; regression against the parent per language and category (`QR-14`); error analysis; models.json entries with parents |
| 6d Composition | Shared recognizer for names and organizations against the smallest specialized set (for example the shipped Kazakh name model beside an organization model), on the integrated detector | Development system against a plan fixed beforehand; resources on every `load_app.py` fixture and parity (`QR-07` criteria 4–5) |
| 6e Qualification | One test run of the frozen composition on every admitted test part it is not exposed to | `QR-07` criteria 1–3 `PASS` or `FAIL`; a category or language without an unexposed test part stays `NOT_EVALUATED` and is not shipped |
| 6f Integration | Package, digest, `POLICY_VERSION` bump, installer, window wording | `QR-14` replacement steps; installed verification; STATE, README, and guides updated |

Known constraints:
- Kazakh organizations: KazNERD test (`reported_before`) was used to reject `minilm-l12-k2-ft`; a descendant trained for that gap needs a fresh `held_out` Kazakh part. No public licensed Kazakh business text with human entity annotation exists; contractual documents cannot be evaluated on Kaggle (`QR-13`, `SR-16`).
- Russian and English web text: precision failed where learning data is thin; NEREL, RuNNE, Tweebank-NER, TweetNER7 and others are excluded in the [register](../evaluation/datasets.json).
- Not repeated without new evidence: the 12-layer encoder in the product on prose (7.2×), the 3-layer encoder beside spaCy (2.18×), the 2-layer encoder at the same data and threshold, XLM-R base (size), `en_core_web_sm`, the spaCy model on all text or for organizations, silver-trained third-party models (D-02), distillation, synthetic or template data (`QR-02`).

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

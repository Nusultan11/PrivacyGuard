# PrivacyGuard Roadmap

Type: plan. Remaining work after version 1.2.0. Completed stages are in [history/README.md](history/README.md); item 1 (verification gaps of 1.1.0) closed in 1.1.1; item 2 narrowed in 1.2.0 (model for personal names in Kazakh text, [STATE §1](STATE.md#1-functions-and-verification-status)) and after it (ML lifecycle, first transformer candidate rejected; ML architecture, [ARCHITECTURE §9](ARCHITECTURE.md#9-ml-architecture)). Item numbers are stable identifiers. Each item is one work cycle ([AGENTS.md §4–7](../AGENTS.md#4-preflight)).

| # | Item | Scope | Exit criteria |
| --- | --- | --- | --- |
| 2 | Shared name and organization recognizer (task T1, [ARCHITECTURE §9.3](ARCHITECTURE.md#93-ml-task-definitions)) | Extend the measured gain beyond Kazakh personal names to Kazakh organizations, Russian and English names and organizations, with one recognizer. Steps 2a–2e below. | [`QR-07`](QUALITY.md#qr-07-nlp-model-qualification) met on every admitted test part for a wider scope and installed verification (`QR-09`), or rejection recorded with measurements. |
| 3 | Real documents and formal identifiers | Obtain contractually de-identified real KZ/RU documents with human annotation of IIN, BIN, document numbers, phones, and accounts (stored outside repo). Verification data only: the validators stay deterministic (D-14). | Precision/recall with Wilson 95% CIs (`QR-05`); [`QR-06`](QUALITY.md#qr-06-external-profile-qualification) recorded as `PASS` or `FAIL`. |
| 4 | Format coverage | Excel formulas; PDF redaction graphics; PPTX. Deterministic extraction and writing (D-14); OCR is hypothesis H4. | Each format passes `SR-04` verification; unverifiable parts still block original-format output (`SR-05`). |
| 5 | Signed release | Signed installer (MSIX or signed PowerShell) and signature-verified updates. | Install without SmartScreen warning; reproducible build; updater rejects unsigned/altered packages. |

Opening external/cloud communication is not on the roadmap; it requires item 3 with `QR-06` = `PASS`, every condition of [`SR-09`](security-model.md#sr-09-external-communication), and a maintainer decision.

## Item 2 steps

Dependency order: 2a → (2b only if 2a fails) → 2c. Steps 2d and 2e are data acquisition, independent of 2a–2c, and widen the scope of a later 2c run. ML computation runs on Kaggle (`QR-13`); load measurements run on the reference workstation (`QR-10`).

| Step | Objective | Data | Baseline | Expected capability | Integration target | Completion criteria |
| --- | --- | --- | --- | --- | --- | --- |
| 2a | Bring the rejected MiniLM candidate (`3e5b4367`, [selection](quality/ml/selection.json)) within the time budget without retraining | Synthetic load fixture (E4, time only); parity on all development lines (Kaggle) | 1.2.0 analysis 42.8 s vs candidate 148.2 s on the Kazakh fixture (3.5×); ONNX compute dominates (Python 0.12 of 8.9 s per 4,000 cells) | Development results unchanged: Kazakh names and organizations (KazNERD `ORGANIZATION` F1 12.3 → 77.7 %), Cyrillic names | `evaluation/onnx_ner.py` adapter; profile first; exact optimizations first (per-part text cache as in `detection_ner`, length-bucketed batches, intra-op threads against the two job threads); a segment route only as a new candidate configuration (`QR-07` criterion 5) | `QR-07` criterion 4 `PASS` (≤ 2×, ≤ 250 MB, load ≤ 5 s, RSS ≤ +600 MB) with parity ≥ 99 % → 2c; otherwise the measured `FAIL` is recorded → 2b |
| 2b | A smaller encoder that keeps the development gains within the budget | Existing admitted learning parts and prepared corpora ([prepare receipt](quality/ml/prepare-receipt.json)), 10,000 samples per role | MiniLM development objective 0.780–0.789 and its 2a timing | Same scope as 2a at ≤ 2× analysis time | Base model with a redistributable licence and no NER supervision in pretraining, fine-tuned directly on admitted data (no distillation); screen, Optuna, three seeds, ONNX export with parity ([§9.5](ARCHITECTURE.md#95-development-lifecycle)) | Development gates of the [qualification plan](quality/ml/qualification-plan.json) and criterion 4 `PASS` → 2c; otherwise rejection recorded and the 2× limit stays unless the maintainer changes `QR-07` |
| 2c | Qualify and ship the selected candidate | All admitted test parts the candidate is not contaminated for, once, mixed mode | Shipped 1.2.0 and rules only on the same parts | Names and organizations in the scripts that pass; D-12 replaced or kept beside it | Presidio recognizers `ner.person.*`, `ner.organization.*` ([§9.2](ARCHITECTURE.md#92-hybrid-boundary-and-model-contract)); `onnxruntime` and `tokenizers` in the lock (D-13); `POLICY_VERSION` bump; window help, README and guides state the new scope | `QR-07` 1–5 `PASS`, `QR-14`, installed verification (`QR-09`), version bump; or rejection recorded with measurements |
| 2d | Admissible learning data where precision fails: Russian organizations, English web text | Licensed, human-annotated Russian corpus beyond FactRuEval-2016 (NEREL, RuNNE: no licence; legal NER mirror: rights unconfirmed); English web text | Register as of 2026-11-25 | A later 2b/2c run that can pass Russian organizations and English text | `evaluation/datasets.json` entry with licence evidence, roles, label mapping | Admitted entry, or exclusion recorded with the reason |
| 2e | Out-of-domain Kazakh evidence | Real Kazakh business documents (contracts, letters, forms) with human annotation, licensed or contractual, stored outside the repository, role `held_out` | Shipped 1.2.0 on the new part | First measured claim beyond KazNERD news (currently `NOT_EVALUATED`) | Register entry; `real_data.py` on Kaggle with the frozen artifact | Measured with Wilson intervals and disclosed, or the blocker recorded |

Rejected routes are not repeated without new evidence or a materially different hypothesis: third-party NER models trained on silver data (D-02); `en_core_web_sm`; the spaCy model on all text or for Kazakh organizations (precision); XLM-R base (size); the MiniLM candidate on all text (precision and time); distillation, synthetic or template augmentation (`QR-02`).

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

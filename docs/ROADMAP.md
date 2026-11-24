# PrivacyGuard Roadmap

Type: plan. Remaining work after version 1.0.0. Completed stages are in [history/README.md](history/README.md). Each item is one work cycle ([AGENTS.md §5](../AGENTS.md#5-work-cycle-and-completion-criteria)).

| # | Item | Scope | Exit criteria |
| --- | --- | --- | --- |
| 1 | Close 1.0 verification gaps | Exercise in a freshly installed program: XLSX protection, file restoration, irreversible protection, keeping non-locked items, column suggestions, history deletion. Run full suite with `PRIVACYGUARD_TEST_IMAGE` and `PRIVACYGUARD_RUNTIME`. | Every function in [STATE §1](STATE.md#1-functions-and-verification-status) is `VERIFIED` or has a recorded defect; full suite passes with 0 skips in a prepared environment. |
| 2 | Local recognizer for names and organizations | Control experiment with Presidio `SpacyNlpEngine` on manually annotated data (en: OntoNotes / `en_core_web_sm`). Prepare licensed real kk/ru corpus with human annotation and leakage-checked train/test splits; register in `evaluation/datasets.json`. | [`QR-07`](QUALITY.md#qr-07-nlp-model-or-training) met and recognizer added locally offline, or rejection recorded with measurements. |
| 3 | Real documents and formal identifiers | Obtain contractually de-identified real KZ/RU documents with human annotation of IIN, BIN, document numbers, phones, and accounts (stored outside repo). | Precision/recall with Wilson 95% CIs (`QR-05`); [`QR-06`](QUALITY.md#qr-06-external-profile-qualification) recorded as `PASS` or `FAIL`. |
| 4 | Format coverage | Local offline OCR for images/scans; Excel formulas; PDF redaction graphics; PPTX. | Each format passes `SR-04` verification; unverifiable parts still block original-format output (`SR-05`). |
| 5 | Signed release | Signed installer (MSIX or signed PowerShell) and signature-verified updates. | Install without SmartScreen warning; reproducible build; updater rejects unsigned/altered packages. |

Opening external/cloud communication is not on the roadmap; it requires item 3 with `QR-06` = `PASS`, every condition of [`SR-09`](security-model.md#sr-09-external-communication), and a maintainer decision.

# PrivacyGuard Roadmap

Type: plan. Remaining work after version 1.2.0. Completed stages are in [history/README.md](history/README.md); item 1 (verification gaps of 1.1.0) closed in 1.1.1; item 2 narrowed in 1.2.0 (model for personal names in Kazakh text, [STATE §1](STATE.md#1-functions-and-verification-status)). Item numbers are stable identifiers. Each item is one work cycle ([AGENTS.md §4–7](../AGENTS.md#4-preflight)).

| # | Item | Scope | Exit criteria |
| --- | --- | --- | --- |
| 2 | Names and organizations beyond Kazakh personal names | Kazakh personal names are done in 1.2.0 (D-12, [quality](quality/README.md#5-name-model-why-which-and-where)). Remaining: organizations (the Kazakh model part lost 5.9 points of precision on KazNERD); Russian training data beyond FactRuEval-2016 with a confirmed licence (NEREL, Collection3, BSNLP or a contractually licensed set); English web and business text; real Kazakh business documents with human annotation to measure out-of-domain quality; calibrated confidence (beam-trained model) to trade recall for precision; drop normalized duplicates of test sentences in `train_ner.py prepare` at the next retraining. | [`QR-07`](QUALITY.md#qr-07-nlp-model-or-training) met on every admitted test set for a wider scope, or rejection recorded with measurements. |
| 3 | Real documents and formal identifiers | Obtain contractually de-identified real KZ/RU documents with human annotation of IIN, BIN, document numbers, phones, and accounts (stored outside repo). | Precision/recall with Wilson 95% CIs (`QR-05`); [`QR-06`](QUALITY.md#qr-06-external-profile-qualification) recorded as `PASS` or `FAIL`. |
| 4 | Format coverage | Local offline OCR for images/scans; Excel formulas; PDF redaction graphics; PPTX. | Each format passes `SR-04` verification; unverifiable parts still block original-format output (`SR-05`). |
| 5 | Signed release | Signed installer (MSIX or signed PowerShell) and signature-verified updates. | Install without SmartScreen warning; reproducible build; updater rejects unsigned/altered packages. |

Opening external/cloud communication is not on the roadmap; it requires item 3 with `QR-06` = `PASS`, every condition of [`SR-09`](security-model.md#sr-09-external-communication), and a maintainer decision.

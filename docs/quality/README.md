# PrivacyGuard 1.0 Quality Report

Type: evidence. This report records the recognition quality and load measurements of version 1.0.0. The rules that govern it are in [QUALITY.md](../QUALITY.md). Raw results: [real-data.json](real-data.json), [load-appcontainer-csv-100k.json](load-appcontainer-csv-100k.json), [app-large-csv.json](app-large-csv.json), [app-large-csv-1.1.json](app-large-csv-1.1.json), [app-large-csv-1.1.1.json](app-large-csv-1.1.1.json). Dataset register: [evaluation/datasets.json](../../evaluation/datasets.json).

## 1. Summary

| Area | Status |
| --- | --- |
| `PERSON`, `ORGANIZATION` in free text (real data, 4 datasets) | Measured. Precision 87–100 % where predictions suffice; recall 0–21.8 %. Most names and organizations in narrative text are missed |
| Formal identifiers (`KZ_IIN`, `KZ_BIN`, `DOCUMENT_NUMBER`, `RU_SNILS`, `IBAN_CODE`, `CREDIT_CARD`) | `NOT_EVALUATED`: no admissible real dataset |
| `PHONE_NUMBER`, `EMAIL_ADDRESS`, `ADDRESS`, commercial categories | `NOT_EVALUATED`: no admissible real dataset |
| External profile threshold ([`QR-06`](../QUALITY.md#qr-06-external-profile-qualification)) | `NOT_EVALUATED`; the cloud profile stays `BLOCK` |
| NLP model ([`QR-07`](../QUALITY.md#qr-07-nlp-model-or-training)) | Needed by the measurements; not added (section 5) |
| Load, 100,000 CSV records in the AppContainer worker | 88.6 s, 0 rejected, 0 unprocessed |

## 2. Method

- Datasets: only entries of the register with `"real": true`, a licence, a pinned URL, and SHA-256. Only test splits are used. No model is trained.
- Rules were not changed while these numbers were produced.
- Match rule: *overlap* (`QR-05`). A gold mention is found when any prediction of the same category overlaps it; a prediction is correct when it overlaps any gold mention of the same category.
- Fully hidden: share of gold mentions that lie completely inside any finding, that is, actually hidden in the protected document.
- Leakage control: samples that share any 8-word shingle with repository text are excluded. Excluded: 0.
- The report contains counts only, no dataset text.
- Metadata recorded in `real-data.json`: package 1.0.0, policy `detection.v5`, rule inventory SHA-256 `3c081144ff86c033bf75a2383dadef26ddfc0dce8cd84235bf358f40c6eb5b4e`, Git commit `845d54a` with uncommitted source changes (`src_modified: true`; the changes were committed as `c910edc`), Python 3.12.3, Windows 11 build 26300.

Reproduce:

```powershell
python evaluation/real_data.py
```

The script downloads each dataset at its pinned commit, verifies SHA-256, refuses any entry without `real` and a licence, and caches files outside the repository.

## 3. Datasets

| Dataset | Language | Provenance | Licence | Role | Size |
| --- | --- | --- | --- | --- | --- |
| TAB, test | en | European Court of Human Rights judgments, manual annotation of personal identifiers | MIT | `held_out` | 127 documents, 648 thousand characters |
| Universal NER EWT, test | en | Web text: e-mails, reviews, forums | CC BY-SA 4.0 | `held_out` | 2,077 sentences |
| Universal NER PUD, test | ru | News and Wikipedia | CC BY-SA 3.0 | `held_out` | 1,000 sentences |
| KazNERD, test | kk | Kazakh television news transcripts | CC BY 4.0 | `reported_before` (external control in stage 9) | 11,307 sentences |

## 4. Results

| Dataset | Category | Gold | Predicted | Precision | Recall | F1 | Fully hidden |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| TAB | PERSON | 1,018 | 102 | 96.1 % | 9.6 % | 17.5 % | 4.7 % |
| TAB | ORGANIZATION | 1,995 | 19 | 89.5 % | 0.9 % | 1.7 % | 0.6 % |
| UNER EWT | PERSON | 449 | 30 | 86.7 % | 5.8 % | 10.9 % | 5.4 % |
| UNER EWT | ORGANIZATION | 322 | 18 | 94.4 % | 5.3 % | 10.0 % | 4.4 % |
| UNER PUD | PERSON | 414 | 1 | — (n = 1) | 0.2 % | 0.5 % | 0.2 % |
| UNER PUD | ORGANIZATION | 276 | 0 | — | 0 % | — | 0 % |
| KazNERD | PERSON | 1,332 | 290 | 100 % | 21.8 % | 35.8 % | 21.6 % |
| KazNERD | ORGANIZATION | 735 | 59 | 88.1 % | 7.1 % | 13.1 % | 7.1 % |

Almost all misses are mentions not found at all, not boundary errors: for example, 1,041 of 1,046 missed `PERSON` mentions in KazNERD and 413 of 413 in UNER PUD. False positives come only from the free-text grammars (`prose`) and are few.

Detection speed on these texts: 350–550 thousand characters per second in one thread.

## 5. Interpretation

1. The rules work on labeled fields («ФИО: …», «ИИН …») and formal identifiers. In narrative text they miss most names and organizations. This is the first measurement on independent real data. Earlier synthetic results (for example 2,304/2,304 in release 0.10.1) do not transfer to real text.
2. What is found is reliable: precision 87–100 % where predictions suffice for an estimate.
3. The product discloses this limitation. The document is always shown to the person before protection, a manual mark hides a fragment in the whole file, table columns with headers such as «ФИО», «Телефон», «ИИН» are suggested as a whole, and the README and the interface state that names in text are often missed.

### Training and model decision

The measurements show that names and organizations in free text need a statistical recognizer; rules cannot close the gap. No model was trained or added in 1.0:

- No real Kazakh or Russian personal-data corpus with a confirmed licence, suitable for training plus a separate independent test, was found. KazNERD and UNER are needed as test sets; NEREL has no licence.
- The available spaCy models for Russian and the multilingual model were trained on automatically labeled data (Nerus, WikiNER), which violates `QR-02`.
- A control experiment with `en_core_web_sm` (trained on manually annotated OntoNotes) through Presidio `SpacyNlpEngine` was prepared, but downloading the model was not permitted in the build environment. It is the first item of the [roadmap](../ROADMAP.md).

The detector is built on the Presidio `RecognizerRegistry`, so a recognizer can be added as another evidence source under the same policy and review. The acceptance condition is `QR-07`.

## 6. Not evaluated

`KZ_IIN`, `KZ_BIN`, `DOCUMENT_NUMBER`, `RU_SNILS`, `IBAN_CODE`, `CREDIT_CARD`, `PHONE_NUMBER`, `EMAIL_ADDRESS`, postal addresses, and commercial terms were not evaluated on real data. No public licensed corpus with human annotation of these values exists, and real identifiers of people cannot be published. Checksum and structure validators are covered by unit tests; these prove correctness, not quality. The real NER sets label locations, not postal addresses, so `ADDRESS` is not comparable.

## 7. Load

| Scenario | Result |
| --- | --- |
| `LocalBatch` (removed in simplification refactoring), 100,000 CSV records, AppContainer worker, profile `financial_analysis` | 88.6 s; 1,129 records/s; 0 rejected, 0 unprocessed; peak RSS of the trusted process 237 MB. [Receipt](load-appcontainer-csv-100k.json) |
| Application, one CSV of 28,000 rows × 4 columns (112,004 cells), AppContainer | Analysis 45.5 s, protection with verification 23.0 s, restoration 18.0 s; the restored file is byte-equal to the original; RSS after the run 980 MB. Time grows linearly (3,000 and 12,000 rows in the [receipt](app-large-csv.json)) |
| Same document, version 1.1.0 against the previous commit on one host | Analysis 42.4–43.0 s → 34.8–35.4 s (−17 %); protection 21.6–22.0 s and restoration 15.9–16.2 s unchanged; first preview page 469 → 312 KB; findings identical. [Receipt](app-large-csv-1.1.json) |
| Same document, version 1.1.1 against the previous commit on one host | Analysis 36.4–38.2 s → 32.7–33.1 s; protection 22.0–22.2 s → 21.9–23.1 s and restoration 16.3–16.5 s → 16.5–18.1 s (run-to-run noise); RSS 983 MB; findings byte-identical. Measured to show that the fail-closed Presidio pattern pass adds no cost. [Receipt](app-large-csv-1.1.1.json) |

Load inputs are synthetic performance fixtures generated in memory. They measure time and resources only (class E4), not recognition quality.

The first restoration implementation read the Vault projection for every label and did not finish within 12 minutes. All labels are now resolved in one transaction.

A direct comparison with stage 13 (467 s on Docker) is not valid: the isolation profile and host load differ. The runs used a shared workstation with 16 logical CPUs and 16 GB RAM.

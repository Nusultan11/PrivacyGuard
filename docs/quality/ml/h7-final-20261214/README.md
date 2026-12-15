# H7 Final Multilingual Data Maturation & Business-Domain ORGANIZATION Upgrade (`1.24.0`, `detection.v26`, 2026-12-15)

## 1. Objective & Scope

Starting from `bad4cde` (and building cleanly on `1.23.0` / `detection.v25`), this study addresses the remaining H7 multilingual data, autonomous annotation, business-domain coverage, independent confirmation, and statistical recognition gaps:

1. **Real-world business, contract, court, and Kazakh legal data acquisition** (`evaluation/h7_corpora.py`, [eda-inventories.json](eda-inventories.json)):
   - **US commercial contracts (CUAD v1, CC BY 4.0)**: 140 training contracts (1,988 segments, 135 distinct filers) + 20 strictly filer-disjoint confirmation contracts (272 segments, 20 filers).
   - **US corporate correspondence (Enron FERC / LLM-PBE, Public Domain / Apache-2.0)**: 160 corporate business emails (3,969 segments, 122 `@enron`/`@ect` senders; spam/personal/junk filtered after EDA) + 18 strictly sender-disjoint confirmation emails (444 segments, 18 senders).
   - **US court opinions (Caselaw Access Project, CC0 1.0)**: 180 case openings (1,843 segments) from 12 volumes strictly disjoint from `cap_cohort.VOLUMES`.
   - **Kazakh complete legal acts (Adilet / LegalRAG, CC BY 4.0)**: 200 stratified acts (3,098 segments) strictly disjoint from `kk-adilet-r2-20261204`, `kk-adilet-reserve-ai-20261212`, `kk-legal-ai-v1`, and `kk-legal-person-ai-v2`.

2. **Calibrated autonomous AI annotation (`ai-annotation-v3`, `evaluation/h7_annotate_v3.py`, `QR-15`)**:
   - **English schema-aligned 3-teacher ensemble** (`distilbert-ner-en`, `bert-large-ner-en`, `roberta-large-ner-en` fine-tuned on 20,000 E1 English training lines, [en-v3-fit.json](en-v3-fit.json); quorum 2/3 `PERSON`, 3/3 unanimous `ORGANIZATION`, disagreements merged into masked `uncertain` regions, never treated as negatives):
     - Calibration on `tab-echr-dev` ([en-v3-calibrate.json](en-v3-calibrate.json)): `PERSON` overlap P/R/F1 **98.72 / 96.86 / 97.78%** (exact F1 94.18%); `ORGANIZATION` overlap P/R/F1 **93.84 / 79.43 / 86.04%** (exact P 85.59%, up from 47.82% in earlier zero-shot experiments).
     - Calibration on `uner-en-ewt-dev`: `PERSON` overlap F1 **92.31%**; `ORGANIZATION` overlap P/R/F1 **81.93 / 67.33 / 73.91%**.
     - Emitted 3 E1-AI training releases ([en-v3-annotate.json](en-v3-annotate.json)): `cap-us-court-ai-v1` (180 docs, 1,176 ORG, 2,331 PER, 1,031 uncertain), `cuad-contracts-ai-v1` (140 docs, 986 ORG, 136 PER, 957 uncertain, 1,500 negative segments), `enron-business-ai-v1` (160 docs, 969 ORG, 2,142 PER, 1,121 uncertain, 2,351 negative segments).
   - **Kazakh 3-teacher ensemble** (`xlm-roberta-large-kaznerd`, `kk-bert-small-morph-bpe-kaznerd`, `kk-bert-small-unigram-kaznerd`, `unglue-v1`, 2/3 quorum + uncertain masking):
     - Calibration on `kaznerd-valid` ([kk-v3-calibrate.json](kk-v3-calibrate.json)): `PERSON` exact/overlap F1 **96.74 / 98.37%**; `ORGANIZATION` overlap P/R/F1 **90.10 / 95.74 / 92.84%**.
     - Emitted `kk-legal-complete-ai-v2` ([kk-v3-annotate.json](kk-v3-annotate.json)): 200 acts, 3,098 segments (1,292 pos / 1,806 neg), 2,204 ORG, 520 PER, 3,297 masked uncertain regions.

3. **Two new independent business-domain R2 confirmation references (`QR-03`, `QR-15`)**:
   - Annotated in two passes before any detector or model ran on them, raw-source SHA-256 verified by `annotation.py assemble-agent --raw`:
     - `cuad-contracts-r2-confirm-20261214` (20 contracts, 272 segments, 263 mentions, [cuad-confirm-assemble.json](cuad-confirm-assemble.json), **17/20** document-level independent under `contamination-scan.v3`).
     - `enron-correspondence-r2-confirm-20261214` (18 emails, 444 segments, 275 mentions, [enron-confirm-assemble.json](enron-confirm-assemble.json), **7/18** document-level independent under `contamination-scan.v3`).
   - Register-wide offline `contamination-scan.v3` ([scan-audit.json](scan-audit.json)): 947,333 learning texts across all 67 registered datasets, 0 incomplete sources. `cap-us-court-ai-v1` was conservatively quarantined from training by document-level shingle overlap with protected `cap-us-court-r2-*` boilerplate (`QR-04` preserved without bypass), while `cuad-contracts-ai-v1` (1,458 segments) and `enron-business-ai-v1` (2,121 segments) entered training cleanly.

## 2. Candidate Training & Development Selection (`QR-03`, `QR-07`)

Three `intfloat/multilingual-e5-small@6` encoders were trained locally on an NVIDIA RTX 3050 GPU with `--view unglue-v1 --uppercase-prob 0.05` and exported to `int8-embeddings-per-row-latin-cyrillic` ONNX (101.4 MiB each, all ≥ 99% token parity vs PyTorch FP32):

| Candidate | Corpus & settings | ONNX parity | Dev outcome | Final decision |
| --- | --- | ---: | --- | --- |
| `e5-small-l6-org-v5-business-20261215` (`h7-org-v4`) | `ru=28k` (`factrueval-2016` + `ru-ai-complete-v3`) + `en=48k` (E1 + `cuad-contracts-ai-v1` + `enron-business-ai-v1`) + `opennyai-legal-train` partial; `o_weight=1.15`, 3 epochs | **99.49%** (34,040/34,213) | Beat baseline on all 6 primary RU/EN dev sets (`factrueval` +13.1 pp, `tab-echr` +4.4 pp, `uner-en-ewt` +14.3 pp, `mapa-en` +24.1 pp, `fewnerd` +8.4 pp, `wnut17` +2.7 pp) at `t=0.85`; zero PERSON regression | **PRODUCTION** (`ner-org`, `t=0.85`, `1.24.0`, `detection.v26`) |
| `e5-small-kk-v2-20261215` (`h7-kk-v2`) | `kaznerd-train` + `kk-legal-ai-v1` + `kk-legal-person-ai-v2` + `kk-legal-complete-ai-v2` (`kk=50k`, repeat 3), 3 epochs | **99.16%** (33,926/34,213) | `kaznerd-valid` ORG `protected_fully` 83.5→85.1% (+1.6 pp) at `t=0.70`, but confirmation regressed `kaznerd-test` precision (89.1→84.4%) and `kk-adilet-r2` `protected_fully` (70.0→68.3%) | **REJECTED** (shipped `ner-kk` preserved) |
| `e5-small-person-v7-20261215` (`h7-person-v7`) | Trilingual `kk=24k/ru=24k/en=34k` + all new E1-AI, `o_weight=1.15`, 2 epochs (ECE 0.0075) | **99.57%** (34,065/34,213) | Lost to shipped `ner-person` (`v5c`) on 6 of 7 dev sets (never scored on test/reference) | **REJECTED** (shipped `ner-person` preserved) |

## 3. Paired Confirmation Results (`ner-org` v5 Business vs 1.22.1 & 1.23.0)

Application pipeline (`real_data.py --pipeline document --language-mode mixed --per-sample`), `ORGANIZATION` metrics ([confirm/](confirm/)):

| Cohort | Evidence | 1.22.1 (`v2`) prot / ovF1 | 1.23.0 (`v4-ow15`) prot / ovF1 | **1.24.0 (`v5-business`) prot / ovF1** | Gain vs 1.23.0 |
| --- | --- | ---: | ---: | ---: | ---: |
| `ener-sec-filings-test` (n=11,463) | E1 | 40.7 / 59.9% | 42.3 / 62.5% | **51.7 / 67.9%** | **+9.4 / +5.4 pp** |
| `mapa-en-test` (n=367, `held_out`) | E1 | 25.6 / 12.9% | 23.3 / 13.8% | **39.5 / 16.6%** | **+16.3 / +2.8 pp** |
| `uner-en-ewt-test` (n=1,879) | E1 | 43.9 / 60.4% | 43.9 / 59.5% | **53.0 / 65.6%** | **+9.0 / +6.1 pp** |
| `uner-en-pud-test` (n=998) | E1 | 38.5 / 52.4% | 38.0 / 52.9% | **48.7 / 62.0%** | **+10.7 / +9.1 pp** |
| `wikigold-en-test` (n=1,812) | E1 | 39.7 / 55.8% | 39.8 / 56.3% | **48.5 / 63.6%** | **+8.7 / +7.4 pp** |
| `crossner-politics-test` (n=636) | E1 | 58.3 / 74.1% | 58.6 / 75.3% | **69.0 / 82.1%** | **+10.5 / +6.7 pp** |
| `crossner-science-test` (n=518) | E1 | 65.6 / 78.8% | 69.8 / 81.3% | **76.5 / 83.7%** | **+6.7 / +2.5 pp** |
| `factrueval-2016` (n=95) | E1 | 54.7 / 72.9% | 68.3 / 81.2% | **69.7 / 82.2%** | **+1.4 / +1.0 pp** |
| `uner-ru-pud-test` (n=995) | E1 | 31.9 / 38.4% | 46.5 / 51.0% | **47.3 / 50.0%** | +0.7 / −1.0 pp |
| `ru-multidomain-e1ai-heldout-20261208` | E1-AI | 30.0 / 46.5% | 44.4 / 59.3% | **47.1 / 61.2%** | **+2.7 / +1.9 pp** |
| `ru-multidomain-e1ai-heldout-20261209` | E1-AI | 46.8 / 70.0% | 76.6 / 87.3% | **77.2 / 88.0%** | **+0.6 / +0.7 pp** |
| `ru-admin-reselect-20261202` (n=57) | R2 | 20.9 / 68.0% | 69.1 / 79.4% | **70.3 / 79.3%** | +1.2 / −0.1 pp |
| `cap-us-court-r2-confirm-20261214` (n=18) | R2 | 73.9 / 82.8% | 73.9 / 83.4% | **78.3 / 84.6%** | **+4.4 / +1.2 pp** |
| `cuad-contracts-r2-confirm-20261214` (n=20) | R2 | 51.8 / 65.8% | — | **63.7 / 74.2%** | +11.8 / +8.4 pp vs 1.22.1 |
| `enron-correspondence-r2-confirm-20261214` (n=11) | R2 | 43.9 / 54.6% | — | **68.3 / 57.1%** | +24.4 / +2.6 pp vs 1.22.1 |

- **Disclosed trade-offs**: `btc-twitter` (informal tweets) dropped `protected_fully` 32.0 → 25.4% vs 1.23.0; `tab-echr-test` has only 1 eligible document (`n=1`). Zero `PERSON` or Kazakh regressions across all cohorts.
- **Deterministic rules unchanged**: No brittle deterministic rules were added; gains come strictly from expanded legal/business supervision and `unglue-v1`.

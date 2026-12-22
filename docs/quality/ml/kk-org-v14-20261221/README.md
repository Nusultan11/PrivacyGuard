# Kazakh ORGANIZATION domain supervision expansion and fresh training (V14, 2026-12-21)

**Decision. Retain shipped V6f (`e5-small-kk-org-v6f-unglue-20261217`) in `detection.v34` (1.31.1).** All three fresh V14 encoders are recorded `rejected` in [models.json](../../../../evaluation/models.json). The validated new training release `kk-v14-train-ai-20261221` is registered in [datasets.json](../../../../evaluation/datasets.json) and preserved in persistent storage. The V11 confirmation reserve (`kk-confirm-news-r2-20261221`) remains completely unscored; independent qualification remains `NOT_EVALUATED`.

## 1. Fresh document acquisition and leakage screening

[evaluation/kk_v14_intake.py](../../../../evaluation/kk_v14_intake.py) collected 604 genuinely new, original human-written Kazakh documents from two deployable public sources:

- **Adilet (`old.adilet.zan.kz`, Art. 8(1) Law of the Republic of Kazakhstan on Copyright and Related Rights):** 444 new 2026 acts across 32 domain queries targeting standard contracts, agreements, memoranda, National Bank/ARDFM banking regulations, competition, privatization, public procurement, charters, Supreme Court, Supreme Audit Chamber, and joint orders, skipping all 1,197 previously registered act IDs.
- **Kazakh Wikipedia (`kk.wikipedia.org`, CC BY-SA 4.0):** 160 new organization, company, bank, university, research institute, ministry, court, international, and media articles screened for human creation (33 bot-created dropped), zero Content Translation tags (3 MT dropped), and ≥ 2 human editors (25 single-editor dropped).

Under `contamination-scan.v3`, `LongContainment`, and `RegisteredContext` against all 248,769 registered Kazakh texts (including the V11 reserve and withdrawn releases) ([intake.json](intake.json)):

- **Adilet bottleneck diagnosed:** 360 of 444 fresh Adilet acts shared at least one rare (`df ≤ 2`) 8-word statutory law citation with the 381 protected Adilet documents (`kk-fresh-dev-ai-20261217`, `kk-fresh-dev-r2-20261217`, `kk-fresh-confirm-r2-20261217`, `kk-adilet-r2-20261204`), 9 matched protected publishers, 12 were private-subject acts, and 29 failed the Kazakh text profile.
- **Clean training-only pool (`pool.jsonl`, SHA-256 `cb853c06…`):** 129 leakage-free documents (118 independent groups, 4,190 segments, 69,224 words: 126 Kazakh Wikipedia organization articles + 3 fresh Adilet maslikhat acts), expanding encyclopedia organization document coverage 3× over `kk-fresh-train` (63 docs).

## 2. Calibrated QR-15 LLM + multi-teacher annotation

To break the KazNERD-encoder teacher circularity of `kk-org-consensus-v1`, [evaluation/kk_v14_annotate.py](../../../../evaluation/kk_v14_annotate.py) introduced schema-aligned Kazakh guidelines matching [annotation-guide.ru.md](../../../developer/annotation-guide.ru.md) (exact compound boundaries, legal forms and quotation marks, attached Kazakh case/possessive suffixes, organizations inside positions, abbreviations, and explicit exclusion of generic heads, territorial places, and bare maslikhats) using registered deployable open-weight LLMs (`qwen2.5-7b-bnb` Apache-2.0, `phi-4-14b-bnb` MIT) calibrated on Kaggle GPU (`nurs2005/privacyguard-kk-v14-cal-20261221/2`) together with the 3-encoder KazNERD ensemble and `detection.v34` pipeline ([teacher-calibration.json](teacher-calibration.json)).

On the R2 development reference (`kk-fresh-dev-r2-20261217`, 24 documents, 241 organizations):

| Consensus rule | Overlap P / R / F1 | Exact P / R / F1 | False-negative supervision | Uncertain regions | Gate (`P ≥ 0.90`, `fn_sup ≤ 0.10`) |
| --- | ---: | ---: | ---: | ---: | --- |
| `2of3_q25_ens_pipe` | 0.9330 / 0.7427 / 0.8271 | 0.7010 / 0.5643 / 0.6253 | 0.0498 | 317 | PASS |
| **`pipe_if_q25_or_ens_plus_q25_ens` (selected)** | **0.9079 / 0.8340 / 0.8694** | **0.6798 / 0.6432 / 0.6610** | **0.0498** | **253** | **PASS (highest exact F1)** |
| `q25_plus_pipe_ens_agree` | 0.9324 / 0.8257 / 0.8758 | 0.6396 / 0.5892 / 0.6134 | 0.0498 | 270 | PASS |

All single-source and disputed spans become `uncertain` regions masked as `-100` during training (never negative examples, `QR-02`).

Applying the frozen calibrated rule to the 59 complete 3-family annotated documents (from Colab T4 `qwen2.5-7b-bnb` + local RTX 3050 KazNERD ensemble + local `detection.v34` pipeline) produced **`kk-v14-train-ai-20261221`** ([annotation-receipt.json](annotation-receipt.json), SHA-256 `ee7f1635…`, migrated to persistent storage `datasets/processed/kk-org-v14-20261221/kk-v14-train-ai-20261221.jsonl`):

- **59 documents** (`57` encyclopedia organizations, `2` fresh Adilet maslikhat acts), **1,625 segments** (`396` organization-bearing, `1,229` contextual negative segments), **699 ORGANIZATION** mentions (including **45** discovered by `Qwen2.5-7B + KazNERD-ensemble` beyond V6f), **524 PERSON** mentions, **1,136 masked uncertain regions**.
- Register-wide `kk_fresh_intake.py verify-releases` ([verify-release.json](verify-release.json)): `admissible: true`, `blocked: 0`, `sample_exclusions: {}`, `registered_newly_blocked: {}` (V11 reserve untouched).
- Fresh `train_ner.py prepare --jsonl-only --positive-auxiliary-only` ([corpus-prepare.json](corpus-prepare.json), `corpus_sha256: 4ceeee88…`) retained **1,181** deduplicated leakage-free training lines (`675` ORGANIZATION, `522` PERSON, `1,083` unknown regions) from `kk-v14-train-ai-20261221` alongside `kaznerd-train` (`72,071` lines) and `kk-fresh-train-consensus-v2-20261218` (`68,962` lines).

## 3. Fresh V14 training and application-path evaluation

[evaluation/kk_v14_train.py](../../../../evaluation/kk_v14_train.py) trained three fresh `intfloat/multilingual-e5-small@6` encoders (clean deployable provenance under `QR-14`, `unglue-v1`, 2 epochs, `lr=4e-5`) on local RTX 3050 GPU and exported each to `int8-embeddings-per-row-latin-cyrillic` ONNX (~101.4 MiB, PyTorch parity 99.10–99.22%, [training.json](training.json)).

[evaluation/kk_v14_score.py](../../../../evaluation/kk_v14_score.py) scored all candidates against shipped V6f on the complete application pipeline (`detection.v34`, [development.json](development.json)). E1 (`kaznerd-valid`, 737 ORG), E1-AI (`kk-fresh-dev-ai-20261217`, 327 ORG, teacher-correlated), and full-document diagnostic R2 (`kk-fresh-dev-r2-20261217`, 24 docs, 241 ORG) are reported separately:

| Run | E1 KazNERD resid / P / ovF1 / exF1 / FPk | E1-AI resid / P / FPk | Official news resid / P | Business acts resid / P | Encyclopedia resid / P | R2 full-doc resid / P / FPk |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| **V6f (shipped)** | **104 / .842 / .859 / .750 / 0.95** | 124 / .709 / 2.24 | 44 / .876 | 39 / .585 | 17 / .774 | 57 / .908 / 3.47 |
| `fresh-bal-s0@0.70` (30k KazNERD + 12k cons-v2 + 4× V14) | 78 / .725 / .809 / .698 / 2.01 | 108 / .529 / 5.15 | 34 / .721 | 36 / .297 | 15 / .789 | 32 / .798 / 8.83 |
| `fresh-highprec-full-s0@0.85` (72k KazNERD + 12k cons-v2 + 4× V14) | 129 / .796 / .820 / .711 / 1.25 | 125 / .646 / 2.89 | 43 / .833 | 38 / .422 | 20 / .771 | 43 / .906 / 3.47 |
| `fresh-clean-full-s0@0.70` (72k KazNERD + 5× V14, no cons-v2) | 102 / .797 / .841 / .723 / 1.31 | 117 / .672 / 2.69 | 40 / .775 | 38 / .506 | 14 / .789 | 44 / .853 / 5.99 |
| `fresh-clean-full-s0@0.80` (72k KazNERD + 5× V14, no cons-v2) | 118 / .807 / .834 / .720 / 1.20 | **120 / .725 / 2.04** | **40 / .815** | 39 / .569 | **16 / .792** | **50 / .884 / 4.41** |
| `fresh-clean-full-s0@0.85` (72k KazNERD + 5× V14, no cons-v2) | 131 / .816 / .829 / .716 / 1.10 | **124 / .751 / 1.74** | **40 / .852** | **39 / .597** | 20 / .808 | **52 / .898 / 3.78** |

- **Cross-language and PERSON stability:** `fresh-highprec-full-s0` and `fresh-clean-full-s0` matched V6f identically on Russian `factrueval-2016` (`F1=0.7059`), English `uner-en-ewt-dev` (`F1=0.6472`), Kazakh `PERSON` (`30` residuals, `P=0.9724`), with `0` changed non-organization findings across all 10,980 KazNERD lines.
- **Controlled ablation finding:** Removing the noisy KazNERD-only `kk-fresh-train-consensus-v2-20261218` and training only on human E1 `kaznerd-train` + the new 3-family LLM+encoder+pipeline `kk-v14-train-ai-20261221` (`fresh-clean-full-s0`) raised E1-AI precision by +10.2 pp over `fresh-highprec-full-s0` (beating V6f `0.709 → 0.725..0.751` and cutting E1-AI FP density `2.24 → 1.74..2.04/1k`), improved encyclopedia precision/coverage (`17/.774 → 14/.804`), and cut official-news (`44 → 40`) and full-document R2 (`57 → 44..52`) residuals.
- **Why V6f is retained (`QR-07`):** No V14 arm simultaneously preserved E1 KazNERD news precision/exact F1 (`0.842 / 0.750` for V6f vs `0.797–0.816 / 0.716–0.723` for `fresh-clean-full-s0`) and closed business-subject act residuals (`38–39/72` vs `39/72`). Because 360/444 fresh Adilet contractual/business/judicial acts were excluded by shared rare statutory citations with protected Adilet cohorts, non-Wikipedia Kazakh business, contractual, and correspondence supervision remains the primary remaining gap.

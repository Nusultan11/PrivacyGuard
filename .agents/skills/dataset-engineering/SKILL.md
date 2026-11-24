---
name: dataset-engineering
description: Discover, admit, acquire, convert, split, register, and store datasets for PrivacyGuard recognition training or evaluation. Use when searching for corpora, checking licence and provenance, editing evaluation/datasets.json or dataset parsers in evaluation/real_data.py, creating train/development/test partitions, or checking cross-split leakage and dataset storage.
---

# Dataset Engineering

## Activate when

- Any task adds, changes, splits, converts, or stores a dataset. Annotation audit: `data-quality-engineering`.

## Procedure

1. Search public catalogues: Hugging Face (MCP, public names only), ACL Anthology, LDC, ELRA, dataset papers. Never send project data.
2. Admit under `QR-01`: natural text written outside the project; human annotation with published guidelines and agreement; licence permitting the intended use, including shipping weights trained on it (check NC, ND, SA terms); pinned commit URL; SHA-256. Any failure: add to `excluded` with the reason.
3. Reject synthetic, template, LLM-generated, machine-translated, auto-labeled (silver), or model-corrected annotations (`QR-02`). Admit a mixed corpus only if the human-annotated part is separable by metadata.
4. Assign roles before seeing results (`QR-03`). Never move a reported test set into training.
5. Keep official splits. Otherwise split deterministically by document hash, grouped by document and source; sentences of one document never cross partitions.
6. Exclude and count leakage: 8-word shingles against test splits and repository text, plus exact and normalized duplicates across partitions (`QR-03`, `QR-04`).
7. Convert to text plus character spans on the original string. Reuse `real_data.py` parsers and `_align`. Count and drop spans that do not align; never guess.
8. Map source labels to project categories explicitly. Unmapped labels are ignored or used only as a contrast class, documented.
9. Store caches outside the repository through `privacyguard.storage` (`SR-15`). The repository holds aggregate counts only.

## Critical failure modes

- Random sentence-level split of a document corpus.
- Translations or reposts of one text in different partitions.
- Licence forbids redistribution of derived weights.
- User documents, Vault data, or extracted values used as data.

## Done when

Register entry complete, parser covered by a functional test (E2), leakage counts recorded, exclusions justified.

Sources: Gebru et al., *Datasheets for Datasets*, CACM 2021; Søgaard et al., EACL 2021; Kapoor & Narayanan 2023.

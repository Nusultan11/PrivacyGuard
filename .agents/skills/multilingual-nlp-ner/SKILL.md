---
name: multilingual-nlp-ner
description: Design or change statistical name and organization recognition for Kazakh, Russian, English, and mixed text inside PrivacyGuard's Presidio pipeline. Use when working on tokenization, subword or span alignment, character offsets, inflection, scripts and transliteration, language routing, long-text windowing, overlap resolution, or the hybrid split between models, rules, and validators.
---

# Multilingual NLP and NER

## Activate when

- A task changes how names or organizations are recognized, routed by language, or mapped to offsets.

## Rules

1. Integrate as an `EntityRecognizer` in `RecognizerRegistry` (D-09, [ARCHITECTURE.md §5](../../../docs/ARCHITECTURE.md#5-detection-and-presidio-integration)). No parallel detection system.
2. Split work: validators own formal identifiers; context rules own labeled fields; the model proposes `PERSON` and `ORGANIZATION` only. Model findings stay unconfirmed (`PR-03`).
3. Map model labels to project categories explicitly. Policy decides the action, not the model.
4. Inflection: Kazakh suffixes and Russian case endings belong to the protected word. The span covers the whole token so no readable stem or tail remains.
5. Scripts: handle Kazakh Cyrillic letters (`ә ғ қ ң ө ұ ү һ і`), Kazakh Latin, transliterated names, and code-switching within one sentence.
6. A language gate on a model is a recall limitation. Rules still run on every segment; disclose the gate.
7. Offsets: align labels to the first subword (others ignored) or use character alignment. Map predictions to the original string and verify `text[start:end]`. Trim no-break and zero-width characters.
8. Long text: window with overlap at least the longest expected mention; merge by union. Never truncate silently.
9. Overlaps: union merge (`PR-05`). Never drop a contained span before policy.

## Generalization checks

- Report recall separately for seen and unseen mentions (surface form absent from training data).
- No gazetteers of benchmark names, no rules keyed to test layouts or templates.

## Critical failure modes

- Tokenizer offsets measured on normalized text.
- Model loaded through a call that can download (`SpacyNlpEngine.load()`, hub IDs).
- One language's result reported as multilingual.

## Done when

Offset round trip, overlap, inflection, mixed-script, long-text, and failure paths have functional tests; quality is measured by `ml-evaluation-error-analysis`.

Sources: Presidio NLP engine docs (`NerModelConfiguration`, `TransformersNlpEngine` alignment and stride); Augenstein et al., CSL 2017; Yeshpanov et al., LREC 2022; Conneau et al., ACL 2020; Mayhew et al., NAACL 2024 (UNER).

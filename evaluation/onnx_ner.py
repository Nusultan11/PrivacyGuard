"""Re-export of the ONNX token-classification model and BIO decoder for evaluation tools.

Production implementation lives in `privacyguard.detection_ner` (qualified under QR-07 in 1.5.0).
This module preserves the `evaluation/onnx_ner.py` import surface for training, export, parity,
load, and evaluation scripts.
"""

from privacyguard.detection_ner import (
    BATCH,
    CANDIDATE_SCOPES,
    KAZAKH_LETTERS,
    LABELS,
    MAX_TOKENS,
    PADDING,
    PREFETCH_TEXTS,
    SPINNING,
    STRIDE,
    THREADS,
    WORKERS,
    NerModel,
    NerModelError,
    OnnxNerModel,
    RoutedNerModel,
    _Entity,
    _batches,
    _scope_matches,
    _word_char,
    decode_window,
    merge_spans,
    model_digest,
)

__all__ = [
    "BATCH",
    "CANDIDATE_SCOPES",
    "KAZAKH_LETTERS",
    "LABELS",
    "MAX_TOKENS",
    "PADDING",
    "PREFETCH_TEXTS",
    "SPINNING",
    "STRIDE",
    "THREADS",
    "WORKERS",
    "NerModel",
    "NerModelError",
    "OnnxNerModel",
    "RoutedNerModel",
    "_Entity",
    "_batches",
    "_scope_matches",
    "_word_char",
    "decode_window",
    "merge_spans",
    "model_digest",
    "add_kazakh_person_model",
]


def add_kazakh_person_model(candidate):
    """Keep installed load tests independent of research-only storage modules."""
    from privacyguard.detection_ner import packaged_model

    if candidate.entities != frozenset({"PERSON"}) or candidate.scope != "kazakh":
        raise SystemExit("The additive route requires a Kazakh PERSON-only encoder")
    person, organization = packaged_model()
    if any(model.sha256 == candidate.sha256 for model in person._models):
        raise SystemExit("The candidate is already packaged. Use the frozen baseline.")
    return RoutedNerModel("PERSON", (*person._models, candidate)), organization

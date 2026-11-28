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
]

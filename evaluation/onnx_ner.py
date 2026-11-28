"""Transformer name/organization candidate run by ONNX Runtime behind Presidio (QR-07 candidate).

A token-classification encoder fine-tuned by train_transformer.py and exported to ONNX.
Inference needs only `onnxruntime`, `tokenizers` and numpy: no PyTorch, no download. The
candidate offers the interface of `privacyguard.detection_ner.NerModel` (`entities`, `sha256`,
`applies_to`, `prefetch`, `release`, `artifacts`), so Presidio's `SpacyRecognizer` maps its
entities exactly like the shipped spaCy model. The decoding functions are shared with
training, so training and inference decode identically. No transformer candidate has passed
QR-07, so this adapter stays outside the product (docs/quality/README.md section 5).
"""

import json
import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from presidio_analyzer.nlp_engine import NlpArtifacts

from privacyguard.detection_ner import KAZAKH_LETTERS, NerModel, NerModelError, model_digest

LABELS = ("O", "B-PERSON", "I-PERSON", "B-ORGANIZATION", "I-ORGANIZATION", "B-LOCATION", "I-LOCATION")
CANDIDATE_SCOPES = ("kazakh", "cyrillic", "cyrillic_non_kazakh", "latin", "non_kazakh", "all")
MAX_TOKENS = 256  # window length including special tokens (data audit: 99 % of lines fit)
STRIDE = 32       # tokens shared by consecutive windows of a long line
BATCH = 32
# Largest share of padded positions in one batch (see `_batches`).
PADDING = 0.1
# Texts per background inference step of `prefetch`: small, so the first segments of a document
# part get their results while the rules still scan; batch composition does not change results.
PREFETCH_TEXTS = 16
# Intra-op threads: on the 8-core reference workstation 4 threads take 8.1 s per 4,000 fixture
# cells, 2 threads 10.2 s, 8 threads 7.7-8.0 s (load receipt), so more threads buy almost nothing.
THREADS = 4
SPINNING = False


def _word_char(char: str) -> bool:
    return char.isalnum() or unicodedata.category(char) == "Mn"


def decode_window(text: str, offsets, probabilities) -> list[tuple[int, int, str, float]]:
    """BIO decoding of one window: (start, end, category, confidence) on the original text.

    An I tag continues only an open mention of the same category; a mention covers whole
    words (an inflected name is hidden entirely); confidence is the mean probability of the
    chosen tags; blank characters are trimmed."""
    spans, current = [], None
    for (start, end), row in zip(offsets, probabilities):
        if start == end:
            continue
        index = int(row.argmax())
        tag = LABELS[index]
        if tag == "O":
            if current:
                spans.append(current)
            current = None
            continue
        category = tag[2:]
        if tag.startswith("B-") or current is None or current[2] != category:
            if current:
                spans.append(current)
            current = [start, end, category, [float(row[index])]]
        else:
            current[1] = end
            current[3].append(float(row[index]))
    if current:
        spans.append(current)
    result = []
    for start, end, category, scores in spans:
        while start > 0 and _word_char(text[start - 1]) and _word_char(text[start]):
            start -= 1
        while end < len(text) and _word_char(text[end]) and _word_char(text[end - 1]):
            end += 1
        while start < end and (text[start].isspace() or unicodedata.category(text[start]) == "Cf"):
            start += 1
        while end > start and (text[end - 1].isspace() or unicodedata.category(text[end - 1]) == "Cf"):
            end -= 1
        if start < end and any(char.isalpha() for char in text[start:end]):
            result.append((start, end, category, sum(scores) / len(scores)))
    return result


def merge_spans(spans) -> list[tuple[int, int, str, float]]:
    """Union of overlapping same-category mentions from overlapping windows (highest confidence kept)."""
    merged: list[list] = []
    for start, end, category, score in sorted(spans):
        for item in merged:
            if item[2] == category and start < item[1] and item[0] < end:
                item[0], item[1], item[3] = min(item[0], start), max(item[1], end), max(item[3], score)
                break
        else:
            merged.append([start, end, category, score])
    return [tuple(item) for item in sorted(merged)]


def _batches(windows):
    """Consecutive windows (sorted by length) in batches of at most `BATCH`, closed before padding
    would exceed `PADDING` of the batch: mixed-length prose then costs what sorted text costs.
    Padding is masked, so batch composition never changes a result (QR-07 criterion 5)."""
    batch, tokens = [], 0
    for window in windows:
        length = len(window[3].ids)
        if batch and (len(batch) == BATCH or (len(batch) + 1) * length - tokens - length > PADDING * (len(batch) + 1) * length):
            yield batch
            batch, tokens = [], 0
        batch.append(window)
        tokens += length
    if batch:
        yield batch


class _Entity:
    """The fields of a spaCy entity that Presidio's SpacyRecognizer reads."""

    __slots__ = ("label_", "start_char", "end_char")

    def __init__(self, label: str, start: int, end: int) -> None:
        self.label_, self.start_char, self.end_char = label, start, end


def _scope_matches(scope: str, text: str) -> bool:
    """Deterministic script scope for routing."""
    if scope == "kazakh":
        return not KAZAKH_LETTERS.isdisjoint(text)
    if scope == "cyrillic":
        return any(0x400 <= ord(char) <= 0x4FF for char in text)
    if scope == "cyrillic_non_kazakh":
        return KAZAKH_LETTERS.isdisjoint(text) and any(0x400 <= ord(char) <= 0x4FF for char in text)
    if scope == "latin":
        return not any(0x400 <= ord(char) <= 0x4FF for char in text) and any(
            "A" <= char <= "Z" or "a" <= char <= "z" for char in text
        )
    if scope == "non_kazakh":
        return KAZAKH_LETTERS.isdisjoint(text) and any(char.isalpha() for char in text)
    return any(char.isalpha() for char in text)


class OnnxNerModel(NerModel):
    """A verified ONNX token-classification model with the NerModel interface. It subclasses
    `NerModel` (the detector accepts only that type) but replaces its spaCy loading entirely.

    `labels` maps model categories to PrivacyGuard categories (others are ignored), `scope`
    limits the texts it reads (`applies_to`) globally or per model label, `threshold` drops
    mentions with a lower mean tag probability. The directory is verified by SHA-256 before
    anything in it is read; any failure to verify or load raises `NerModelError`, so analysis
    stops (SR-12)."""

    require_upper = False

    def __init__(self, directory: Path, sha256: str, *, labels: dict[str, str],
                 scope: str | dict[str, str] = "all",
                 threshold: float | dict[str, float] | None = None, threads: int = THREADS) -> None:
        directory = Path(directory)
        if (not labels or not set(labels) <= {"PERSON", "ORGANIZATION", "LOCATION"}
                or type(threads) is not int or not 1 <= threads <= 16):
            raise NerModelError("NER_MODEL_INVALID")
        if isinstance(scope, dict):
            if not set(scope) <= set(labels) or not all(v in CANDIDATE_SCOPES for v in scope.values()):
                raise NerModelError("NER_MODEL_INVALID")
            label_scopes = {k: scope.get(k, "all") for k in labels}
            scope_repr = ",".join(f"{k}:{v}" for k, v in sorted(label_scopes.items()))
        elif isinstance(scope, str) and scope in CANDIDATE_SCOPES:
            label_scopes = {k: scope for k in labels}
            scope_repr = scope
        else:
            raise NerModelError("NER_MODEL_INVALID")
        if isinstance(threshold, dict):
            if not set(threshold) <= set(labels) or not all(
                isinstance(v, (int, float)) and 0.0 <= float(v) <= 1.0 for v in threshold.values()
            ):
                raise NerModelError("NER_MODEL_INVALID")
            thresholds = {k: float(threshold.get(k, 0.0)) for k in labels}
        elif threshold is None:
            thresholds = {k: 0.0 for k in labels}
        elif isinstance(threshold, (int, float)) and 0.0 <= float(threshold) <= 1.0:
            thresholds = {k: float(threshold) for k in labels}
        else:
            raise NerModelError("NER_MODEL_INVALID")
        try:
            actual = model_digest(directory)
        except OSError:
            raise NerModelError("NER_MODEL_MISSING") from None
        if actual != sha256:
            raise NerModelError("NER_MODEL_INTEGRITY")
        try:
            import numpy
            import onnxruntime
            from tokenizers import Tokenizer

            config = json.loads((directory / "labels.json").read_text(encoding="utf-8"))
            tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
            tokenizer.no_padding()
            tokenizer.enable_truncation(MAX_TOKENS, stride=STRIDE)
            options = onnxruntime.SessionOptions()
            options.intra_op_num_threads, options.inter_op_num_threads = threads, 1
            # Idle pool threads sleep instead of spinning: the rules thread keeps its core and the
            # processor's power budget (results are unchanged; scheduling only).
            options.add_session_config_entry("session.intra_op.allow_spinning", "1" if SPINNING else "0")
            session = onnxruntime.InferenceSession(str(directory / "model.onnx"), options,
                                                   providers=["CPUExecutionProvider"])
            inputs = {item.name for item in session.get_inputs()}
            pad = config["pad_token_id"]
            valid = (tuple(config["labels"]) == LABELS and type(pad) is int
                     and {"input_ids", "attention_mask"} <= inputs
                     and [item.name for item in session.get_outputs()] == ["logits"])
        except Exception:
            valid = False
        if not valid:
            raise NerModelError("NER_MODEL_INVALID")
        self.sha256, self.scope, self.entities = actual, scope_repr, frozenset(labels.values())
        self._labels, self._label_scopes, self._thresholds = dict(labels), label_scopes, thresholds
        self._active_scopes = tuple(dict.fromkeys(label_scopes.values()))
        self._threshold = thresholds
        self._kazakh, self._numpy, self._artifacts = KAZAKH_LETTERS, numpy, NlpArtifacts
        self._tokenizer, self._session, self._inputs, self._pad = tokenizer, session, inputs, pad
        self._lock = threading.Lock()
        self._local = threading.local()
        # One background thread runs ONNX Runtime (which releases the GIL) while the calling
        # thread runs the rules on the same document part (`prefetch`).
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="privacyguard-ner")

    def applies_to(self, text: str) -> bool:
        """Deterministic script scope for routing."""
        scopes = getattr(self, "_active_scopes", None)
        if scopes is None:
            return _scope_matches(self.scope, text)
        return any(_scope_matches(scope, text) for scope in scopes)

    def predict(self, texts: list[str]) -> list[list[tuple[int, int, str, float]]]:
        """Mentions of every text: windows of each line, batched by length, merged per text."""
        np = self._numpy
        windows = []  # (text index, line offset, encoding)
        for index, text in enumerate(texts):
            offset = 0
            for line in text.split("\n"):
                if line.strip():
                    encoding = self._tokenizer.encode(line)
                    for part in [encoding, *encoding.overflowing]:
                        windows.append((index, offset, line, part))
                offset += len(line) + 1
        found: list[list] = [[] for _ in texts]
        order = sorted(range(len(windows)), key=lambda i: len(windows[i][3].ids))
        for chunk in _batches([windows[i] for i in order]):
            width = max(len(item[3].ids) for item in chunk)
            ids = np.full((len(chunk), width), self._pad, dtype=np.int64)
            mask = np.zeros((len(chunk), width), dtype=np.int64)
            for row, (_, _, _, encoding) in enumerate(chunk):
                ids[row, :len(encoding.ids)] = encoding.ids
                mask[row, :len(encoding.ids)] = 1
            feed = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self._inputs:
                feed["token_type_ids"] = np.zeros_like(ids)
            with self._lock:
                logits = self._session.run(["logits"], {k: v for k, v in feed.items() if k in self._inputs})[0]
            logits = logits - logits.max(axis=-1, keepdims=True)
            probabilities = np.exp(logits)
            probabilities /= probabilities.sum(axis=-1, keepdims=True)
            for row, (index, offset, line, encoding) in enumerate(chunk):
                count = len(encoding.ids)
                offsets = [(a, b) if special == 0 else (0, 0) for (a, b), special
                           in zip(encoding.offsets, encoding.special_tokens_mask)]
                for start, end, category, score in decode_window(line, offsets, probabilities[row, :count]):
                    found[index].append((start + offset, end + offset, category, score))
        return [merge_spans(spans) for spans in found]

    def _make(self, mentions, text: str | None = None) -> object:
        label_scopes = getattr(self, "_label_scopes", None)
        kept = [
            (s, e, self._labels[c], score)
            for s, e, c, score in mentions
            if c in self._labels
            and (label_scopes is None or text is None or _scope_matches(label_scopes[c], text))
            and score >= (self._threshold.get(c, 0.0) if isinstance(self._threshold, dict) else self._threshold)
        ]
        return self._artifacts(entities=[_Entity(label, s, e) for s, e, label, _ in kept], tokens=None,
                               tokens_indices=[], lemmas=[], nlp_engine=None, language="xx",
                               scores=[score for *_, score in kept])

    def prefetch(self, texts) -> None:
        """Start inference for the in-scope texts of the next document part in the background.

        Texts are predicted in document order, `PREFETCH_TEXTS` at a time, by the same `predict`
        as a single text, so the results are the same as without prefetching; `artifacts` waits
        for the step that holds its text. A failed step falls back to `predict` on that text,
        so any error still blocks the segment."""
        self.release()
        pending = [text for text in dict.fromkeys(texts) if self.applies_to(text)]
        steps = {}
        for begin in range(0, len(pending), PREFETCH_TEXTS):
            chunk = pending[begin:begin + PREFETCH_TEXTS]
            future = self._executor.submit(self.predict, chunk)
            steps.update((text, (future, position)) for position, text in enumerate(chunk))
        self._local.steps = steps

    def release(self) -> None:
        steps = getattr(self._local, "steps", None)
        self._local.steps = {}
        for future, _ in (steps or {}).values():
            future.cancel()

    def artifacts(self, text: str):
        step = (getattr(self._local, "steps", None) or {}).get(text)
        if step is not None:
            future, position = step
            try:
                return self._make(future.result()[position], text)
            except Exception:
                pass
        return self._make(self.predict([text])[0], text)


class RoutedNerModel(NerModel):
    """Compose disjoint-scope models for one category (e.g. Kazakh spaCy + non-Kazakh ONNX)."""

    require_upper = False

    def __init__(self, category: str, models: tuple[NerModel, ...]) -> None:
        if not models or not all(isinstance(m, NerModel) and category in m.entities for m in models):
            raise NerModelError("NER_MODEL_INVALID")
        self._models = models
        self.entities = frozenset({category})
        self.scope = "+".join(m.scope for m in models)
        self.sha256 = "+".join(m.sha256 for m in models)

    def applies_to(self, text: str) -> bool:
        return any(m.applies_to(text) for m in self._models)

    def prefetch(self, texts) -> None:
        items = list(dict.fromkeys(texts))
        for model in self._models:
            model.prefetch(items)

    def release(self) -> None:
        for model in self._models:
            model.release()

    def artifacts(self, text: str):
        for model in self._models:
            if model.applies_to(text):
                return model.artifacts(text)
        return NlpArtifacts(entities=[], tokens=None, tokens_indices=[], lemmas=[], nlp_engine=None, language="xx")

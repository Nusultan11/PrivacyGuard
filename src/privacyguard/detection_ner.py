"""Local statistical recognizer for personal names in Kazakh text (QR-07, D-12).

The model is a small spaCy pipeline trained only on admitted real, human-annotated
training splits (evaluation/train_ner.py). Presidio runs it: `SpacyNlpEngine` turns the
text into `NlpArtifacts` and `SpacyRecognizer` maps the model entities to Presidio
results. The model is part of the package, is verified by SHA-256 before it is loaded,
and is never downloaded: a missing or altered model stops detection (SR-12).
"""

import hashlib
import json
import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from presidio_analyzer import EntityRecognizer, RecognizerResult
from presidio_analyzer.nlp_engine import NerModelConfiguration, NlpArtifacts, SpacyNlpEngine
from presidio_analyzer.predefined_recognizers import SpacyRecognizer

from .detection_rules import LANGUAGES, Rule
from .detection_text import DetectionText
from .validation import Validation


MODEL_DIR = Path(__file__).resolve().parent / "models" / "ner"
# model_digest(MODEL_DIR); written by `evaluation/train_ner.py package`.
MODEL_SHA256 = "1c8d71e582555739499f46c85c9854c453271c42d7bca513b30cbae2c244bb07"
# The model also predicts ORGANIZATION and LOCATION (contrast classes). Only PERSON met QR-07 on
# every admitted test set; the organization part lowered KazNERD precision by 5.9 points and is ignored.
MODEL_LABELS = {"PERSON": "PERSON"}
# Presidio's default confidence for spaCy entities; the model gives no per-entity score.
NER_SCORE = 0.85
# Scopes: "kazakh" runs the model only on text with a Kazakh-specific letter; "all" on any text.
SCOPES = ("kazakh", "all")
MODEL_SCOPE = "kazakh"
KAZAKH_LETTERS = frozenset("әғқңөұүһіӘҒҚҢӨҰҮҺІ")
# Recognizers a model can feed; a Detector registers those whose category the model maps.
NER_RULES = (
    Rule("ner.person.v1", "PERSON", "(?!)", NER_SCORE),
    Rule("ner.organization.v1", "ORGANIZATION", "(?!)", NER_SCORE),
)


class NerModelError(RuntimeError):
    """The model is missing, altered, or cannot be loaded. Carries no input text."""


def model_digest(directory: Path) -> str:
    """One SHA-256 over the relative path and SHA-256 of every file of a model directory."""
    digest = hashlib.sha256()
    files = sorted((path for path in Path(directory).rglob("*") if path.is_file()),
                   key=lambda path: path.relative_to(directory).as_posix())
    if not files:
        raise NerModelError("NER_MODEL_MISSING")
    for path in files:
        relative = path.relative_to(directory).as_posix()
        digest.update(f"{relative}\0{hashlib.sha256(path.read_bytes()).hexdigest()}\n".encode())
    return digest.hexdigest()


class NerModel:
    """A verified spaCy pipeline behind Presidio's `SpacyNlpEngine`.

    `labels` maps model labels to PrivacyGuard categories; every other model label is
    ignored, and a recognizer is registered for each mapped category. One model serves all language modes, so mixed-language text is read once.
    `scope` limits the texts the model reads (see `applies_to`); `require_upper` drops
    entities without an uppercase letter.
    """

    def __init__(self, directory: Path, sha256: str, *, labels: dict[str, str] = MODEL_LABELS,
                 scope: str = MODEL_SCOPE, require_upper: bool = False) -> None:
        directory = Path(directory)
        if scope not in SCOPES or type(require_upper) is not bool:
            raise NerModelError("NER_MODEL_INVALID")
        self.scope = scope
        self.require_upper = require_upper
        try:
            actual = model_digest(directory)
        except OSError:
            raise NerModelError("NER_MODEL_MISSING") from None
        if actual != sha256:
            raise NerModelError("NER_MODEL_INTEGRITY")
        self.sha256 = actual
        try:
            import spacy

            # Loading from a verified directory never downloads; SpacyNlpEngine.load() would
            # try to download a model whose directory disappeared, so it is not called.
            nlp = spacy.load(directory, exclude=["parser", "tagger", "attribute_ruler", "lemmatizer", "senter",
                                                 "morphologizer", "entity_ruler", "textcat"])
            model_labels = set(nlp.get_pipe("ner").labels)
        except Exception:
            nlp = None
        if nlp is None or not set(labels) <= model_labels:
            raise NerModelError("NER_MODEL_INVALID")
        configuration = NerModelConfiguration(
            model_to_presidio_entity_mapping=dict(labels),
            labels_to_ignore=sorted(model_labels - set(labels)),
            default_score=NER_SCORE,
        )
        self._engine = SpacyNlpEngine(
            models=[{"lang_code": language, "model_name": str(directory)} for language in LANGUAGES],
            ner_model_configuration=configuration,
        )
        self._engine.nlp = {language: nlp for language in LANGUAGES}
        self.entities = frozenset(labels.values())
        self._lock = threading.Lock()
        self._last: tuple[str, NlpArtifacts] | None = None
        # Artifacts prepared in batches for the document a thread is analyzing (`prefetch`).
        self._local = threading.local()

    def applies_to(self, text: str) -> bool:
        """Whether the model reads this text: it must contain a letter, and for the Kazakh scope
        a Kazakh-specific letter (the only language where QR-07 evidence supports the model)."""
        if self.scope == "kazakh":
            return not KAZAKH_LETTERS.isdisjoint(text)
        return any(char.isalpha() for char in text)

    def prefetch(self, texts) -> None:
        """Process the in-scope texts of the next document part as one spaCy batch.

        Batched and single processing give identical entities (checked on 19,252 texts);
        batching is about five times faster for short table cells. The cache belongs to the
        calling thread and holds only this part. A failure leaves the cache empty, so every
        segment is processed on its own and any error still blocks it.
        """
        self._local.cache = {}
        pending = [text for text in dict.fromkeys(texts) if self.applies_to(text)]
        if not pending:
            return
        cache = {}
        try:
            with self._lock:
                for text, artifacts in self._engine.process_batch(pending, LANGUAGES[0], batch_size=256):
                    cache[text] = artifacts
        except Exception:
            return
        if len(cache) == len(pending):
            self._local.cache = cache

    def release(self) -> None:
        self._local.cache = {}

    def artifacts(self, text: str) -> NlpArtifacts:
        """Run the pipeline once per text; the recognizers for each category share the result."""
        prepared = getattr(self._local, "cache", None)
        if prepared and text in prepared:
            return prepared[text]
        with self._lock:
            if self._last is not None and self._last[0] == text:
                return self._last[1]
            artifacts = self._engine.process_text(text, LANGUAGES[0])
            self._last = (text, artifacts)
            return artifacts


# Transformer recognizer (task T1, ARCHITECTURE section 9.3) ---------------------------------
#
# A token-classification encoder fine-tuned by evaluation/train_transformer.py and exported to
# ONNX. Inference needs only `onnxruntime`, `tokenizers` and numpy: no PyTorch, no download. The
# decoding functions are shared with training, so training and inference decode identically.

LABELS = ("O", "B-PERSON", "I-PERSON", "B-ORGANIZATION", "I-ORGANIZATION", "B-LOCATION", "I-LOCATION")
CANDIDATE_SCOPES = ("kazakh", "cyrillic", "all")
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
        if start < end:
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


class OnnxNerModel(NerModel):
    """A verified ONNX token-classification model with the NerModel interface. It subclasses
    `NerModel` (the detector accepts only that type) but replaces its spaCy loading entirely.

    `labels` maps model categories to PrivacyGuard categories (others are ignored), `scope`
    limits the texts it reads (`applies_to`), `threshold` drops mentions with a lower mean tag
    probability. The directory is verified by SHA-256 before anything in it is read; any
    failure to verify or load raises `NerModelError`, so analysis stops (SR-12)."""

    require_upper = False

    def __init__(self, directory: Path, sha256: str, *, labels: dict[str, str], scope: str = "all",
                 threshold: float | None = None, threads: int = THREADS) -> None:
        directory = Path(directory)
        if (scope not in CANDIDATE_SCOPES or not labels or not set(labels) <= {"PERSON", "ORGANIZATION", "LOCATION"}
                or type(threads) is not int or not 1 <= threads <= 16):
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
        self.sha256, self.scope, self.entities = actual, scope, frozenset(labels.values())
        self._labels, self._threshold = dict(labels), threshold if threshold is not None else 0.0
        self._kazakh, self._numpy, self._artifacts = KAZAKH_LETTERS, numpy, NlpArtifacts
        self._tokenizer, self._session, self._inputs, self._pad = tokenizer, session, inputs, pad
        self._lock = threading.Lock()
        self._local = threading.local()
        # One background thread runs ONNX Runtime (which releases the GIL) while the calling
        # thread runs the rules on the same document part (`prefetch`).
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="privacyguard-ner")

    def applies_to(self, text: str) -> bool:
        """kazakh: a Kazakh-specific letter; cyrillic: any Cyrillic letter (Kazakh and Russian
        text); all: any letter."""
        if self.scope == "kazakh":
            return not self._kazakh.isdisjoint(text)
        if self.scope == "cyrillic":
            return any(0x400 <= ord(char) <= 0x4FF for char in text)  # Unicode Cyrillic block
        return any(char.isalpha() for char in text)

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

    def _make(self, mentions) -> object:
        kept = [(s, e, self._labels[c], score) for s, e, c, score in mentions
                if c in self._labels and score >= self._threshold]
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
                return self._make(future.result()[position])
            except Exception:
                pass
        return self._make(self.predict([text])[0])


_PACKAGED: NerModel | None = None
_PACKAGED_LOCK = threading.Lock()


def packaged_model() -> NerModel:
    """The model shipped with PrivacyGuard, verified and loaded once per process."""
    global _PACKAGED
    with _PACKAGED_LOCK:
        if _PACKAGED is None:
            _PACKAGED = NerModel(MODEL_DIR, MODEL_SHA256)
        return _PACKAGED


def _blank(char: str) -> bool:
    return char.isspace() or unicodedata.category(char) == "Cf"


class NerRecognizer(EntityRecognizer):
    """Presidio `SpacyRecognizer` for one category, reading the shared model artifacts."""

    def __init__(self, rule: Rule, language: str, model: NerModel) -> None:
        self.rule = rule
        self._model = model
        self._spacy = SpacyRecognizer(supported_language=language, supported_entities=[rule.entity_type],
                                      ner_strength=rule.score, name=rule.rule_id)
        super().__init__(supported_entities=[rule.entity_type], supported_language=language, name=rule.rule_id)

    def load(self) -> None:
        """The model is loaded and verified by `NerModel`."""

    def applies_to(self, text: str) -> bool:
        return self._model.applies_to(text)

    def analyze(
        self, text: str, entities: list[str], nlp_artifacts: NlpArtifacts | None = None
    ) -> list[RecognizerResult]:
        if self.rule.entity_type not in entities:
            return []
        artifacts = self._model.artifacts(text)
        # SpacyRecognizer returns nothing without artifacts; that must never look like a clean scan.
        if artifacts is None or artifacts.entities is None:
            raise NerModelError("NER_ARTIFACTS_MISSING")
        results = []
        for result in self._spacy.analyze(text, [self.rule.entity_type], artifacts):
            # spaCy keeps no-break and zero-width spaces inside tokens; a finding never ends in one.
            start, end = result.start, result.end
            while start < end and _blank(text[start]):
                start += 1
            while end > start and _blank(text[end - 1]):
                end -= 1
            if start < end and not (self._model.require_upper and not any(c.isupper() for c in text[start:end])):
                results.append(RecognizerResult(result.entity_type, start, end, result.score))
        return results

    def to_evidence(self, result: RecognizerResult, view: DetectionText):
        from .detection import Evidence

        if (result.entity_type != self.rule.entity_type or type(result.start) is not int
                or type(result.end) is not int or not 0 <= result.start < result.end <= len(view.text)):
            raise ValueError
        start, end = view.source_range(result.start, result.end)
        validation = Validation.CONTEXTUAL
        if (view.omissions or view.ends) and view.uncertain_range(result.start, result.end):
            validation = Validation.AMBIGUOUS
        return Evidence(result.entity_type, start, end, self.rule.rule_id, self.rule.score,
                        validation, self.rule.priority)

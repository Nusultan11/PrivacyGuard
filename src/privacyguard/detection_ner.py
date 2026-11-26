"""Local statistical recognizers for personal and organization names in Kazakh text (QR-07, D-12).

Two small spaCy pipelines, each trained only on admitted real, human-annotated training
splits (evaluation/train_ner.py), serve disjoint categories: the name model PERSON and the
organization model ORGANIZATION (docs/quality/ml/6). Presidio runs it: `SpacyNlpEngine` turns the
text into `NlpArtifacts` and `SpacyRecognizer` maps the model entities to Presidio
results. The model is part of the package, is verified by SHA-256 before it is loaded,
and is never downloaded: a missing or altered model stops detection (SR-12).
"""

import hashlib
import threading
import unicodedata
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
# Organization model (spacy-k50, evaluation/models.json): its ORGANIZATION output met QR-07 on every
# admitted test part; its PERSON output lost 1.01 points of F1 on KazNERD test and is ignored.
ORG_MODEL_DIR = MODEL_DIR.parent / "ner-org"
ORG_MODEL_SHA256 = "7cc5b442e41d686852d17d387fc82575bc2246f432e9fe34fa88194f9718cc14"
ORG_MODEL_LABELS = {"ORGANIZATION": "ORGANIZATION"}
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


_PACKAGED: tuple["NerModel", ...] | None = None
_PACKAGED_LOCK = threading.Lock()


def packaged_model() -> tuple["NerModel", ...]:
    """The models shipped with PrivacyGuard (names, organizations), verified and loaded once per process."""
    global _PACKAGED
    with _PACKAGED_LOCK:
        if _PACKAGED is None:
            _PACKAGED = (NerModel(MODEL_DIR, MODEL_SHA256),
                         NerModel(ORG_MODEL_DIR, ORG_MODEL_SHA256, labels=ORG_MODEL_LABELS))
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

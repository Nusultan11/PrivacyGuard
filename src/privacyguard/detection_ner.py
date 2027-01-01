"""Local statistical recognizers for personal and organization names (QR-07, D-13, D-34, D-35).

Four SHA-256 pinned quantized ONNX token-classification encoders sit behind Microsoft Presidio:
- `ner-person` (`e5-small-person-v8-prec-20261216`, intfloat/multilingual-e5-small@6, int8 per-row
  Latin+Cyrillic embeddings, `unglue-v1` input view) handles PERSON on all Kazakh, Russian, English
  and mixed text (`scope="all"`, D-41).
- `ner-kk-person` adds v6 PERSON evidence on segments with Kazakh letters (D-43).
- `ner-kk` (`e5-small-l12-kk-org-v15-20261222`, intfloat/multilingual-e5-small@12, int8 per-row
  Latin+Cyrillic embeddings, `unglue-v1` input view) handles ORGANIZATION (threshold 0.80) on segments
  containing Kazakh letters (`scope="kazakh"`); its PERSON output is not used since detection.v18.
- `ner-org` (`xlmr-base-l12-org-v20-20261225`, FacebookAI/xlm-roberta-base@12, int8 per-row
  Latin+Cyrillic embeddings and FP16 linear weights, `unglue-v1` input view) handles ORGANIZATION
  (threshold 0.75) on non-Kazakh text (`scope="non_kazakh"`), composed with `ner-kk` via
  `RoutedNerModel`.

Presidio's `SpacyRecognizer` maps every model's `NlpArtifacts` to `RecognizerResult`. Every model
directory is verified by SHA-256 before loading and is never downloaded: a missing or altered
model stops detection (SR-12, SR-17).
"""

import copy
import hashlib
import json
import os
import re
import threading
import unicodedata
from array import array
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from presidio_analyzer import EntityRecognizer, RecognizerResult
from presidio_analyzer.nlp_engine import NerModelConfiguration, NlpArtifacts, SpacyNlpEngine
from presidio_analyzer.predefined_recognizers import SpacyRecognizer

from .detection_rules import LANGUAGES, Rule
from .detection_text import DetectionText
from .validation import Validation


MODEL_DIR = Path(__file__).resolve().parent / "models" / "ner-kk"
# Kazakh ONNX encoder (e5-small-l12-kk-org-v15-20261222, evaluation/models.json): ORGANIZATION on
# Kazakh text (scope="kazakh", threshold 0.80); 12-layer intfloat/multilingual-e5-small@12 trained
# in two stages on kaznerd-train + multi-domain V15/V14/legal AI releases (detection.v35,
# docs/quality/ml/kk-org-v15-20261222).
MODEL_SHA256 = "04d22172c65a1999b70de1b268a4358e4eac032836b8749c3b40503857d83d30"
MODEL_LABELS = {"ORGANIZATION": "ORGANIZATION"}
MODEL_THRESHOLD = {"ORGANIZATION": 0.80}
MODEL_REQUIRE_UPPER = False
# Trilingual ONNX PERSON encoder (e5-small-person-v8-prec-20261216, evaluation/models.json): PERSON on
# Kazakh, Russian, English and mixed text; continued fine-tuning from v5c on person-v8-corpus with
# o_weight=1.35 and hard_negative_weight=2.0 (detection.v29, docs/quality/ml/person-v8-20261216).
KK_PERSON_MODEL_DIR = MODEL_DIR.parent / "ner-kk-person"
KK_PERSON_MODEL_SHA256 = "e1ab29bc575abafda84e79fdb7392d4198f630e6e29159819f71ad6ce325cb09"
PERSON_MODEL_DIR = MODEL_DIR.parent / "ner-person"
PERSON_MODEL_SHA256 = "2a9777189393e69938b5185e70737d644531e1c289fd6aa08345457558741a62"
PERSON_MODEL_LABELS = {"PERSON": "PERSON"}
PERSON_MODEL_SCOPE = "all"
PERSON_MODEL_THRESHOLD = {"PERSON": 0.70}
# Multilingual 12-layer ONNX organization encoder (xlmr-base-l12-org-v20-20261225, evaluation/models.json):
# ORGANIZATION on non-Kazakh text (Russian, English, mixed; detection.v40, FacebookAI/xlm-roberta-base@12).
ORG_MODEL_DIR = MODEL_DIR.parent / "ner-org"
ORG_MODEL_SHA256 = "224c390d3ee507ce8dd9daa1e5b48b2433a1d108e2c80d4a1e841764fc5b06bc"
ORG_MODEL_LABELS = {"ORGANIZATION": "ORGANIZATION"}
ORG_MODEL_SCOPE = "non_kazakh"
ORG_MODEL_THRESHOLD = {"ORGANIZATION": 0.75}
# Presidio's default confidence for spaCy entities; the model gives no per-entity score.
NER_SCORE = 0.85
# Scopes: "kazakh" runs the model only on text with a Kazakh-specific letter; "all" on any text.
SCOPES = ("kazakh", "all")
CANDIDATE_SCOPES = ("kazakh", "cyrillic", "cyrillic_non_kazakh", "latin", "non_kazakh", "non_kazakh_latin", "all")
MODEL_SCOPE = "kazakh"
KAZAKH_LETTERS = frozenset("әғқңөұүһіӘҒҚҢӨҰҮҺІ")
# Kazakh administrative/legal/corporate words written in common Cyrillic without distinctive
# Kazakh letters (e.g. "Алматы облысы билим баскармасы", "ЖШС Алатау"): never occur in Russian.
_KAZAKH_CYRILLIC_CUE = re.compile(
    r"(?<!\w)(?:ЖШС|МКК|КММ|облысы(?:нын|на|нда)?|ауданы(?:нын|на|нда)?|каласы(?:нын|на|нда)?|"
    r"акимдиги(?:нин|не|нде)?|маслихаты(?:нын|на|нда)?|баскармасы(?:нын|на|нда)?|"
    r"болими(?:нин|не|нде)?|министрлиги(?:нин|не|нде)?|комитети(?:нин|не|нде)?|"
    r"департаменти(?:нин|не|нде)?|мекемеси(?:нин|не|нде)?|касипорны(?:нын|на|нда)?|"
    r"атындагы|тенген[иі]|шарты(?:нын|на)?|буйрык|каулы|шешим|торагасы|басшысы)(?!\w)",
    re.IGNORECASE,
)
# Russian/CIS organization cues inside a Kazakh-letter segment (e.g. "ООО «Сбербанк»", "ПАО «Газпром»",
# "Министерство финансов РФ") so ner-org also reads embedded Russian organizations without Latin letters.
_RUSSIAN_ORG_IN_KK_CUE = re.compile(
    r"(?<!\w)(?:ООО|ПАО|ОАО|ЗАО|ФГУП|ФГБУ|МУП|ГБУ|АНО|НКО|РФ|"
    r"Российск\w+|Федеральн\w+|Министерств\w+|Сбербанк\w*|Газпром\w*|Яндекс\w*|Роснефт\w*|Лукойл\w*|ВТБ)(?!\w)"
)
# Standalone structured cells (bare email, bare URL, or numeric quantity + non-title-case
# currency/unit code like "1000 KZT" or "12.5 kg") never hold a personal name; skipping them
# avoids wasting neural inference on table cells already owned by deterministic rules.
_URL = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://\S+")
_QUANTITY = re.compile(r"[+-]?\d[\d\s.,:/_-]*\s(?:[A-Z]{2,4}|[a-z]{1,4}|[а-яё]{1,4})\.?")
_SPACE = re.compile(r"\s")


def _structured_non_name(text: str) -> bool:
    """The earliest internal @ leaves the largest possible domain. Avoid nested retries."""
    value = text.strip()
    at = value.find("@", 1)
    if at >= 0 and value.find(".", at + 2, len(value) - 1) >= 0 and not _SPACE.search(value):
        return True
    return bool(_URL.fullmatch(value) or _QUANTITY.fullmatch(value))


# Words for the context requirement: letter runs, split again where a lower-case letter is followed
# by an upper-case one, so identifiers such as `Сапарова_Айгерим` or `SaparovaAigerim` count as two.
_WORD = re.compile(r"[^\W\d_]+")


def _context_words(text: str) -> int:
    """Number of words in a text, counting identifier parts separately (at most 2 are counted)."""
    count = 0
    for match in _WORD.finditer(text):
        word = match.group()
        count += 1 + sum(1 for a, b in zip(word, word[1:]) if a.islower() and b.isupper())
        if count >= 2:
            return count
    return count
# ONNX BIO tag order shared with training (evaluation/train_transformer.py).
LABELS = ("O", "B-PERSON", "I-PERSON", "B-ORGANIZATION", "I-ORGANIZATION", "B-LOCATION", "I-LOCATION")
MAX_TOKENS = 256  # window length including special tokens (data audit: 99 % of lines fit)
STRIDE = 32       # tokens shared by consecutive windows of a long line
BATCH = 32
MAX_BATCH_TOKENS = 1024
PADDING = 0.1
PREFETCH_TEXTS = 16
THREADS = 4
WORKERS = max(1, min(8, (os.cpu_count() or 4) - 2))
SPINNING = False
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
        with path.open("rb") as stream:
            checksum = hashlib.file_digest(stream, "sha256").hexdigest()
        digest.update(f"{relative}\0{checksum}\n".encode())
    return digest.hexdigest()


def _word_char(char: str) -> bool:
    return char.isalnum() or unicodedata.category(char) == "Mn"


def _edge(char: str) -> bool:
    """Blanks and list separators: a comma, semicolon or colon after a name is its own token and
    never part of the name (quotes, brackets and full stops keep the earlier boundaries)."""
    return char.isspace() or unicodedata.category(char) == "Cf" or char in ",;:"


# Common spreadsheet/table structure words and headers that neural NER models misclassify
# as PERSON when appearing alone on a one-word line (without suppressing genuine surnames/names).
_STRUCTURED_STOPWORDS = frozenset({
    # Russian accounting / table structure
    "итого", "всего", "сальдо", "ндс", "пеня", "пени", "акт", "дата", "сумма", "около", "выше",
    "ниже", "там", "или", "макс", "мин", "прибыль", "выручка", "остаток", "расход", "доход",
    "дебет", "кредит", "тариф", "ставка", "курс", "номер", "код", "тип", "вид", "статус",
    "да", "нет", "шт", "ед", "руб", "тенге", "лист", "строка", "столбец", "итог", "баланс",
    "аванс", "долг", "скидка", "наценка", "маржа", "процент", "доля", "квота", "лимит",
    "январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь",
    "октябрь", "ноябрь", "декабрь", "квартал", "полугодие", "год", "месяц", "неделя", "день",
    # Kazakh accounting / table structure
    "барлығы", "жиыны", "қорытынды", "сомасы", "күні", "нөмірі", "қалдық", "пайда", "шығын",
    "кіріс", "бағасы", "саны", "мәртебесі", "иә", "жоқ", "парақ", "жол",
    # English accounting / table structure
    "max", "min", "sum", "avg", "mean", "total", "subtotal", "grand", "count", "tax", "vat",
    "date", "amount", "price", "cost", "rate", "qty", "quantity", "unit", "units", "status",
    "active", "inactive", "pending", "closed", "open", "yes", "no", "true", "false", "none",
    "null", "empty", "other", "misc", "notes", "note", "sheet", "row", "column", "header",
    "balance", "credit", "debit", "profit", "revenue", "margin", "discount", "fee", "january",
    "february", "march", "april", "may", "june", "july", "august", "september", "october",
    "november", "december",
    # Column headers of personnel and contact tables (detection.v22): «Фамилия Имя», «ИИН», "Surname".
    "фамилия", "имя", "отчество", "фио", "иин", "бин", "жсн", "бсн", "инн", "снилс", "телефон", "должность",
    "отдел", "оклад", "адрес", "почта", "email", "сотрудник", "сотрудники", "организация", "компания",
    "аты", "тегі", "әкесінің", "лауазымы", "бөлім", "мекенжай", "қызметкер",
    "name", "surname", "first", "last", "position", "department", "phone", "address", "salary", "employee",
    "company", "organization", "iin", "bin",
})


def one_word_line(text: str, start: int, end: int) -> bool:
    """Whether the line holding `text[start:end]` has fewer than two words. The model reads each
    line on its own (`OnnxNerModel.predict`), so such a line gave it no context."""
    return _context_words(_line(text, start, end)) < 2


def is_structured_stopword(text: str, start: int, end: int) -> bool:
    """Whether a 1-word structured cell/defined-name finding is a table structure word rather than
    a genuine personal or organization name. Preserves real single-word surnames/names/orgs
    (e.g. «Иванов», «Айгерім», «Сбербанк») while filtering «Итого», «Сальдо», "Max", «Пеня»."""
    if not one_word_line(text, start, end):
        # A short line of structure words only («Фамилия Имя», "Last Name") is a header, not a name.
        words = re.findall(r"[\w]+", _line(text, start, end))
        return 0 < len(words) <= 4 and all(word.casefold() in _STRUCTURED_STOPWORDS for word in words)
    span = text[start:end].strip()
    if not span:
        return True
    # Lowercase-only single words in table cells are almost never proper names.
    if not any(ch.isupper() for ch in span):
        return True
    key = re.sub(r"[^\w]+", "", span).casefold()
    return key in _STRUCTURED_STOPWORDS


_OPENERS = {"(": ")", "[": "]", "{": "}", "«": "»", "‹": "›", "„": "“", "“": "”", '"': '"'}
_CLOSERS = {")": "(", "]": "[", "}": "{", "»": "«", "›": "‹", "”": "“", '"': '"'}


def _closing(span: str) -> int:
    """Where the bracket or quote opening `span` is closed, or -1."""
    opener, closer, depth = span[0], _OPENERS[span[0]], 0
    for index, char in enumerate(span):
        if char == closer and (depth == 1 or opener == closer and index):
            return index
        depth += char == opener
        depth -= char == closer
    return -1


def _balanced(text: str, start: int, end: int, category: str = "PERSON") -> tuple[int, int]:
    """Trim blanks, list separators, and brackets or quotes that are not a pair inside the mention.

    A model may tag the quote or bracket after a name («"Иванов Иван"», "[Сапарова Айгерим]»,
    «иванов (»); kept, it cut a formula's string literal or a sentence's brackets in the protected
    copy (QA-1.22). A pair inside a mention («ТОО «Береке Агро»») is part of the name. An
    organization keeps the quotes around its name and an opening quote after its legal form
    («АО «»), so a model's parts of «АО «КАЗМУНАЙГАЗ»» still overlap and join; a name loses them."""
    organization = category != "PERSON"
    while start < end:
        span = text[start:end]
        first, last = span[0], span[-1]
        closing = _closing(span) if first in _OPENERS else None
        if _edge(first) or (first in _CLOSERS and first not in _OPENERS):
            start += 1
        elif _edge(last) or (last in _OPENERS and last not in _CLOSERS and not (organization and last in "«„“")):
            end -= 1
        elif closing is not None and (closing == -1 or (closing == len(span) - 1 and not organization)):
            # Never closed, or closed only by the last character: the pair is not part of the name.
            start, end = start + 1, end - (closing == len(span) - 1)
        elif last in _CLOSERS and _CLOSERS[last] not in span[:-1] and not (
                organization and last == '"' and len(span) > 1 and span[-2].isspace()):
            end -= 1
        else:
            break
    return start, end


def _line(text: str, start: int, end: int) -> str:
    first = text.rfind(chr(10), 0, start) + 1
    stop = text.find(chr(10), end)
    return text[first:] if stop < 0 else text[first:stop]


_SENTENCE_SPLIT = re.compile(r"\.\s+")
_ABBREV_BEFORE_DOT = frozenset({
    "ltd", "inc", "corp", "bros", "dept", "univ", "intl", "assn", "prof", "corp", "mfg", "hosp", "inst", "natl",
})


def _split_sentence_span(text: str, start: int, end: int) -> list[tuple[int, int]]:
    """Never bridge two back-to-back entities across a sentence-ending full stop (`A. B`) when the
    word before the dot is a full word rather than an initial or dotted abbreviation."""
    span = text[start:end]
    parts, cursor = [], 0
    for match in _SENTENCE_SPLIT.finditer(span):
        dot = match.start()
        next_start = match.end()
        if next_start >= len(span) or not span[next_start].isupper():
            continue
        word_start = dot
        while word_start > cursor and span[word_start - 1].isalpha():
            word_start -= 1
        word = span[word_start:dot]
        if len(word) >= 4 and word.casefold() not in _ABBREV_BEFORE_DOT:
            if dot > cursor:
                parts.append((start + cursor, start + dot))
            cursor = next_start
    if cursor < len(span):
        parts.append((start + cursor, end))
    return parts or [(start, end)]


def decode_window(text: str, offsets, probabilities) -> list[tuple[int, int, str, float]]:
    """BIO decoding of one window: (start, end, category, confidence) on the original text.

    An I tag continues only an open mention of the same category; a mention covers whole
    words (an inflected name is hidden entirely); confidence is the mean probability of the
    chosen tags; blank characters are trimmed; punctuation-only spans are discarded."""
    spans, current = [], None
    # Reduce the post-softmax rows in one NumPy operation. Near-tied logits can
    # round to equal probabilities, so keep argmax on the original score domain.
    indices = probabilities.argmax(axis=-1).tolist()
    for (start, end), row, index in zip(offsets, probabilities, indices, strict=True):
        if start == end:
            continue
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
        mean_score = sum(scores) / len(scores)
        for part_start, part_end in _split_sentence_span(text, start, end):
            part_start, part_end = _balanced(text, part_start, part_end, category)
            if part_start < part_end and any(char.isalpha() for char in text[part_start:part_end]):
                result.append((part_start, part_end, category, mean_score))
    return result


import regex as _regex

# Input views a model may declare in its labels.json ("view"); the view is part of the artifact
# (its digest) and is applied identically in training (evaluation/train_transformer.py --view).
VIEWS = ("unglue-v1",)
_GLUE_CUT_RE = _regex.compile(r"(?<=\p{Ll}{3})(?=[\p{Lu}\p{Nd}])|(?<=\p{Nd})(?=\p{Lu}\p{Ll})")


def glue_view(text: str) -> tuple[str, array | None]:
    """`unglue-v1`: the text a model reads, with a blank inserted where text extraction glued words
    together, and for each character of the view the offset of its source character (an inserted
    blank points at the character after it). `None` when nothing was inserted.

    Glued places: an upper-case letter or a digit right after at least three lower-case letters
    («директорыВ.И. Тараскин2017», "SaparovaAigerim"), and an upper-case word right after a digit
    («2017Қазақстан»). Short lower-case runs keep their capitals ("McDonald", "DiCaprio",
    "MacArthur", "iPhone"). Inserting blanks never changes or removes a source character, so every
    mention maps back to the source text exactly."""
    cuts = [m.start() for m in _GLUE_CUT_RE.finditer(text)]
    if not cuts:
        return text, None
    parts, origin, previous = [], array("I"), 0
    for cut in cuts:
        parts.append(text[previous:cut])
        origin.extend(range(previous, cut))
        parts.append(" ")
        origin.append(cut)
        previous = cut
    parts.append(text[previous:])
    origin.extend(range(previous, len(text)))
    return "".join(parts), origin


def view_offsets(origin: array | None, start: int, end: int) -> tuple[int, int]:
    """Source offsets of a view range [start, end)."""
    if origin is None:
        return start, end
    return origin[start], origin[end - 1] + 1


def merge_spans(spans) -> list[tuple[int, int, str, float]]:
    """Union of overlapping same-category mentions from overlapping windows (highest confidence kept)."""
    merged = []
    last = {}
    for start, end, category, score in sorted(spans):
        # Starts are monotone, so only the last union of this category can overlap.
        item = last.get(category)
        if item is not None and start < item[1]:
            item[1], item[3] = max(item[1], end), max(item[3], score)
        else:
            last[category] = [start, end, category, score]
            merged.append(last[category])
    return [tuple(item) for item in sorted(merged)]


def _batches(windows):
    """Consecutive windows (sorted by length) in batches of at most `BATCH`, closed before padding
    would exceed `PADDING` of the batch: mixed-length prose then costs what sorted text costs.
    Padding is masked, so batch composition never changes a result (QR-07 criterion 5)."""
    batch, tokens = [], 0
    for window in windows:
        length = window[0]
        padded = (len(batch) + 1) * length
        if batch and (len(batch) == BATCH or padded > MAX_BATCH_TOKENS or padded - tokens - length > PADDING * padded):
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
    """Deterministic script scope for routing.
    - `kazakh` matches segments with Kazakh-specific letters OR unmistakable Kazakh legal/org words
      written in common Cyrillic (eliminating the blind spot on Kazakh text without `ә ғ қ ң ө ұ ү һ і`).
    - `non_kazakh` runs on non-Kazakh text AND on mixed segments that contain Kazakh letters
      alongside Latin words or Russian organization cues (eliminating the blind spot where one
      Kazakh letter suppressed English or Russian organizations in bilingual paragraphs)."""
    if scope == "kazakh":
        return not KAZAKH_LETTERS.isdisjoint(text) or bool(_KAZAKH_CYRILLIC_CUE.search(text))
    if scope == "cyrillic":
        return any(0x400 <= ord(char) <= 0x4FF for char in text)
    if scope == "cyrillic_non_kazakh":
        return KAZAKH_LETTERS.isdisjoint(text) and any(0x400 <= ord(char) <= 0x4FF for char in text)
    if scope == "latin":
        return not any(0x400 <= ord(char) <= 0x4FF for char in text) and any(
            "A" <= char <= "Z" or "a" <= char <= "z" for char in text
        )
    if scope == "non_kazakh_latin":
        # The non-Kazakh scope without Russian text: Latin text and Kazakh segments with Latin words.
        return _scope_matches("non_kazakh", text) and not _scope_matches("cyrillic_non_kazakh", text)
    if scope == "non_kazakh":
        if not any(char.isalpha() for char in text) or _structured_non_name(text):
            return False
        if KAZAKH_LETTERS.isdisjoint(text):
            return True
        # Mixed KZ + EN/Latin or KZ + RU organization cues: allow multilingual model to read
        # embedded foreign organizations alongside ner-kk.
        return (any("A" <= char <= "Z" or "a" <= char <= "z" for char in text)
                or bool(_RUSSIAN_ORG_IN_KK_CUE.search(text)))
    return any(char.isalpha() for char in text) and not _structured_non_name(text)


def _verified(directory: Path, sha256: str) -> str:
    """The digest of a model folder that holds exactly the pinned files."""
    try:
        actual = model_digest(directory)
    except OSError:
        raise NerModelError("NER_MODEL_MISSING") from None
    if actual != sha256:
        raise NerModelError("NER_MODEL_INTEGRITY")
    return actual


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
        self.sha256 = _verified(directory, sha256)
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
        # Artifacts prepared in batches for the document a thread is analyzing (`prefetch`).
        self._local = threading.local()

    def applies_to(self, text: str) -> bool:
        """Whether the model reads this text: it must contain a letter, and for the Kazakh scope
        a Kazakh-specific letter (the only language where QR-07 evidence supports the model)."""
        if self.scope == "kazakh":
            return not KAZAKH_LETTERS.isdisjoint(text)
        return any(char.isalpha() for char in text) and not _structured_non_name(text)

    def prefetch(self, texts) -> None:
        """Process the in-scope texts of the next document part as one spaCy batch.

        Batched and single processing give identical entities (checked on 19,252 texts);
        batching is about five times faster for short table cells. The cache belongs to the
        calling thread and holds only this part. A failure leaves the cache empty, so every
        segment is processed on its own and any error still blocks it.
        """
        self.release()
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
        self._local.last = None

    def artifacts(self, text: str) -> NlpArtifacts:
        """Run the pipeline once per text; the recognizers for each category share the result."""
        prepared = getattr(self._local, "cache", None)
        if prepared and text in prepared:
            return prepared[text]
        last = getattr(self._local, "last", None)
        if last is not None and last[0] == text:
            return last[1]
        with self._lock:
            artifacts = self._engine.process_text(text, LANGUAGES[0])
            self._local.last = (text, artifacts)
            return artifacts


class _PartInputs:
    """Only the current prefetch tasks hold this cache. A source map belongs to the
    exact original line, even when different lines produce identical token IDs."""

    def __init__(self):
        self.encodings = {}
        self._views = {}
        self._lock = threading.Lock()

    def unglue(self, line):
        with self._lock:
            if line not in self._views:
                self._views[line] = glue_view(line)
            return self._views[line]


class _PackagedResources:
    """A single CPU budget and one tokenizer per distinct verified vocabulary/configuration."""

    def __init__(self):
        self.executor = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="privacyguard-ner")
        self.tokenizers = {}


class OnnxNerModel(NerModel):
    """A verified ONNX token-classification model with the NerModel interface.

    `labels` maps model categories to PrivacyGuard categories (others are ignored), `scope`
    limits the texts it reads (`applies_to`) globally or per model label, `threshold` drops
    mentions with a lower mean tag probability. The directory is verified by SHA-256 before
    anything in it is read; any failure to verify or load raises `NerModelError`, so analysis
    stops (SR-12, SR-17). Only `onnxruntime`, `tokenizers`, and `numpy` are used; nothing is
    downloaded at run time."""

    require_upper = False

    def __init__(self, directory: Path, sha256: str, *, labels: dict[str, str],
                 scope: str | dict[str, str] = "all",
                 threshold: float | dict[str, float] | None = None,
                 threads: int = THREADS, workers: int = 1, _resources: _PackagedResources | None = None) -> None:
        directory = Path(directory)
        if (not labels or not set(labels) <= {"PERSON", "ORGANIZATION", "LOCATION"}
                or type(threads) is not int or not 1 <= threads <= 16
                or type(workers) is not int or not 1 <= workers <= 16):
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
        actual = _verified(directory, sha256)
        try:
            import numpy
            import onnxruntime
            from tokenizers import Tokenizer

            config = json.loads((directory / "labels.json").read_text(encoding="utf-8"))
            tokenizers = {} if _resources is None else _resources.tokenizers
            data = (directory / "tokenizer.json").read_bytes()
            key = hashlib.sha256(data).digest()
            if key not in tokenizers:
                tokenizer = Tokenizer.from_buffer(data)
                tokenizer.no_padding()
                tokenizer.enable_truncation(MAX_TOKENS, stride=STRIDE)
                tokenizers[key] = tokenizer, threading.Lock()
            tokenizer, tok_lock = tokenizers[key]
            options = onnxruntime.SessionOptions()
            options.intra_op_num_threads, options.inter_op_num_threads = threads, 1
            options.graph_optimization_level = onnxruntime.GraphOptimizationLevel.ORT_ENABLE_ALL
            options.add_session_config_entry("session.intra_op.allow_spinning", "1" if SPINNING else "0")
            options.add_session_config_entry("session.set_denormal_as_zero", "1")
            shrink_options = onnxruntime.RunOptions()
            shrink_options.add_run_config_entry("memory.enable_memory_arena_shrinkage", "cpu:0")
            session = onnxruntime.InferenceSession(str(directory / "model.onnx"), options,
                                                   providers=["CPUExecutionProvider"])
            inputs = {item.name for item in session.get_inputs()}
            pad = config["pad_token_id"]
            view = config.get("view")
            valid = (tuple(config["labels"]) == LABELS and type(pad) is int
                     and (view is None or view in VIEWS)
                     and {"input_ids", "attention_mask"} <= inputs
                     and [item.name for item in session.get_outputs()] == ["logits"])
        except Exception:
            valid = False
        if not valid:
            raise NerModelError("NER_MODEL_INVALID")
        self.view = view
        self.sha256, self.scope, self.entities = actual, scope_repr, frozenset(labels.values())
        self._labels, self._label_scopes, self._thresholds = dict(labels), label_scopes, thresholds
        self._active_scopes = tuple(dict.fromkeys(label_scopes.values()))
        self._threshold = thresholds
        self._kazakh, self._numpy, self._artifacts = KAZAKH_LETTERS, numpy, NlpArtifacts
        self._tokenizer, self._session, self._inputs, self._pad = tokenizer, session, inputs, pad
        self._shrink_options = shrink_options
        self._run_count = 0
        self._tok_lock = tok_lock
        self._packaged = _resources is not None
        self._local = threading.local()
        self._executor = (_resources.executor if _resources else
                          ThreadPoolExecutor(max_workers=workers, thread_name_prefix="privacyguard-ner"))

    def applies_to(self, text: str) -> bool:
        """Deterministic script scope for routing."""
        scopes = getattr(self, "_active_scopes", None)
        if scopes is None:
            return _scope_matches(self.scope, text)
        return any(_scope_matches(scope, text) for scope in scopes)

    def predict(self, texts: list[str], *, encodings=None) -> list[list[tuple[int, int, str, float]]]:
        """Mentions of every text: windows of each line, batched by length, merged per text."""
        np = self._numpy
        unglue = getattr(self, "view", None) == "unglue-v1"
        transform = encodings.unglue if encodings is not None else glue_view
        line_meta: list[tuple[int, int, str, array | None]] = []
        lines = {}
        for index, text in enumerate(texts):
            offset = 0
            for line in text.split("\n"):
                if line.strip():
                    read, origin = transform(line) if unglue else (line, None)
                    line_meta.append((index, offset, read, origin))
                    lines[read] = None
                offset += len(line) + 1
        found: list[list] = [[] for _ in texts]
        if not lines:
            return found
        # Reuse only identical model inputs. Offsets and unglue maps belong to each occurrence.
        encodings = encodings.encodings if encodings is not None else {}
        with self._tok_lock:
            missing = [line for line in lines if line not in encodings]
            if missing:
                encodings.update(zip(missing, self._tokenizer.encode_batch(missing), strict=True))
        by_ids = {}
        mentions = {line: [] for line in lines}
        for line in lines:
            encoding = encodings[line]
            for part in [encoding, *encoding.overflowing]:
                by_ids.setdefault(tuple(part.ids), []).append((line, part))
        # Identical token IDs have identical masks and type IDs. Decode against every
        # occurrence's own offsets, including different strings normalized by the tokenizer.
        windows = sorted(((len(ids), ids, occurrences) for ids, occurrences in by_ids.items()),
                         key=lambda item: item[0])
        shrink = getattr(self, "_shrink_options", None)
        for chunk in _batches(windows):
            width = chunk[-1][0]
            ids = np.full((len(chunk), width), self._pad, dtype=np.int64)
            mask = np.zeros((len(chunk), width), dtype=np.int64)
            for row, (count, tokens, _) in enumerate(chunk):
                ids[row, :count] = tokens
                mask[row, :count] = 1
            feed = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self._inputs:
                feed["token_type_ids"] = np.zeros_like(ids)
            # ONNX Runtime InferenceSession.run is thread-safe for concurrent execution.
            # Shrink unused CPU arena slabs after wide batches or every 16th call so peak
            # RSS stays bounded in both large-doc and long bulk runs without hurting speed.
            self._run_count += 1
            run_opts = shrink if (shrink is not None and (width >= 96 or (self._run_count & 15) == 0)) else None
            logits = (
                self._session.run(["logits"], feed)[0]
                if run_opts is None
                else self._session.run(["logits"], feed, run_options=run_opts)[0]
            )
            if logits.shape != (len(chunk), width, len(LABELS)) or not np.isfinite(logits).all():
                raise NerModelError("NER_MODEL_INVALID")
            tags = logits.argmax(axis=-1)
            if not tags.any():
                continue
            for row, (count, _, occurrences) in enumerate(chunk):
                if not tags[row, :count].any():
                    continue
                row_logits = logits[row, :count]
                row_logits -= row_logits.max(axis=-1, keepdims=True)
                probabilities = np.exp(row_logits, out=row_logits)
                probabilities /= probabilities.sum(axis=-1, keepdims=True)
                for line, encoding in occurrences:
                    offsets = [(a, b) if special == 0 else (0, 0) for (a, b), special
                               in zip(encoding.offsets, encoding.special_tokens_mask, strict=True)]
                    mentions[line].extend(decode_window(line, offsets, probabilities))
        for index, offset, line, origin in line_meta:
            for start, end, category, score in mentions[line]:
                start, end = view_offsets(origin, start, end)
                found[index].append((start + offset, end + offset, category, score))
        return [merge_spans(spans) for spans in found]

    def _make(self, mentions, text: str | None = None) -> object:
        label_scopes = getattr(self, "_label_scopes", None)
        if label_scopes is not None and text is not None and mentions:
            # Script scope belongs to a text, not to each mention in a long line.
            active = {scope for scope in self._active_scopes if _scope_matches(scope, text)}
        else:
            active = None
        kept = [
            (s, e, self._labels[c], score)
            for s, e, c, score in mentions
            if c in self._labels
            and (active is None or label_scopes[c] in active)
            and score >= (self._threshold.get(c, 0.0) if isinstance(self._threshold, dict) else self._threshold)
        ]
        return self._artifacts(entities=[_Entity(label, s, e) for s, e, label, _ in kept], tokens=None,
                               tokens_indices=[], lemmas=[], nlp_engine=None, language="xx",
                               scores=[score for *_, score in kept])

    def _prepare(self, texts):
        pending = tuple(text for text in dict.fromkeys(texts) if self.applies_to(text))
        if getattr(self._local, "prefetched_key", None) == pending and getattr(self._local, "steps", None):
            return ()
        self.release()
        self._local.prefetched_key = pending
        return pending

    def _submit(self, texts, **options):
        future = self._executor.submit(self.predict, list(texts), **options)
        self._local.steps.update((text, (future, position)) for position, text in enumerate(texts))

    def prefetch(self, texts) -> None:
        """Start inference for a standalone research model."""
        pending = self._prepare(texts)
        for begin in range(0, len(pending), PREFETCH_TEXTS):
            self._submit(pending[begin:begin + PREFETCH_TEXTS])

    def release(self) -> None:
        steps = getattr(self._local, "steps", None)
        self._local.steps = {}
        self._local.prefetched_key = None
        self._local.last = None
        for future in {future for future, _ in (steps or {}).values()}:
            future.cancel()

    def artifacts(self, text: str):
        step = (getattr(self._local, "steps", None) or {}).get(text)
        if step is not None:
            future, position = step
            return self._make(future.result()[position], text)
        last = getattr(self._local, "last", None)
        if last is not None and last[0] == text:
            return self._make(last[1], text)
        mentions = self.predict([text])[0]
        self._local.last = (text, mentions)
        return self._make(mentions, text)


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

    @staticmethod
    def _own_rules(model: NerModel, artifacts, text: str):
        """A composed model keeps its own rules. `NerRecognizer` reads `require_upper` of the router
        only, so detection.v13 never applied it to the Kazakh name model behind the router; since
        detection.v14 the findings of a model that asks for it need a capital letter here."""
        if artifacts is None or artifacts.entities is None or not model.require_upper:
            return artifacts
        kept = [ent for ent in artifacts.entities if any(c.isupper() for c in text[ent.start_char:ent.end_char])]
        if len(kept) == len(artifacts.entities):
            return artifacts
        filtered = copy.copy(artifacts)  # the model's cached artifacts stay unchanged
        filtered.entities = kept
        return filtered

    def artifacts(self, text: str):
        matched = [model for model in self._models if model.applies_to(text)]
        if not matched:
            return NlpArtifacts(entities=[], tokens=None, tokens_indices=[], lemmas=[], nlp_engine=None, language="xx")
        if len(matched) == 1:
            return self._own_rules(matched[0], matched[0].artifacts(text), text)
        # Merge entities across all applicable models (e.g. mixed KZ + EN paragraph where
        # ner-kk covers Kazakh organizations and ner-org covers English/Russian ones).
        combined = []
        seen: set[tuple[str, int, int]] = set()
        for model in matched:
            art = self._own_rules(model, model.artifacts(text), text)
            if art is None or art.entities is None:
                raise NerModelError("NER_ARTIFACTS_MISSING")
            for ent in art.entities:
                key = (ent.label_, ent.start_char, ent.end_char)
                if key not in seen:
                    seen.add(key)
                    combined.append(_Entity(ent.label_, ent.start_char, ent.end_char))
        combined.sort(key=lambda e: (e.start_char, -e.end_char))
        return NlpArtifacts(entities=combined, tokens=None, tokens_indices=[], lemmas=[], nlp_engine=None, language="xx")


_PACKAGED: tuple["NerModel", ...] | None = None
_PACKAGED_LOCK = threading.Lock()


def prefetch_models(models, texts):
    """Share encodings within this document part only. Each distinct encoder still runs."""
    caches = {}
    plans = {}
    leaves = {}
    for route in models:
        for model in route._models if isinstance(route, RoutedNerModel) else (route,):
            leaves[model] = None
    for model in leaves:
        if isinstance(model, OnnxNerModel) and getattr(model, "_packaged", False):
            plans[model] = model._prepare(texts)
            if model._tokenizer not in caches:
                caches[model._tokenizer] = _PartInputs()
        else:
            model.prefetch(texts)
    # FIFO workers must see the first batch of every route early. Otherwise the first
    # organization cell waits for all PERSON batches before the rule scan can continue.
    # Group remaining texts by length in BATCH-sized slices so all workers stay fed while
    # _batches() packs dense same-length windows.
    for model, pending in plans.items():
        if pending:
            model._submit(pending[:BATCH], encodings=caches[model._tokenizer])
    rest = {model: sorted(pending[BATCH:], key=len) for model, pending in plans.items() if len(pending) > BATCH}
    for begin in range(0, max(map(len, rest.values()), default=0), BATCH):
        for model, pending in rest.items():
            if begin < len(pending):
                model._submit(pending[begin:begin + BATCH], encodings=caches[model._tokenizer])


def packaged_model() -> tuple["NerModel", ...]:
    """The models shipped with PrivacyGuard (trilingual and Kazakh PERSON ONNX, Kazakh ORGANIZATION ONNX,
    multilingual non-Kazakh ORGANIZATION ONNX), verified by SHA-256 and loaded once per process."""
    global _PACKAGED
    with _PACKAGED_LOCK:
        if _PACKAGED is None:
            resources = _PackagedResources()
            kk, person, kk_person, org_multi = (
                OnnxNerModel(directory, sha256, labels=labels, scope=scope, threshold=threshold,
                             threads=1 if WORKERS > 1 else THREADS, _resources=resources)
                for directory, sha256, labels, scope, threshold in (
                    (MODEL_DIR, MODEL_SHA256, MODEL_LABELS, MODEL_SCOPE, MODEL_THRESHOLD),
                    (PERSON_MODEL_DIR, PERSON_MODEL_SHA256, PERSON_MODEL_LABELS, PERSON_MODEL_SCOPE,
                     PERSON_MODEL_THRESHOLD),
                    (KK_PERSON_MODEL_DIR, KK_PERSON_MODEL_SHA256, PERSON_MODEL_LABELS, MODEL_SCOPE,
                     PERSON_MODEL_THRESHOLD),
                    (ORG_MODEL_DIR, ORG_MODEL_SHA256, ORG_MODEL_LABELS, ORG_MODEL_SCOPE, ORG_MODEL_THRESHOLD),
                ))
            _PACKAGED = (
                RoutedNerModel("PERSON", (person, kk_person)),
                RoutedNerModel("ORGANIZATION", (kk, org_multi)),
            )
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

"""Corporate dictionaries and patterns as Presidio recognizers (D-36).

Organizations protect their own confidential vocabulary (employees, counterparties, internal
projects, products, terms and identifiers) without retraining a model:

- A dictionary term is matched on whole words of the original segment text, so every finding
  keeps exact source offsets. Comparison uses NFKC, case folding and «ё» = «е»; an optional
  word-form rule accepts Russian and Kazakh case endings («Проект Альфа» → «проекта Альфы»).
- A deployed dictionary holds only keyed BLAKE2b digests of normalized terms under a per-policy
  salt. The program never needs the plain list, so the policy file does not disclose it; only a
  guessed term can be tested against it.
- A pattern is an administrator's regular expression run with the same 2 s timeout as every rule.

Findings are organization-confirmed evidence (`corp.*`, `CONTEXTUAL`): the organization stated the
category. They only add findings; overlaps merge by union (PR-05) and failures block the segment
(SR-12) like any other recognizer.
"""

import hashlib
import re
import threading
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass, field

import regex
from presidio_analyzer import EntityRecognizer, RecognizerResult
from presidio_analyzer.nlp_engine import NlpArtifacts

from .categories import CATEGORIES, REVIEW_ONLY
from .detection_rules import Rule
from .detection_text import DetectionText
from .validation import Validation

__all__ = [
    "CorporateRules", "DictionaryError", "MAX_ENTRIES", "MAX_PATTERNS", "MAX_WORDS", "build_rules",
    "compile_pattern", "iter_matches", "phrase_digests", "start_digests", "term_words",
]

MAX_ENTRIES = 50_000
MAX_PATTERNS = 64
MAX_WORDS = 8
MAX_TERM = 200
MAX_PATTERN = 500
PRIORITY = 15
"""Above statistical evidence and prose rules, below a trusted schema field (20) and review (100)."""
SCORE = 1.0
DICTIONARY_PREFIX = "corp.dict."
PATTERN_PREFIX = "corp.pattern."
_WORD = regex.compile(r"[^\W_]+")
_DASHES = frozenset("-‐‑‒–—−")
_MAX_GAP = 3
# Case and possessive endings of Russian and Kazakh. With word forms on, a word stands for every
# stem left by removing one of them (at least four letters remain); a term and a text phrase match
# when each pair of words shares a stem, so the rule needs no language identification.
_ENDINGS = frozenset({
    "а", "я", "о", "е", "ы", "и", "у", "ю", "ой", "ей", "ом", "ем", "ам", "ям", "ах", "ях", "ами", "ями",
    "ов", "ев", "ий", "ый", "ая", "ое", "ого", "его", "ому", "ему", "ым", "им", "ых", "их", "ую", "юю",
    "ою", "ею", "ье", "ья", "ьи", "ью", "ьей", "ьем",
    "ның", "нің", "дың", "дің", "тың", "тің", "ға", "ге", "қа", "ке", "на", "не", "да", "де", "та", "те",
    "дан", "ден", "тан", "тен", "нан", "нен", "ды", "ді", "ты", "ті", "ны", "ні", "мен", "бен", "пен",
    "ымен", "імен", "сы", "сі", "і", "лар", "лер", "дар", "дер", "тар", "тер", "ына", "іне",
    "ында", "інде", "ынан", "інен", "ын", "ін",
})
_MIN_STEM = 4
MAX_FORM_WORDS = 3
"""Word forms multiply the digests per phrase; longer terms are matched exactly."""


class DictionaryError(ValueError):
    """A dictionary entry or pattern cannot be used; the code names the reason."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def _fold(word: str) -> str:
    return unicodedata.normalize("NFKC", word).casefold().replace("ё", "е")


def _stems(word: str) -> tuple[str, ...]:
    if len(word) <= _MIN_STEM or not word.isalpha():
        return (word,)
    return (word, *sorted({word[:-length] for length in range(1, 5)
                           if len(word) - length >= _MIN_STEM and word[-length:] in _ENDINGS}))


def _gap(text: str) -> str | None:
    """Normalized separator between two words of one phrase, or None when the phrase must break."""
    if len(text) > _MAX_GAP or "\n" in text or "\r" in text:
        return None
    result = []
    for char in text:
        if char.isspace():
            if not result or result[-1] != " ":
                result.append(" ")
        elif char in _DASHES:
            result.append("-")
        else:
            result.append(char)
    return "".join(result)


def _tokens(text: str) -> list[tuple[int, int, str]]:
    return [(match.start(), match.end(), _fold(match.group())) for match in _WORD.finditer(text)]


def term_words(term: str) -> list[str]:
    """Validate a dictionary term and return its normalized words (with separators between them)."""
    if type(term) is not str:
        raise DictionaryError("DICTIONARY_TERM_INVALID")
    term = term.strip()
    if not term or len(term) > MAX_TERM or any(unicodedata.category(char) == "Cc" for char in term):
        raise DictionaryError("DICTIONARY_TERM_INVALID")
    tokens = _tokens(term)
    if not tokens or len(tokens) > MAX_WORDS or sum(len(word) for _, _, word in tokens) < 3:
        raise DictionaryError("DICTIONARY_TERM_INVALID")
    parts = [tokens[0][2]]
    for (_, end, _), (start, _, word) in zip(tokens, tokens[1:]):
        gap = _gap(term[end:start])
        if gap is None:
            raise DictionaryError("DICTIONARY_TERM_INVALID")
        parts += [gap, word]
    return parts


def _digest(salt: bytes, phrase: str) -> str:
    return hashlib.blake2b(phrase.encode("utf-8"), key=salt, digest_size=16).hexdigest()


def start_digests(salt: bytes, parts: list[str], forms: bool) -> list[str]:
    """Digests of a term's first word (or its stems): a text position is read further only when its
    word matches one, which keeps matching close to the cost of tokenizing (load_enterprise.py)."""
    if not forms:
        return [_digest(salt, "w:" + parts[0])]
    return [_digest(salt, "v:" + stem) for stem in _stems(parts[0])]


def phrase_digests(salt: bytes, parts: list[str], forms: bool) -> list[str]:
    """Digests standing for a phrase: one exact digest, or one per combination of word stems."""
    if not forms:
        return [_digest(salt, "x:" + "".join(parts))]
    combinations = [""]
    for index, part in enumerate(parts):
        options = _stems(part) if index % 2 == 0 else (part,)
        combinations = [prefix + option for prefix in combinations for option in options]
    return [_digest(salt, "f:" + phrase) for phrase in combinations]


def compile_pattern(expression: str) -> regex.Pattern:
    """Compile an administrator's pattern; refuse what could match nothing, everything, or stall."""
    if type(expression) is not str or not expression or len(expression) > MAX_PATTERN:
        raise DictionaryError("PATTERN_INVALID")
    try:
        pattern = regex.compile(expression, regex.IGNORECASE | regex.VERSION0)
        if pattern.match("", timeout=1) is not None:
            raise DictionaryError("PATTERN_INVALID")
        # Long runs that make nested repetition backtrack must finish well within the rule budget.
        for probe in ("a" * 5000 + "!", "1" * 5000 + "!", " " * 5000 + "!", ("ab1 -" * 1000) + "!"):
            for _ in pattern.finditer(probe, overlapped=True, timeout=0.25):
                pass
    except DictionaryError:
        raise
    except (regex.error, TimeoutError, RecursionError, OverflowError, ValueError):
        raise DictionaryError("PATTERN_INVALID") from None
    return pattern


@dataclass(frozen=True, slots=True)
class CorporatePattern:
    pattern_id: str
    category: str
    expression: str = field(repr=False)


@dataclass(frozen=True)
class CorporateRules:
    """Compiled organization vocabulary: digests by category and patterns. Holds no plain terms."""

    salt: bytes = field(repr=False)
    exact: dict[str, str] = field(default_factory=dict, repr=False)
    """digest → category for terms matched exactly."""
    forms: dict[str, str] = field(default_factory=dict, repr=False)
    """digest → category for terms matched in any word form."""
    patterns: tuple[CorporatePattern, ...] = ()
    exact_lengths: frozenset[int] = frozenset()
    form_lengths: frozenset[int] = frozenset()
    exact_starts: frozenset[str] = field(default_factory=frozenset, repr=False)
    form_starts: frozenset[str] = field(default_factory=frozenset, repr=False)
    digest: str = ""
    """SHA-256 of the compiled vocabulary; recorded in audit entries instead of any term."""

    @property
    def empty(self) -> bool:
        return not (self.exact or self.forms or self.patterns)

    @property
    def size(self) -> int:
        return len(self.exact) + len(self.forms)

    def categories(self) -> frozenset[str]:
        return frozenset(self.exact.values()) | frozenset(self.forms.values())

    def recognizers(self, language: str) -> list["DictionaryRecognizer"]:
        return [DictionaryRecognizer(self, category, language) for category in sorted(self.categories())]

    def pattern_rules(self) -> tuple[Rule, ...]:
        return tuple(Rule(f"{PATTERN_PREFIX}{item.pattern_id}.v1", item.category, item.expression, SCORE,
                          priority=PRIORITY, validator=_organization_confirmed) for item in self.patterns)


def _organization_confirmed(_value: str) -> Validation:
    return Validation.CONTEXTUAL


def build_rules(salt: bytes, entries, patterns) -> CorporateRules:
    """`entries`: (digests, starts, category, forms, words); `patterns`: (id, category, expression)."""
    if type(salt) is not bytes or len(salt) != 16:
        raise DictionaryError("DICTIONARY_INVALID")
    exact: dict[str, str] = {}
    forms: dict[str, str] = {}
    exact_lengths: set[int] = set()
    form_lengths: set[int] = set()
    exact_starts: set[str] = set()
    form_starts: set[str] = set()
    count = 0
    for digests, starts, category, word_forms, words in entries:
        count += 1
        if (type(category) is not str or category not in CATEGORIES or category in REVIEW_ONLY
                or type(words) is not int or not 1 <= words <= MAX_WORDS
                or (word_forms and words > MAX_FORM_WORDS) or not digests or not starts or count > MAX_ENTRIES):
            raise DictionaryError("DICTIONARY_INVALID")
        (form_starts if word_forms else exact_starts).update(starts)
        if word_forms:
            # Stems of different terms can coincide; the term listed first keeps the stem, so the
            # result is deterministic and the administrator's own order decides.
            for digest in digests:
                forms.setdefault(digest, category)
        else:
            for digest in digests:
                # One exact phrase with two categories would make the organization's statement ambiguous.
                if exact.get(digest, category) != category:
                    raise DictionaryError("DICTIONARY_CONFLICT")
                exact[digest] = category
        (form_lengths if word_forms else exact_lengths).add(words)
    compiled = []
    for pattern_id, category, expression in patterns:
        if category not in CATEGORIES or category in REVIEW_ONLY:
            raise DictionaryError("PATTERN_INVALID")
        compile_pattern(expression)
        compiled.append(CorporatePattern(pattern_id, category, expression))
    if len(compiled) > MAX_PATTERNS:
        raise DictionaryError("PATTERN_INVALID")
    canonical = repr((salt.hex(), sorted(exact.items()), sorted(forms.items()),
                      [(item.pattern_id, item.category, item.expression) for item in compiled]))
    return CorporateRules(salt, exact, forms, tuple(compiled), frozenset(exact_lengths), frozenset(form_lengths),
                          frozenset(exact_starts), frozenset(form_starts),
                          hashlib.sha256(canonical.encode("utf-8")).hexdigest())


_LAST = threading.local()


def iter_matches(rules: CorporateRules, text: str) -> tuple[tuple[int, int, str], ...]:
    """Every dictionary phrase in `text`: (start, end, category) on the original string.

    The recognizers of all dictionary categories read the same segment one after another, so the
    last result of each thread is reused for the same rules and text.
    """
    cached = getattr(_LAST, "value", None)
    if cached is not None and cached[0] is rules and cached[1] == text:
        return cached[2]
    result = tuple(_matches(rules, text))
    _LAST.value = (rules, text, result)
    return result


def _matches(rules: CorporateRules, text: str) -> Iterator[tuple[int, int, str]]:
    exact_lengths, form_lengths = rules.exact_lengths, rules.form_lengths
    longest = max((*exact_lengths, *form_lengths), default=0)
    if not longest:
        return
    tokens = _tokens(text)
    salt = rules.salt
    for index in range(len(tokens)):
        word = tokens[index][2]
        exact = bool(exact_lengths) and _digest(salt, "w:" + word) in rules.exact_starts
        forms = bool(form_lengths) and any(_digest(salt, "v:" + stem) in rules.form_starts for stem in _stems(word))
        if not (exact or forms):
            continue
        parts = [word]
        for count in range(1, longest + 1):
            if count > 1:
                if index + count - 1 >= len(tokens):
                    break
                gap = _gap(text[tokens[index + count - 2][1]:tokens[index + count - 1][0]])
                if gap is None:
                    break
                parts += [gap, tokens[index + count - 1][2]]
            start, end = tokens[index][0], tokens[index + count - 1][1]
            if exact and count in exact_lengths:
                category = rules.exact.get(phrase_digests(salt, parts, False)[0])
                if category is not None:
                    yield start, end, category
            if forms and count in form_lengths:
                for digest in phrase_digests(salt, parts, True):
                    category = rules.forms.get(digest)
                    if category is not None:
                        yield start, end, category
                        break


class DictionaryRecognizer(EntityRecognizer):
    """One Presidio recognizer per dictionary category, reading the original segment text."""

    def __init__(self, rules: CorporateRules, category: str, language: str) -> None:
        self.rules = rules
        self.rule = Rule(f"{DICTIONARY_PREFIX}{category.lower()}.v1", category, "(?!)", SCORE, priority=PRIORITY)
        super().__init__(supported_entities=[category], supported_language=language, name=self.rule.rule_id)

    def load(self) -> None:
        """Digests are prepared when the organization policy is loaded."""

    def analyze(
        self, text: str, entities: list[str], nlp_artifacts: NlpArtifacts | None = None
    ) -> list[RecognizerResult]:
        category = self.rule.entity_type
        if category not in entities:
            return []
        return [RecognizerResult(category, start, end, SCORE)
                for start, end, found in iter_matches(self.rules, text) if found == category]

    def to_evidence(self, result: RecognizerResult, view: DetectionText):
        from .detection import Evidence

        if (result.entity_type != self.rule.entity_type or type(result.start) is not int
                or type(result.end) is not int or not 0 <= result.start < result.end <= len(view.text)):
            raise ValueError
        start, end = view.source_range(result.start, result.end)
        return Evidence(result.entity_type, start, end, self.rule.rule_id, SCORE, Validation.CONTEXTUAL, PRIORITY)


def identifier_valid(identifier: object) -> bool:
    return type(identifier) is str and re.fullmatch(r"[a-z][a-z0-9_]{0,31}", identifier) is not None

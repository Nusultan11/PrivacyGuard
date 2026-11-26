"""Document consistency: a name found once is protected wherever the document repeats it (PR-12).

Statistical and rule recognizers read one segment at a time, so a name they found in one
paragraph can stay readable in another paragraph, a table cell, a slide title or a note of
the same document. This pass collects the PERSON and ORGANIZATION findings of a whole
document (anchors) and adds unconfirmed evidence wherever their text recurs:

- `surface`: the whole finding, with any run of blanks between its words;
- `parts`: also each capitalized word of a personal name (a surname or first name alone),
  with adjacent initials ("Абенов Н.", "J. Smith");
- `inflect`: also Russian and Kazakh case forms of those words and of an organization's last
  word ("Абеновым", "Абеновтың", "Қазақтелекомның"): a closed set of grammatical endings.

Matching ignores the Kazakh-specific letters and «ё» (a name written «Нұрлан» in one place and
«Нурлан» in another is the same name). A word that the document also writes in lower case is
an ordinary word (Will, Bank, Роза) and is never propagated alone. Nothing here depends on a
list of names: the anchors come from the document's own findings, and the evidence never
removes, shortens, or re-types another finding.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import regex

from .validation import Validation


REPEAT_RULE_ID = "document.repeat.v1"
REPEAT_SCORE = 0.5
MODES = ("off", "surface", "parts", "inflect", "surname")
# The mode the application runs; "off" until a mode qualifies (docs/quality/ml/7/plan.json).
REPEAT_MODE = "off"
CATEGORIES = ("PERSON", "ORGANIZATION")
# Bounds: one pass stays linear in the document and its compiled lists stay small.
MAX_ANCHORS = 5_000
MAX_ANCHOR_LENGTH = 100
MIN_PART = 3
REGEX_SECONDS = 2

# One code point to one code point, so offsets in the folded text are offsets in the source.
_FOLD = str.maketrans("әғқңөұүһіёӘҒҚҢӨҰҮҺІЁ", "агкноуухиеАГКНОУУХИЕ")
_WORD = regex.compile(r"[\p{L}\p{M}]+(?:['’-][\p{L}\p{M}]+)*")
_NAME_PART = regex.compile(r"\p{Lu}[\p{Ll}\p{M}]+(?:['’-]\p{Lu}?[\p{Ll}\p{M}]+)*")
_BLANKS = regex.compile(r"\s+")
_QUOTED = regex.compile(r"[«\"“]([^«»\"“”\r\n]{3,98})[»\"”]")
_CYRILLIC = regex.compile(r"\p{Cyrillic}")
# Case endings of Russian surnames and first names, and Kazakh case, plural and possessive
# endings (after folding), longest first. A stem keeps at least MIN_PART letters.
_RU_ENDINGS = ("ыми", "ами", "ого", "ому", "ой", "ым", "ом", "ем", "ей", "ую", "ых", "ах", "ам", "ою",
               "а", "у", "е", "ы", "и", "ю", "я")
_KK_ENDINGS = ("тын", "тин", "дын", "дин", "нын", "нин", "нда", "нде", "дан", "ден", "тан", "тен",
               "нан", "нен", "мен", "бен", "пен", "ка", "ке", "га", "ге", "на", "не", "ты", "ти",
               "ды", "ди", "ны", "ни", "да", "де", "та", "те", "ын", "ин", "н")
_ENDINGS = tuple(sorted(set(_RU_ENDINGS + _KK_ENDINGS), key=lambda item: (-len(item), item)))
_VOWEL_END = "аяеоуыиюй"
_INITIALS = r"(?:\p{Lu}\.[ \t]?){1,2}"


@dataclass(frozen=True, slots=True)
class Repeat:
    """Evidence a repeat adds: category and half-open source range."""

    entity_type: str
    start: int
    end: int


def fold(text: str) -> str:
    return text.translate(_FOLD)


class Anchors:
    """Compiled repeat patterns of one document (empty when nothing was found)."""

    def __init__(self, mode: str, surfaces: dict[str, set[str]], parts: dict[str, set[str]],
                 stems: dict[str, set[str]]) -> None:
        self.mode = mode
        self._patterns: list[tuple[str, regex.Pattern]] = []
        endings = "|".join(_ENDINGS)
        for entity in CATEGORIES:
            alternatives, lists = [], {}
            if surfaces.get(entity):
                alternatives.append(r"\L<surface>")
                lists["surface"] = sorted(surfaces[entity])
            if parts.get(entity):
                alternatives.append(r"\L<part>")
                lists["part"] = sorted(parts[entity])
            if stems.get(entity):
                alternatives.append(rf"\L<stem>(?:{endings})")
                lists["stem"] = sorted(stems[entity])
            if not alternatives:
                continue
            body = "|".join(alternatives)
            if entity == "PERSON" and mode in {"parts", "inflect"}:
                body = rf"(?:{_INITIALS})?(?:{body})(?:[ \t]{_INITIALS})?"
            pattern = regex.compile(rf"(?<![\w@'’-])(?:{body})(?![\w@'’-])", regex.VERSION0, **lists)
            self._patterns.append((entity, pattern))

    def __bool__(self) -> bool:
        return bool(self._patterns)

    def find(self, text: str) -> list[Repeat]:
        """Every recurrence in one segment text; a regex timeout propagates (SR-12)."""
        if not self._patterns or not text:
            return []
        folded = fold(_spaces(text))
        found = []
        for entity, pattern in self._patterns:
            for match in pattern.finditer(folded, overlapped=True, timeout=REGEX_SECONDS):
                start, end = match.span()
                while end > start and text[end - 1] in " \t":
                    end -= 1
                if start < end:
                    found.append(Repeat(entity, start, end))
        return found


def _spaces(text: str) -> str:
    """Blanks of every kind as a plain space (same length), so a surface matches across them."""
    return "".join(" " if char.isspace() and char not in "\r\n" else char for char in text)


def _surface_key(value: str) -> str:
    return fold(_BLANKS.sub(" ", value.strip()))


def anchors(found: Iterable[tuple[str, Iterable[tuple[str, int, int]]]], mode: str = REPEAT_MODE) -> Anchors:
    """Anchors from (segment text, [(category, start, end), ...]) of a whole document.

    The caller passes only findings whose evidence is not ambiguous or invalid.
    """
    if mode not in MODES:
        raise ValueError
    surfaces: dict[str, set[str]] = {entity: set() for entity in CATEGORIES}
    parts: dict[str, set[str]] = {entity: set() for entity in CATEGORIES}
    stems: dict[str, set[str]] = {entity: set() for entity in CATEGORIES}
    if mode == "off":
        return Anchors(mode, surfaces, parts, stems)
    lower: set[str] = set()
    texts = []
    count = 0
    for text, spans in found:
        texts.append(text)
        for entity, start, end in spans:
            if entity not in CATEGORIES:
                continue
            value = text[start:end]
            key = _surface_key(value)
            if not 2 <= len(key) <= MAX_ANCHOR_LENGTH or not any(char.isupper() for char in key):
                continue
            count += 1
            if count > MAX_ANCHORS:
                break
            if mode == "surname":
                words = key.split()
                if (entity == "PERSON" and 2 <= len(words) <= 3 and len(words[-1]) >= MIN_PART
                        and all(_NAME_PART.fullmatch(word) and all(
                            _CYRILLIC.fullmatch(char) for char in word if char.isalpha()
                        ) for word in words)):
                    parts[entity].add(words[-1])
                continue
            surfaces[entity].add(key)
            if mode == "surface":
                continue
            words = _NAME_PART.findall(key)
            if entity == "PERSON":
                parts[entity].update(word for word in words if len(word) >= MIN_PART)
            if mode == "inflect":
                bare = key.rstrip("»\"”")
                chosen = words if entity == "PERSON" else words[-1:] if bare.endswith(tuple(words[-1:])) else []
                for word in chosen:
                    if len(word) < MIN_PART + 1 or not _CYRILLIC.search(word):
                        continue
                    stem = word[:-1] if word[-1] in _VOWEL_END else word
                    if len(stem) >= MIN_PART:
                        stems[entity].add(stem)
            for quoted in _QUOTED.findall(value):
                core = _surface_key(quoted)
                if entity == "ORGANIZATION" and any(char.isupper() for char in core):
                    parts[entity].add(core)
    if mode != "surface":
        for text in texts:
            lower.update(word for word in _WORD.findall(fold(text)) if word[0].islower())
        lowered = {word.lower() for word in lower}
        for entity in CATEGORIES:
            parts[entity] = {part for part in parts[entity] if " " in part or part.lower() not in lowered}
            stems[entity] = {stem for stem in stems[entity]
                             if not any((stem + ending).lower() in lowered for ending in ("",) + _ENDINGS)}
    return Anchors(mode, surfaces, parts, stems)


def repeats(texts: Sequence[str], found: Sequence[Iterable[tuple[str, int, int]]],
            mode: str = REPEAT_MODE) -> list[list[Repeat]]:
    """Recurrences per segment for one document (texts and their findings in the same order)."""
    compiled = anchors(zip(texts, found, strict=True), mode)
    return [compiled.find(text) for text in texts]


ANCHOR_VALIDATIONS = frozenset({
    Validation.CHECKSUM_VALID, Validation.STRUCTURE_VALID, Validation.CONTEXTUAL, Validation.FORMAT_ONLY,
})

"""Names that one element of a document cannot show alone (`doc.*` rules).

`recover_split_names` joins the edges of two neighbouring elements: a name wrapped over a line, or a
value whose label stands in the previous cell. `propagate_names` finds the persons and organizations
of the whole document wherever they repeat: exactly, in capitals, inflected, without their legal form,
by a short form or acronym the document defines, or with initials. Every range added here is
unconfirmed, keeps exact offsets of its own element and never overlaps a finding already there.
"""

import re
from dataclasses import replace

from .detection import _KK_GENERIC_ORG, _KK_TYPE_AFTER, _OPEN_QUOTE, Evidence, Finding
from .detection_ner import KAZAKH_LETTERS
from .document_ir import DocumentIR, ElementType, Path
from .linking import _ORG_ENDINGS, LEGAL_FORMS, _org_stems, _same_org_word, _same_word, _stems
from .policies import Action, PolicyContext, PolicyDecision, PolicyEngine, Profile, _decide_span, strictest
from .segments import Segment
from .validation import Validation

__all__ = ["propagate_names", "recover_split_names"]

Planned = list[tuple[Path, PolicyDecision]]
_WORD = re.compile(r"[^\W\d_]+(?:[-‐‑–][^\W\d_]+)*")
_ANCHOR = re.compile(r"\w+")
_CYRILLIC = re.compile(r"[\u0400-\u04ff]")
_DASH = re.compile(r"[‐‑–]")
_MAX_NAMES, _MAX_TEMPLATES, _MAX_BRANDS = 4096, 1024, 512
# Leading / trailing Cyrillic corporate legal form on an unquoted organization name
# (e.g. "ТОО Береке Агро" or "Береке Агро ЖШС") so later mentions without the legal form remain protected.
_LEADING_CYR_LEGAL = re.compile(
    r"^(?:ТОО|ООО|АО|ПАО|ОАО|ЗАО|НАО|ЖШС|АҚ|ИП|ГУ|КГУ|РГП|ГКП|ФГУП|МУП|КММ|МКК|РМҚК)\s+"
)
_TRAILING_CYR_LEGAL = re.compile(
    r"\s+(?:ЖШС|АҚ|ҚБ|ҚҚ|ҰАҚ|КММ|МКК|РМҚК|ТОО|ООО|АО|ПАО|ОАО|ЗАО|НАО|ИП|ГУ|КГУ|РГП|ГКП)"
    r"(?:[-‐‑–][а-яёәғқңөұүһі]{1,6})?\Z"
)
_BRAND_STOP = frozenset("""
қазақстан республика мемлекет астана алматы шымкент россия москва ақш сша еуропа
кодекс шарт келісім ереже қағида бұйрық шешім қаулы тарап тараптар холдинг топ тобы
""".split())
# Trailing corporate legal suffix on an English/international organization name (e.g. "Acme Systems, Inc.")
# so later mentions that omit the suffix ("Acme Systems") remain protected consistently in long contracts.
_TRAILING_LEGAL_SUFFIX = re.compile(
    r",?\s+(?:Inc\.?|Incorporated|Corp\.?|Corporation|Ltd\.?|Limited|LLC|L\.L\.C\.|LLP|L\.L\.P\.|LP|L\.P\.|PLC|GmbH|AG|S\.A\.|B\.V\.|N\.V\.|Co\.?)\Z",
    re.IGNORECASE,
)
_QUOTED_CORE = re.compile(r"[«\"“„]([^«»\"“”„\r\n]{4,120})[»\"”“]")
# A short form defined in parentheses or appositive clause right after a name:
# 'IPC International, Inc. ("IPC")', "Army Corps of Engineers (Corps)",
# «ТОО «Береке Агро» (далее — «Береке»)», «АҚ «ҚазМұнайГаз» (бұдан әрі – «ҚМГ»)»,
# 'Acme Corp., hereinafter referred to as "ACME"' (detection.v21, expanded in detection.v30).
_DEFINED_SHORT = re.compile(
    r"[ \t]*(?:"
    r"\([ \t]*(?:(?:(?:именуем(?:ое|ый|ая)[ \t]+)?далее|бұдан[ \t]+әрі|hereinafter|herein|collectively|together)"
    r"(?:[ \t]+(?:по[ \t]+тексту|мәтін[ \t]+бойынша|referred[ \t]+to[ \t]+(?:herein[ \t]+)?as|called))?[ \t]*[-–—:,]?[ \t]*|"
    r"referred[ \t]+to[ \t]+(?:herein[ \t]+)?as[ \t]*|"
    r"the[ \t]+)?[«\"“'‘]?(?P<short>[^()«»\"“”'‘’\r\n]{2,40}?)[»\"”'’]?[ \t]*\)"
    r"|,[ \t]*(?:(?:именуем(?:ое|ый|ая)[ \t]+)?далее|бұдан[ \t]+әрі|hereinafter)"
    r"(?:[ \t]+(?:по[ \t]+тексту|мәтін[ \t]+бойынша|referred[ \t]+to[ \t]+(?:herein[ \t]+)?as))?[ \t]*[-–—:,]?[ \t]*"
    r"[«\"“'‘](?P<short_clause>[^()«»\"“”'‘’\r\n]{2,40}?)[»\"”'’]"
    r")",
    re.IGNORECASE,
)
# Label-only cell/line preceding an adjacent value element (e.g. table row: ["ИИН:", "850101300015"]
# or ["Договор №", "47/2026"] or ["Контрагент:", "Береке Агро"]).
_FIELD_LABEL_CUE = re.compile(
    r"^\s*(?:ИИН|БИН|ЖСН|БСН|ИНН|ОГРН|БИК|СНИЛС|КПП|ИИК|IBAN|Р/с|Расч[её]тный\s+сч[её]т|"
    r"Телефон|Тел\.?|Phone|Tel\.?|E-?mail|Почта|Эл\.?\s*почта|"
    r"ФИО|Ф\.И\.О\.|Заявитель|Подписант|Контактное\s+лицо|Ответственное\s+лицо|Аты-жөні|"
    r"Контрагент|Организация|Поставщик|Заказчик|Подрядчик|Работодатель|Жеткізуші|Мердігер|"
    r"Адрес|Мекенжай|Address|Договор|Контракт|Шарт|Contract|Agreement|Паспорт|Passport|Дело|Іс|Case)"
    r"(?:\s*(?:№|No\.?|#))?\s*:?\s*$",
    re.IGNORECASE,
)
_FRAGMENT_LEGAL_END = re.compile(
    r"(?:ТОО|ООО|АО|ПАО|ОАО|ЗАО|НАО|ЖШС|АҚ|ИП|ГУ|КГУ|РГП|ГКП|Mr\.|Mrs\.|Ms\.|Dr\.|Prof\.|ул\.|пр\.|д\.)\s*$"
)
_FRAGMENT_MAX_CHECKS = 512
_FRAGMENT_WINDOW = 120
# Role and generic nouns are defined terms, not names: protecting "Company" or «Заказчик» everywhere
# would hide ordinary words.
_GENERIC_SHORT = frozenset("""
company corporation corp bank group trust fund partnership agency department board court service office
commission authority association society union institute university council committee government state city
county plaintiff plaintiffs defendant defendants debtor debtors petitioner respondent appellant appellee buyer
seller lender borrower licensor licensee supplier customer client contractor subcontractor employer employee
parent subsidiary party parties agreement contract the
общество компания банк фонд заказчик исполнитель поставщик покупатель продавец арендатор арендодатель
подрядчик субподрядчик работодатель работник сторона стороны договор учреждение предприятие организация
серіктестік компания тапсырыс беруші орындаушы жеткізуші тараптар шарт мекеме кәсіпорын қоғам
""".split())


_ACRONYM_FILLERS = frozenset("және мен бен пен мен немесе и или по в на для of and the for in on at de".split())
# Head words of organization names (prefixes of the case-folded last word), Kazakh, Russian, English.
_ORG_HEADS = tuple("""
ұйым одақ қор банк агенттіг агенттік комитет министрліг министрлік кеңес орталығ орталық институт университет
корпорац компания бірлестіг бірлестік ассоциац палата қызмет партия академия федерац кәсіпорн кәсіпорын
организац союз фонд агентств министерств совет центр корпорац компани объединени ассоциац палат служб парти
академи федерац предприяти
organization organisation union fund bank agency committee ministry council centre center institute
university corporation company association chamber service party academy federation
""".split())
# A name defined with its acronym in brackets right after it: «Экономикалық ынтымақтастық ұйымы (ЭЫҰ)»,
# «Организация экономического сотрудничества (ОЭС)». Both are organizations when the acronym spells the
# initials of the name's last words and the name ends with an organization head word (detection.v33).
_DEFINED_ACRONYM = re.compile(r"(?P<name>(?:[^\W\d_][\w’'-]*[ \t]+){1,9}?[^\W\d_][\w’'-]*)[ \t]*\([ \t]*"
                              r"(?P<acronym>[^\W\d_a-zа-яәғқңөұүһі]{2,8})[ \t]*\)")
_KAZAKH_HYPHEN_CASE = re.compile(r"[-‐‑–](?:ның|нің|дың|дің|тың|тің|ға|ге|қа|ке|на|не|да|де|та|те|"
                                 r"дан|ден|тан|тен|нан|нен|мен|бен|пен|ны|ні|ды|ді|ты|ті|дағы|дегі|тағы|тегі)(?![^\W\d_])")
# A one-word organization core followed by a territorial noun names the place, not the organization:
# the newspaper «"Қарқаралы" газеті» repeats as «Қарқаралы ауданының» (detection.v34).
_KAZAKH_TERRITORY_AFTER = re.compile(r"[ \t\u00a0]+(?:аудан|қала|облыс|ауыл|кент|өңір|шағынаудан|ауылдық|қалалық|"
                                     r"аудандық|облыстық|селолық|ауданы|қаласы|облысы|ауылы|кенті)\w*", re.IGNORECASE)


def _defined_acronyms(text: str):
    """(name start, name end, acronym start, acronym end) of every acronym defined after a name."""
    if "(" not in text:
        return
    for match in _DEFINED_ACRONYM.finditer(text):
        acronym = match["acronym"]
        if not acronym.isupper():
            continue
        words = list(re.finditer(r"[^\W\d_][\w’'-]*", match["name"]))
        content = [w for w in words if w.group(0).casefold() not in _ACRONYM_FILLERS]
        if len(content) < len(acronym):
            continue
        tail = content[-len(acronym):]
        if "".join(w.group(0)[0].upper() for w in tail) != acronym:
            continue
        head = (tail[-1].group(0).casefold(), tail[0].group(0).casefold())  # Kazakh: last; Russian, English: first
        if not any(word.startswith(_ORG_HEADS) for word in head) or not tail[0].group(0)[0].isupper():
            continue
        base = match.start("name")
        yield base + tail[0].start(), base + tail[-1].end(), match.start("acronym"), match.end("acronym")


def _short_form(value: str, short: str) -> bool:
    """A defined short form of `value`: its own words in order, or the initials of its capitalised
    words ("Immigration and Naturalization Service" → INS, "ҚазМұнайГаз" → ҚМГ)."""
    short = short.strip()
    if (not short or short.casefold() in _GENERIC_SHORT or not short[0].isupper()
            or not any(char.isalpha() for char in short)):
        return False
    words = re.findall(r"[^\W\d_][\w’'.&-]*", value)
    parts = short.split()
    words_cf = [w.casefold() for w in words]
    parts_cf = [p.casefold() for p in parts]
    if parts_cf and any(parts_cf == words_cf[i:i + len(parts_cf)] for i in range(len(words_cf) - len(parts_cf) + 1)):
        return len(parts_cf) < len(words_cf)
    if 2 <= len(short) <= 8 and short.isupper() and short.isalpha():
        initials = "".join(word[0].upper() for word in words if word[0].isupper())
        if short in initials:
            return True
        # Kazakh and Russian names keep later words in lower case: «Еуропадағы қауіпсіздік және
        # ынтымақтастық ұйымы» → ЕҚЫҰ (detection.v33).
        content = "".join(word[0].upper() for word in words if word.casefold() not in _ACRONYM_FILLERS)
        if short in content:
            return True
        # Handle camelCase compound names like "ҚазМұнайГаз" -> "ҚМГ" or "КазТрансОйл" -> "КТО"
        caps = "".join(ch for word in words if not word.isupper() for ch in word if ch.isupper())
        if short in caps:
            return True
    return False


def _same_container(left_path: Path, right_path: Path) -> bool:
    """Whether two consecutive elements belong to the same structural container (same page/body/table row)."""
    if len(left_path) != len(right_path):
        return False
    return left_path[:-1] == right_path[:-1]


def _needs_fragment_check(left_text: str, right_text: str) -> tuple[bool, bool]:
    """Return (check_straddle, check_label_value) for consecutive elements."""
    ls = left_text.rstrip()
    rs = right_text.lstrip()
    if not ls or not rs:
        return False, False
    # Check 2: short field label in left element, value in right element.
    if len(ls) <= 48 and _FIELD_LABEL_CUE.match(ls):
        return False, True
    # Check 1: unclosed quote at end of left + closing quote near start of right.
    tail = ls[-_FRAGMENT_WINDOW:]
    head = rs[:_FRAGMENT_WINDOW]
    unclosed_quote = (
        (tail.count("«") > tail.count("»") and "»" in head)
        or (tail.count('"') % 2 == 1 and '"' in head)
        or (tail.count("“") > tail.count("”") and "”" in head)
    )
    if unclosed_quote:
        return True, False
    # Trailing legal form or honorific at end of left + capitalized/quoted start in right.
    if _FRAGMENT_LEGAL_END.search(tail) and (rs[0].isupper() or rs[0] in '«"“'):
        return True, False
    return False, False


def _extend_quoted_kk_type(text: str, pos: int, end: int, has_kk: bool) -> tuple[int, int]:
    """If a propagated organization brand sits inside matching quotes followed by a Kazakh
    organization type phrase («Бәйтерек» ұлттық инвестициялық холдингінің), cover the whole name."""
    if not has_kk or pos <= 0 or end >= len(text):
        return pos, end
    opener = text[pos - 1]
    closer = _OPEN_QUOTE.get(opener)
    if closer is None or text[end] != closer:
        return pos, end
    m = _KK_TYPE_AFTER.match(text[end + 1:end + 200])
    if m is not None:
        return pos - 1, end + 1 + m.end()
    return pos, end


def _extract_person_initials(val: str) -> list[tuple[str, str]]:
    """For a 3-word Cyrillic/Kazakh full name ('Иванов Иван Петрович' or 'Әлихан Нұрланұлы Сәрсенов'),
    return [(surname_key, form), ...] for conservative initialed-name propagation."""
    words = [w for w in val.split() if w and w[0].isupper() and w.isalpha()]
    if len(words) != 3 or not _CYRILLIC.search(val):
        return []
    # Heuristic: if word[2] ends with Russian/Kazakh patronymic marker -> Surname Given Patronymic
    w0, w1, w2 = words
    if re.search(r"(?:ович|евич|овна|евна|ұлы|қызы|улы|кызы)[а-яёәғқңөұүһі]{0,3}\Z", w2, re.IGNORECASE):
        surname, i1, i2 = w0, w1[0], w2[0]
    elif re.search(r"(?:ович|евич|овна|евна|ұлы|қызы|улы|кызы)[а-яёәғқңөұүһі]{0,3}\Z", w1, re.IGNORECASE):
        surname, i1, i2 = w2, w0[0], w1[0]
    else:
        return []
    if len(surname) < 4:
        return []
    key = surname.casefold()
    return [
        (key, f"{i1}.{i2}. {surname}"),
        (key, f"{i1}. {i2}. {surname}"),
        (key, f"{surname} {i1}.{i2}."),
        (key, f"{surname} {i1}. {i2}."),
    ]


def _title_variant(val: str) -> str | None:
    """Convert an ALL-CAPS multi-word name ('ACME TECHNOLOGIES') to Title Case ('Acme Technologies')."""
    if not (val.isupper() and any(ch.isalpha() for ch in val)):
        return None
    titled = " ".join(w[0].upper() + w[1:].lower() if w and w[0].isalpha() else w for w in val.split())
    return titled if titled != val else None


class _Additions:
    """New findings of one element; a range over an existing finding is left out."""

    def __init__(self, element, decision: PolicyDecision, profile: Profile, context: PolicyContext) -> None:
        self._segment_id = element.segment.segment_id
        self._decision, self._profile, self._context = decision, profile, context
        self._occupied = [(span.finding.start, span.finding.end) for span in decision.spans]
        self._spans: list = []

    def add(self, entity: str, start: int, end: int, rule: str, score: float = 0.65,
            validation: Validation = Validation.CONTEXTUAL, priority: int = 1) -> None:
        if start >= end or any(left < end and start < right for left, right in self._occupied):
            return
        evidence = Evidence(entity, start, end, rule, score, validation, priority)
        finding = Finding(self._segment_id, start, end, (evidence,), False)
        self._spans.append(_decide_span(finding, self._profile, self._context))
        self._occupied.append((start, end))

    def decision(self) -> PolicyDecision:
        if not self._spans:
            return self._decision
        prior = self._decision
        spans = tuple(sorted((*prior.spans, *self._spans), key=lambda span: (span.finding.start, span.finding.end)))
        return replace(prior, action=strictest(span.action for span in spans),
                       reasons=tuple(sorted({*prior.reasons, *(r for span in self._spans for r in span.reasons)})),
                       report=replace(prior.report, findings=tuple(span.finding for span in spans)), spans=spans)


# Names split between two elements -----------------------------------------------------------------

def _joinable(element, decision: PolicyDecision) -> bool:
    return (decision.action is not Action.BLOCK and decision.report is not None
            and element.element_type is not ElementType.METADATA and element.locator.path[-1] != "formula_cache")


def _skip_spaces(text: str, start: int, end: int) -> int:
    while start < end and text[start].isspace():
        start += 1
    return start


def recover_split_names(document: DocumentIR, planned: Planned, *, policy: PolicyEngine, profile: Profile,
                        context: PolicyContext, language: str) -> Planned:
    """Recover entities split across consecutive elements: unclosed quotes, legal-form line wraps
    (`doc.fragment.v1`) and a label in the previous cell (`doc.context.v1`)."""
    updated = list(planned)
    checks = 0
    for index, (left, right) in enumerate(zip(document.elements, document.elements[1:])):
        if checks >= _FRAGMENT_MAX_CHECKS:
            break
        (left_path, left_decision), (right_path, right_decision) = updated[index:index + 2]
        if (not _joinable(left, left_decision) or not _joinable(right, right_decision)
                or not _same_container(left_path, right_path)):
            continue
        left_text, right_text = left.segment.text, right.segment.text
        straddle, label = _needs_fragment_check(left_text, right_text)
        if not (straddle or label):
            continue
        checks += 1
        left_offset = max(0, len(left_text) - _FRAGMENT_WINDOW)
        tail = left_text[left_offset:]
        if label:
            stripped = tail.rstrip()
            if stripped.endswith(":") and len(stripped) >= 2 and stripped[-2] in "№#.":
                tail = stripped[:-1]
        try:
            probe = policy.evaluate(
                Segment(segment_id=f"frag:{index}", text=f"{tail} {right_text[:_FRAGMENT_WINDOW]}"),
                profile=profile, context=context, language=language, structured=False,
            )
        except Exception:
            continue
        if probe.action is Action.BLOCK:
            continue
        right_origin = len(tail) + 1  # Offset of the right element in the joined text.
        left_new = _Additions(left, left_decision, profile, context)
        right_new = _Additions(right, right_decision, profile, context)
        for span in probe.spans:
            finding = span.finding
            if finding.end <= right_origin:
                continue
            end = min(len(right_text), finding.end - right_origin)
            start = _skip_spaces(right_text, max(0, finding.start - right_origin), end)
            if label:
                right_new.add(finding.entity_type, start, end, "doc.context.v1", finding.score, finding.validation,
                              finding.evidence[0].priority if finding.evidence else 1)
            elif finding.start < right_origin - 1:
                left_new.add(finding.entity_type, left_offset + finding.start, len(left_text.rstrip()), "doc.fragment.v1")
                right_new.add(finding.entity_type, start, end, "doc.fragment.v1")
        updated[index] = left_path, left_new.decision()
        updated[index + 1] = right_path, right_new.decision()
    return updated


# Repeats of the document's names -------------------------------------------------------------------

def _fold(word: str) -> str:
    return word.casefold().replace("ё", "е")


def _generic(word: str) -> bool:
    fold = _fold(word)
    return (fold in _GENERIC_SHORT or fold in _BRAND_STOP or fold in LEGAL_FORMS
            or bool(_KK_GENERIC_ORG.fullmatch(word)))


def _capitalized(words: list[str]) -> bool:
    return all(word[0].isupper() for word in words if word[0].isalpha())


class _Names:
    """Persons and organizations of one document, indexed so that an element is compared only with the
    names whose first word it contains."""

    def __init__(self) -> None:
        self._surfaces: dict[str, str] = {}
        self._acronyms: set[str] = set()
        """Surfaces first seen as a defined acronym or its name (`doc.acronym.v1`)."""
        self._templates: dict[tuple[tuple[str, bool], ...], str] = {}
        """Inflected multi-word names: ((folded word, must be capitalized), …) → category."""
        self._brands: set[str] = set()
        """One-word organization names from quotes, legal forms or definitions («КаР-Тел» → «Кар-Тел-ге»)."""
        self._brand_stems: dict[str, set[str]] = {}
        self._initials: dict[str, set[str]] = {}
        self._surname_owners: dict[str, set[str]] = {}

    # Collecting

    def _add(self, surface: str, entity: str) -> None:
        self._surfaces.setdefault(surface, entity)

    def _add_brand(self, core: str) -> None:
        core = core.strip(" «»\"“”'‘’,.")
        # ALL-CAPS acronyms stay exact and case-sensitive, so "INS" never matches "Ins...".
        if (len(self._brands) >= _MAX_BRANDS or len(core) < 4 or " " in core or "\t" in core or core.isupper()
                or not any(char.isupper() for char in core) or _generic(core)):
            return
        fold = _DASH.sub("-", _fold(core))
        self._brands.add(fold)
        if _CYRILLIC.search(core) and "-" not in fold and len(fold) >= 5:
            for stem in _long_stems(_org_stems(fold)):
                self._brand_stems.setdefault(stem, set()).add(fold)

    def _add_template(self, phrase: str, entity: str) -> None:
        words = _WORD.findall(phrase)
        if not _CYRILLIC.search(phrase) or not 2 <= len(words) <= 10:
            return
        first = words[0]
        if (not first[0].isupper()
                or len(first) < 4 and not (len(first) >= 2 and first.isupper() and len(phrase) >= 6)
                or entity == "PERSON" and not all(word[0].isupper() for word in words)
                or entity == "ORGANIZATION" and all(_generic(word) for word in words)):
            return
        self._templates.setdefault(tuple((_fold(word), word[0].isupper()) for word in words), entity)

    def learn(self, text: str, decision: PolicyDecision) -> None:
        """Remember the names found in one element and the short forms defined next to them."""
        for name_start, name_end, acronym_start, acronym_end in _defined_acronyms(text):
            name = text[name_start:name_end]
            for surface in (name, text[acronym_start:acronym_end]):
                if surface not in self._surfaces:
                    self._add(surface, "ORGANIZATION")
                    self._acronyms.add(surface)
            self._add_template(name, "ORGANIZATION")
        for span in decision.spans:
            entity = span.finding.entity_type
            if entity not in ("PERSON", "ORGANIZATION"):
                continue
            value = text[span.finding.start:span.finding.end].strip()
            self._learn_spellings(value, entity)
            if entity == "PERSON":
                for surname, form in _extract_person_initials(value):
                    self._surname_owners.setdefault(surname, set()).add(value.casefold())
                    self._initials.setdefault(surname, set()).add(form)
            defined = _DEFINED_SHORT.match(text, span.finding.end)
            if defined:
                self._learn_short_form(value, (defined["short"] or defined["short_clause"] or "").strip(), entity)
            if entity == "ORGANIZATION":
                self._learn_cores(value)

    def _learn_spellings(self, value: str, entity: str) -> None:
        if len(value) < 6 or len(value.split()) < 2:
            return
        self._add(value, entity)
        self._add_template(value, entity)
        self._add(value.upper(), entity)
        if titled := _title_variant(value):
            self._add(titled, entity)
            self._add_template(titled, entity)

    def _learn_short_form(self, value: str, short: str, entity: str) -> None:
        if not short or not _short_form(value, short):
            return
        self._add(short, entity)
        if entity == "ORGANIZATION":
            self._add_brand(short)
            self._add_template(short, entity)
        if len(short) >= 4:
            self._add(short.upper(), entity)

    def _learn_cores(self, value: str) -> None:
        """An organization without its quotes or legal form: later mentions usually drop them."""
        entity = "ORGANIZATION"
        for core in _QUOTED_CORE.findall(value):  # «Береке Агро» of «ТОО «Береке Агро»»
            core = core.strip()
            if 4 <= len(core) < len(value) and any(char.isupper() for char in core) and not _generic(core):
                self._add(core, entity)
                self._add_brand(core)
                self._add_template(core, entity)
                if len(core) >= 6:
                    self._add(core.upper(), entity)
        for legal_form in (_LEADING_CYR_LEGAL, _TRAILING_CYR_LEGAL):  # "Береке Агро ЖШС-нің"
            core = legal_form.sub("", value).strip(" «»\"“”,")
            if not core or core == value or _generic(core):
                continue
            words = core.split()
            if len(words) >= 2 and len(core) >= 6 and _capitalized(words):
                self._add(core, entity)
                self._add_template(core, entity)
                self._add(core.upper(), entity)
            elif len(words) == 1 and len(core) >= 4 and core[0].isupper():
                self._add(core, entity)
                self._add_brand(core)
        core = _TRAILING_LEGAL_SUFFIX.sub("", value).strip(" ,")  # "Acme Systems, Inc."
        words = core.split()
        if not core or core == value or _generic(core) or not _capitalized(words):
            return
        brand = len(words) == 1 and len(core) >= 5 and core.isalpha()
        if brand or len(words) >= 2 and len(core) >= 6:
            self._add(core, entity)
            if brand:
                self._add_brand(core)
            self._add(core.upper(), entity)
            if titled := _title_variant(core):
                self._add(titled, entity)

    def index(self) -> bool:
        """Finish collecting; False when the document has no name to repeat."""
        for surname, forms in self._initials.items():
            if len(self._surname_owners[surname]) == 1:  # An ambiguous surname names nobody.
                for form in forms:
                    self._add(form, "PERSON")
        self._by_anchor: dict[str, list[tuple[str, str]]] = {}
        self._unanchored: list[tuple[str, str]] = []
        for surface in sorted(self._surfaces, key=len, reverse=True)[:_MAX_NAMES]:
            anchor = _ANCHOR.search(surface)
            group = self._unanchored if anchor is None else self._by_anchor.setdefault(anchor.group(0), [])
            group.append((surface, self._surfaces[surface]))
        self._by_stem: dict[str, list[tuple[tuple[tuple[str, bool], ...], str]]] = {}
        for template, entity in list(self._templates.items())[:_MAX_TEMPLATES]:
            first, capitalized = template[0]
            stems = _long_stems(_org_stems(first) if entity == "ORGANIZATION" else _stems(first))
            if not stems and capitalized and len(first) >= 2:
                stems = [first]
            for stem in stems:
                self._by_stem.setdefault(stem, []).append((template, entity))
        return bool(self._surfaces or self._templates or self._brands)

    # Finding: (category, start, end, rule) candidates of one element, the longest names first

    def repeats(self, text: str):
        kazakh = not KAZAKH_LETTERS.isdisjoint(text)
        yield from self._exact(text, kazakh)
        inflected = bool(self._by_stem and _CYRILLIC.search(text))
        if not inflected and not self._brands:
            return
        words = list(_WORD.finditer(text))
        for index, match in enumerate(words):
            word = match.group(0)
            if not word[0].isupper():
                continue
            fold = _fold(word)
            if inflected and (len(word) >= 4 or len(word) >= 2 and word.isupper()):
                found = self._inflected(text, words, index, fold)
                if found is not None:
                    yield found
                    continue
            if len(word) >= 4 and self._is_brand(word, fold):
                end = _with_case_ending(text, match.end())
                if not _KAZAKH_TERRITORY_AFTER.match(text, end):
                    yield "ORGANIZATION", *_extend_quoted_kk_type(text, match.start(), end, kazakh), "doc.repeat.v1"

    def _exact(self, text: str, kazakh: bool):
        candidates = list(self._unanchored)
        for anchor in dict.fromkeys(_ANCHOR.findall(text)):
            candidates.extend(self._by_anchor.get(anchor, ()))
        candidates.sort(key=lambda item: len(item[0]), reverse=True)
        for surface, entity in candidates:
            rule = "doc.acronym.v1" if surface in self._acronyms else "doc.repeat.v1"
            start = text.find(surface)
            while start != -1:
                end = start + len(surface)
                if not _word_char(text, start - 1) and not _word_char(text, end):
                    if entity != "ORGANIZATION":
                        yield entity, start, end, rule
                    else:
                        end = _with_case_ending(text, end)
                        if " " in surface or not _KAZAKH_TERRITORY_AFTER.match(text, end):
                            yield entity, *_extend_quoted_kk_type(text, start, end, kazakh), rule
                start = text.find(surface, start + 1)

    def _inflected(self, text: str, words: list, index: int, fold: str):
        """The longest inflected name that starts at the word `index`, or None."""
        candidates = dict.fromkeys(pair for stem in _org_stems(fold) | {fold} for pair in self._by_stem.get(stem, ()))
        for template, entity in sorted(candidates, key=lambda item: len(item[0]), reverse=True):
            part = words[index:index + len(template)]
            same = _same_org_word if entity == "ORGANIZATION" else _same_word
            if (len(part) < len(template)
                    or not all(_name_gap(text[a.end():b.start()]) for a, b in zip(part, part[1:]))
                    or not all((word.group(0)[0].isupper() or not capitalized) and same(_fold(word.group(0)), wanted)
                               for word, (wanted, capitalized) in zip(part, template))):
                continue
            start, end = part[0].start(), part[-1].end()
            if entity == "ORGANIZATION":
                closer = _OPEN_QUOTE.get(text[start - 1]) if start else None
                if closer is not None and closer in text[start:end]:
                    start -= 1
                end = _with_case_ending(text, end)
            return entity, start, end, "doc.repeat.v1"
        return None

    def _is_brand(self, word: str, fold: str) -> bool:
        """A case variant, hyphen-inflected or morphologically inflected repeat of a one-word name."""
        fold = _DASH.sub("-", fold)
        if fold in self._brands:
            return True
        if "-" in fold:
            head, ending = fold.rsplit("-", 1)
            return head in self._brands and ending in _ORG_ENDINGS
        return bool(self._brand_stems and _CYRILLIC.search(word)) and any(
            _same_org_word(fold, brand) for stem in _org_stems(fold) for brand in self._brand_stems.get(stem, ()))


def _long_stems(stems) -> list[str]:
    return [stem for stem in stems if len(stem) >= 4 and not stem.startswith("§")]


def _word_char(text: str, index: int) -> bool:
    return 0 <= index < len(text) and (text[index].isalnum() or text[index] == "_")


def _name_gap(gap: str) -> bool:
    return 0 < len(gap) <= 5 and all(char in " \t\u00a0-–—«»\"“”" for char in gap)


def _with_case_ending(text: str, end: int) -> int:
    """«ЕҚЫҰ-ның»: the case ending belongs to the name."""
    ending = _KAZAKH_HYPHEN_CASE.match(text, end)
    return end if ending is None else ending.end()


def propagate_names(document: DocumentIR, planned: Planned, *, profile: Profile, context: PolicyContext) -> Planned:
    """Add the missed repeats of every PERSON and ORGANIZATION found anywhere in the document."""
    names = _Names()
    for element, (_, decision) in zip(document.elements, planned, strict=True):
        if decision.action is not Action.BLOCK and decision.report is not None:
            names.learn(element.segment.text, decision)
    if not names.index():
        return planned
    updated = []
    for element, (path, decision) in zip(document.elements, planned, strict=True):
        if _joinable(element, decision):
            additions = _Additions(element, decision, profile, context)
            for entity, start, end, rule in names.repeats(element.segment.text):
                additions.add(entity, start, end, rule)
            decision = additions.decision()
        updated.append((path, decision))
    return updated

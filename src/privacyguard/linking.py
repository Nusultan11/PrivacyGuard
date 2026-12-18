"""Which protected values of one document name the same person, organization or term.

Labels number entities, not spellings: «Иванова Анна Викторовна» and «Ивановой Анной Викторовной»
become [ИМЯ-1] and [ИМЯ-1.2]. Every spelling keeps a label of its own, so restoration puts back the
exact original of each occurrence. Linking is deterministic and conservative: words are compared after
case folding, a grammatical ending may differ, legal forms and quotes are ignored for organizations,
and a shorter personal name (two words or more) joins a longer one only when it fits exactly one.
Organization words also match across Kazakh possessive and case endings («мәслихат» / «мәслихатының»),
the adjective and possessive of one administrative unit («аудандық» / «ауданы», «облыстық» / «облысы»),
and a leading territorial qualifier («Қызылорда облысы Қазалы ауданы әкімдігі» / «Қазалы ауданы
әкімдігі») or a trailing state qualifier («... Республики Казахстан»), again only when exactly one
group fits. Anything ambiguous keeps its own number. Nothing here leaves the document being protected.
"""

import functools
import os
import unicodedata

import regex

_WORD = regex.compile(r"[\p{L}\p{M}\p{N}]+")
_POSSESSIVE = regex.compile(r"['’]s\Z", regex.IGNORECASE)
# Russian and Kazakh case endings that may separate two spellings of one word. Surname suffixes
# («-ов», «-ев», «-ин») are not endings, so «Иван» never joins «Иванов».
_ENDINGS = frozenset("""
    а я у ю е ы и і о ой ей ом ем ою ею ами ями ах ях ого его ому ему ым им ых их ую юю ая яя ий ый
    ға ге қа ке на не да де та те нда нде дан ден тан тен нан нен ның нің дың дің тың тің мен бен пен
    ымен імен ды ді ты ті ны ні сы сі ын ін сын сін ына іне сына сіне нда ндағы ндегі
""".split()) | {""}
LEGAL_FORMS = frozenset(word.casefold() for word in """
    ТОО ООО АО ПАО ОАО ЗАО НАО ИП ЖШС АҚ ҚБ ҚҚ ЖК ГКП ГККП РГП РГКП ГУ КГУ ФГУП ФГБУ ФГАОУ ФГБОУ
    ФКУ ФКП МУП МКУ МБУ ГБУ ГКУ ГАУ АНО ОФ ЧУ НКО КММ МКҚК РММ РМК ММ ШЖҚ КМҚК ҰАҚ ҰК
    LLP LLC Ltd Limited Inc Incorporated Corp Corporation Co PLC GmbH AG SA BV NV SARL LP PLLC PC PA LC Pty
""".split())
# Kazakh third-person possessive followed by a case ending («мәслихат-ы-ның», «басқарма-сы-на»): an
# organization head word takes them in a genitive chain, so they separate spellings of one name.
_KK_POSSESSIVE_CASES = frozenset(
    possessive + case
    for possessive in ("ы", "і", "сы", "сі")
    for case in ("", "ның", "нің", "на", "не", "н", "нда", "нде", "нан", "нен", "мен", "ндағы", "ндегі")
)
_ORG_ENDINGS = _ENDINGS | _KK_POSSESSIVE_CASES | frozenset("дағы дегі тағы тегі ға ге қа ке".split())
# Administrative units named as an adjective («аудандық») or a possessive («ауданы», «ауданының»).
_KK_UNITS = {"аудан": "дық", "облыс": "тық", "қала": "лық", "ауыл": "дық", "кент": "тік"}
_KK_QUALIFIER_STATE = (("қазақстан", "республикасы"), ("қазақстан", "республикасының"), ("қр",))
_TRAILING_STATE = (("республики", "казахстан"), ("рк",), ("of", "the", "republic", "of", "kazakhstan"),
                   ("of", "kazakhstan"))
_ORGANIZATION_LIKE = frozenset({
    "ORGANIZATION", "CORPORATE_PROJECT", "CORPORATE_PRODUCT", "CORPORATE_TERM", "CORPORATE_ID", "CONTRACT_NUMBER",
})
_ACRONYM_SKIP = frozenset({"of", "and", "the", "for", "in", "on", "at", "by", "и", "в", "по", "на", "және", "мен", "бен", "пен"})


def _org_acronyms(value: str) -> set[str]:
    """Candidate uppercase acronyms derived from an organization name's word-initial or camelCase capitals.
    E.g. 'ТОО «ҚазМұнайГаз»' -> {'ҚМГ'}, 'Immigration and Naturalization Service' -> {'INS'}."""
    raw_words = [w for w in _WORD.findall(unicodedata.normalize("NFKC", value.strip()))
                 if w.casefold() not in LEGAL_FORMS]
    if not raw_words:
        return set()
    out: set[str] = set()
    # 1. Word-initial letters of non-stopword words (when >= 2 words)
    content = [w for w in raw_words if w.casefold() not in _ACRONYM_SKIP and w[0].isalpha()]
    if len(content) >= 2:
        ini = "".join(w[0].upper() for w in content)
        if 2 <= len(ini) <= 8:
            out.add(ini.casefold().replace("ё", "е"))
    # 2. All uppercase letters across non-ALL-CAPS words (handles camelCase like ҚазМұнайГаз -> ҚМГ)
    caps = "".join(ch for w in content if not w.isupper() for ch in w if ch.isupper())
    if 2 <= len(caps) <= 8:
        out.add(caps.casefold().replace("ё", "е"))
    return out


def _is_acronym_surface(value: str, words: tuple[str, ...]) -> bool:
    stripped = value.strip(" «»\"“”'()[]")
    acronym = _ACRONYM_CASE.fullmatch(stripped)
    capitals = acronym[1] if acronym else stripped
    return len(words) == 1 and 2 <= len(words[0]) <= 8 and words[0].isalpha() and capitals.isupper()


_ACRONYM_CASE = regex.compile(r"(\p{Lu}{2,8})[-‐‑–](\p{Ll}{1,6})\Z")
_HYPHEN_CASE = regex.compile(r"[\p{L}\p{N}][-‐‑–](\p{Ll}{1,6})[»\"”']*\Z")
# Spelled-out legal forms and organization type words (word prefixes; the last word may be inflected):
# «"Береке" жауапкершілігі шектеулі серіктестігіне» names the same company as «Береке».
_LEGAL_PHRASES = tuple(tuple(phrase.split()) for phrase in (
    "жауапкершілігі шектеулі серіктест", "коммерциялық емес акционерлік қоғам", "ашық акционерлік қоғам",
    "жабық акционерлік қоғам", "акционерлік қоғам", "мемлекеттік корпорац", "коммуналдық мемлекеттік мекеме",
    "коммуналдық мемлекеттік кәсіпор", "мемлекеттік коммуналдық кәсіпор", "республикалық мемлекеттік кәсіпор",
    "мемлекеттік мекеме", "товарищество с ограниченной ответственност", "публичное акционерное обществ",
    "акционерное обществ", "государственное учреждени", "компания", "фирма", "холдинг",
))


def _strip_legal_phrases(words: tuple[str, ...]) -> tuple[str, ...]:
    """Words without leading or trailing spelled-out legal forms, keeping at least one word."""
    changed = True
    while changed:
        changed = False
        for phrase in _LEGAL_PHRASES:
            n = len(phrase)
            if len(words) > n and all(w.startswith(p) for w, p in zip(words[-n:], phrase)):
                words, changed = words[:-n], True
            elif len(words) > n and all(w.startswith(p) for w, p in zip(words[:n], phrase)):
                words, changed = words[n:], True
    return words


def _words(entity_type: str, value: str) -> tuple[str, ...]:
    stripped = value.strip(" «»\"“”'()[]")
    acronym = _ACRONYM_CASE.fullmatch(stripped) if entity_type == "ORGANIZATION" else None
    if acronym and acronym[2].casefold() in _ORG_ENDINGS:  # «ҰҚК-ның», «ЕАЭО-ға»
        value = acronym[1]
    text = unicodedata.normalize("NFKC", _POSSESSIVE.sub("", value.strip())).casefold().replace("ё", "е")
    words = tuple(_WORD.findall(text))
    if entity_type == "ORGANIZATION":
        hyphen = _HYPHEN_CASE.search(value.strip())
        if hyphen and len(words) > 1 and words[-1] == hyphen[1].casefold() and words[-1] in _ORG_ENDINGS:
            words = words[:-1]  # «BI Group-тың»
        core = tuple(word for word in words if word not in LEGAL_FORMS)
        words = _strip_legal_phrases(core) if core else words
    return words


def _kk_voicing_key(stem: str) -> str:
    """Normalize Kazakh stem-final consonant voicing alternation (к↔г, қ↔ғ, п↔б) before vowel suffixes.
    E.g., 'әкімдік' / 'әкімдіг(і)', 'министрлік' / 'министрліг(і)', 'орталық' / 'орталығ(ы)'."""
    if len(stem) >= 4:
        if stem[-1] == "г":
            return stem[:-1] + "к"
        if stem[-1] == "ғ":
            return stem[:-1] + "қ"
        if stem[-1] == "б":
            return stem[:-1] + "п"
    return stem


@functools.lru_cache(maxsize=8192)
def _stems(word: str) -> frozenset[str]:
    """The word and the word without each listed ending it has (at least three letters remain)."""
    raw = {word[:len(word) - len(ending)] for ending in _ENDINGS
           if word.endswith(ending) and len(word) - len(ending) >= 3} | {word}
    return frozenset(raw | {_kk_voicing_key(s) for s in raw})


def _same_word(left: str, right: str) -> bool:
    if left == right:
        return True
    common = len(os.path.commonprefix((left, right)))
    if (common >= 3 and not left[:common].isdigit()
            and left[common:] in _ENDINGS and right[common:] in _ENDINGS):
        return True
    # Handle Kazakh stem-final consonant voicing alternation (әкімдік ↔ әкімдігі, орталық ↔ орталығы).
    if common >= 3 and not left[:common].isdigit():
        l_tail, r_tail = left[common:], right[common:]
        if (l_tail[:1], r_tail[:1]) in (("к", "г"), ("г", "к"), ("қ", "ғ"), ("ғ", "қ"), ("п", "б"), ("б", "п")):
            return l_tail[1:] in _ENDINGS and r_tail[1:] in _ENDINGS
    return False


def _unit(word: str) -> str | None:
    """The administrative unit a Kazakh word names as an adjective («аудандық») or a possessive
    («ауданы», «ауданының», «қаласы»), or None."""
    for stem, adjective in _KK_UNITS.items():
        if word.startswith(stem):
            tail = word[len(stem):]
            if tail == adjective or tail in _KK_POSSESSIVE_CASES:
                return stem
    return None


def _same_org_word(left: str, right: str) -> bool:
    """`_same_word` with the possessive and case endings of organization head words and the
    administrative unit adjective/possessive alternation."""
    if _same_word(left, right):
        return True
    unit = _unit(left)
    if unit is not None and unit == _unit(right):
        return True
    common = len(os.path.commonprefix((left, right)))
    if common < 3 or left[:common].isdigit():
        return False
    l_tail, r_tail = left[common:], right[common:]
    if l_tail in _ORG_ENDINGS and r_tail in _ORG_ENDINGS:
        return True
    if any(len(stem) >= 6 and len(stem) >= 0.8 * max(len(left), len(right))
           for stem in _org_stems(left) & _org_stems(right)):
        return True  # «серіктестігінің» / «серіктестігіне»: long words that keep most letters of one base
    if (l_tail[:1], r_tail[:1]) in (("к", "г"), ("г", "к"), ("қ", "ғ"), ("ғ", "қ"), ("п", "б"), ("б", "п")):
        return l_tail[1:] in _ORG_ENDINGS and r_tail[1:] in _ORG_ENDINGS
    return False


@functools.lru_cache(maxsize=8192)
def _org_stems(word: str) -> frozenset[str]:
    """Index keys of an organization word: its stems, with possessive-case endings and the unit."""
    raw = {word[:len(word) - len(ending)] for ending in _ORG_ENDINGS
           if ending and word.endswith(ending) and len(word) - len(ending) >= 3} | {word}
    keys = raw | {_kk_voicing_key(stem) for stem in raw}
    unit = _unit(word)
    return frozenset(keys | ({f"§{unit}"} if unit else set()))


def _qualifier(words: tuple[str, ...]) -> bool:
    """Whether leading words only place an organization: «Қызылорда облысы», «Алматы қаласының»,
    «Қазақстан Республикасы», «ҚР», or several of them."""
    index = 0
    while index < len(words):
        for state in _KK_QUALIFIER_STATE:
            if words[index:index + len(state)] == state:
                index += len(state)
                break
        else:
            if index + 1 < len(words) and _unit(words[index]) is None and _unit(words[index + 1]) is not None:
                index += 2
            else:
                return False
    return bool(words)


def _qualifier_key(words: tuple[str, ...]) -> frozenset:
    key, index = set(), 0
    while index < len(words):
        for state in _KK_QUALIFIER_STATE:
            if words[index:index + len(state)] == state:
                key.add("§state")
                index += len(state)
                break
        else:
            key.add((words[index], _unit(words[index + 1])))
            index += 2
    return frozenset(key)


@functools.lru_cache(maxsize=8192)
def _org_core(words: tuple[str, ...]) -> tuple[frozenset, tuple[str, ...]]:
    """An organization's territorial qualifiers and the rest of its words: «Қызылорда облысы Қазалы
    ауданы әкімдігі» -> ({(қызылорда, облыс)}, (қазалы, ауданы, әкімдігі)); at least two words stay."""
    qualifier: frozenset = frozenset()
    for tail in _TRAILING_STATE:
        if len(words) - len(tail) >= 2 and words[len(words) - len(tail):] == tail:
            words, qualifier = words[:len(words) - len(tail)], frozenset({"§state"})
            break
    for cut in range(len(words) - 2, 0, -1):
        if _qualifier(words[:cut]):
            return qualifier | _qualifier_key(words[:cut]), words[cut:]
    for state in _KK_QUALIFIER_STATE:  # «ҚР Үкіметі» / «Қазақстан Республикасының Үкіметі»
        if len(words) == len(state) + 1 and words[:len(state)] == state and _unit(words[-1]) is None:
            return qualifier | frozenset({"§state"}), words[len(state):]
    return qualifier, words


def _same_organization(left: tuple[str, ...], right: tuple[str, ...]) -> bool:
    """Same words after their territorial qualifiers, and qualifiers that do not contradict: one is
    absent or contains the other («Жамбыл ауданы» of two different regions stays apart)."""
    left_place, left_core = _org_core(left)
    right_place, right_core = _org_core(right)
    if len(left_core) != len(right_core) or not all(_same_org_word(a, b) for a, b in zip(left_core, right_core)):
        joined_left, joined_right = "".join(left_core), "".join(right_core)
        if not (joined_left == joined_right and len(joined_left) >= 4 and len(left_core) != len(right_core)):
            return False  # «АТФБанк» / «АТФ Банк» are one name; anything else differs
    if _unit(left_core[0]) is not None and (left_place or right_place):
        return False  # «ауданы әкімдігі» names no unit of its own
    return left_place <= right_place or right_place <= left_place


def _initial(short: str, word: str) -> bool:
    return len(short) == 1 and not short.isdigit() and word.startswith(short) and len(word) > 1


def _fits(shorter: tuple[str, ...], longer: tuple[str, ...]) -> bool:
    """Every word of `shorter` matches its own word of `longer`, in any order (names), at least one fully."""
    free = list(longer)
    full = False
    for word in sorted(shorter, key=len, reverse=True):
        for index, other in enumerate(free):
            if _same_word(word, other):
                full = full or len(word) > 1
                break
        else:
            for index, other in enumerate(free):
                if _initial(word, other):
                    break
            else:
                return False
        del free[index]
    return full


def _related(entity_type: str, left: tuple[str, ...], right: tuple[str, ...]) -> bool:
    if not left or not right:
        return False
    if entity_type == "PERSON":
        shorter, longer = sorted((left, right), key=len)
        return len(shorter) >= 2 and _fits(shorter, longer)
    if entity_type == "ORGANIZATION":
        return _same_organization(left, right)
    if entity_type in _ORGANIZATION_LIKE:
        return len(left) == len(right) and all(_same_word(a, b) for a, b in zip(left, right))
    return left == right


def link(values: list[tuple[str, str]]) -> dict[tuple[str, str], int]:
    """Group (entity type, value) pairs, given in document order, into entities.

    Returns a group number per pair; numbers follow the first occurrence of each entity. A value is
    compared with the first, longest spelling of every group of its type and joins a group only
    when exactly one fits.
    """
    order = {pair: index for index, pair in enumerate(dict.fromkeys(values))}
    words_of = {pair: _words(*pair) for pair in order}
    by_length = sorted(order, key=lambda pair: (-len(words_of[pair]), order[pair]))
    canonical: list[tuple[str, tuple[str, ...]]] = []
    members: dict[tuple[str, str], int] = {}
    # Groups by entity type and possible word stem: two related words share a stem (their common
    # part before listed endings), so only groups sharing one with every full word of a value are
    # compared with it, and a table of thousands of names stays near linear.
    index: dict[tuple[str, str], set[int]] = {}
    acronym_index: dict[str, set[int]] = {}
    for pair in by_length:
        entity_type, value = pair
        words = words_of[pair]
        stems_of = _org_stems if entity_type == "ORGANIZATION" else _stems
        # A leading qualifier («Қызылорда облысы») need not be indexed by a shorter spelling's group.
        keyed = _org_core(words)[1] if entity_type == "ORGANIZATION" else words
        joined = [(entity_type, "§join:" + "".join(keyed))] if entity_type == "ORGANIZATION" else []
        keys = sorted(([(entity_type, stem) for stem in stems_of(word)] + joined for word in keyed if len(word) > 1),
                      key=lambda options: sum(len(index.get(key, ())) for key in options))
        pool = set().union(*(index.get(key, set()) for key in keys[0])) if keys else set()
        for options in keys[1:]:
            pool = {group for group in pool if any(group in index.get(key, ()) for key in options)}
        candidates = [group for group in sorted(pool) if _related(entity_type, words, canonical[group][1])]
        if not candidates and entity_type == "ORGANIZATION" and _is_acronym_surface(value, words):
            ac_groups = sorted(acronym_index.get(words[0], ()))
            if len(ac_groups) == 1:
                candidates = ac_groups
        if len(candidates) == 1:
            members[pair] = candidates[0]
        else:
            members[pair] = len(canonical)
            canonical.append((entity_type, words))
            for word in words:
                if len(word) > 1:
                    for stem in stems_of(word):
                        index.setdefault((entity_type, stem), set()).add(members[pair])
            for key in joined:  # «АТФ Банк» is found by «АТФБанк»
                index.setdefault(key, set()).add(members[pair])
            if entity_type == "ORGANIZATION":
                core = _org_core(words)[1]
                acronyms = _org_acronyms(value) | (_org_acronyms(" ".join(core)) if core != words else set())
                for ac in acronyms:
                    if not (len(words) == 1 and words[0] == ac):
                        acronym_index.setdefault(ac, set()).add(members[pair])
    first: dict[int, int] = {}
    for pair in order:
        first.setdefault(members[pair], order[pair])
    rank = {group: position for position, group in enumerate(sorted(first, key=first.get))}
    return {pair: rank[members[pair]] for pair in order}

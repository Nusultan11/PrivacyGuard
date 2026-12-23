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
        # Prefix acronym without trailing generic org head («Азаматтық хал актілерін тіркеу қызметі» -> АХАТ).
        if len(content) >= 3 and content[-1].casefold().startswith(_ACRONYM_HEAD_DROP):
            ini_no_head = "".join(w[0].upper() for w in content[:-1])
            if 2 <= len(ini_no_head) <= 8:
                out.add(ini_no_head.casefold().replace("ё", "е"))
    # 2. All uppercase letters across non-ALL-CAPS words (handles camelCase like ҚазМұнайГаз -> ҚМГ)
    caps = "".join(ch for w in content if not w.isupper() for ch in w if ch.isupper())
    if 2 <= len(caps) <= 8:
        out.add(caps.casefold().replace("ё", "е"))
    return out


_ACRONYM_HEAD_DROP = (
    "қызмет", "агентт", "орталы", "компан", "қор", "банк", "холдинг", "корпорац",
    "департамент", "басқарм", "комитет", "институт", "университет", "мекеме", "кәсіпор",
    "service", "agency", "company", "group", "fund", "bank",
)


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
    "акционерное обществ", "государственное учреждени", "компания", "фирма", "холдинг", "тоб",
))
_QUOTED_BRAND_RE = regex.compile(r"[«\"“„]([^«»\"“”„\r\n]{3,80})[»\"”“]")
_SUBDIVISION_PREFIXES = (
    "филиал", "департамент", "басқарма", "бөлім", "комитет", "офис", "өкілді", "орталы", "кеңес",
    "аппарат", "бөлімше", "управлени", "отдел", "филиал", "представительств", "департамент",
    "branch", "department", "division", "office", "board", "committee", "council",
)
_SPECIFIC_ORG_TYPES = (
    "банк", "қор", "холдинг", "университет", "институт", "академия", "агентт", "партия", "газет",
    "журнал", "телеарна", "мектеп", "мектеб", "аурухана", "театр", "клуб", "корпорац",
    "bank", "fund", "holding", "university", "institute", "academy", "agency", "party",
)
_GENERIC_BRAND_STOP = frozenset({
    "қазақстан", "республика", "мемлекет", "астана", "алматы", "шымкент", "ұйым", "компания",
    "серіктестік", "қоғам", "банк", "қор", "холдинг", "агенттік", "министрлік", "департамент",
    "басқарма", "комитет", "орталық", "мекеме", "кәсіпорын", "кеңес", "кодекс", "шарт",
    "общество", "компания", "организация", "предприятие", "учреждение", "банк", "фонд",
    "company", "corporation", "organization", "bank", "fund", "group", "holding",
})


def _org_type_head(words: tuple[str, ...]) -> str | None:
    """Return a specific non-generic organization type stem if present in `words`, else None."""
    for w in reversed(words):
        for prefix in _SPECIFIC_ORG_TYPES:
            if w.startswith(prefix):
                return prefix
    return None


def _has_subdivision(words: tuple[str, ...]) -> bool:
    return any(w.startswith(_SUBDIVISION_PREFIXES) for w in words)


def _quoted_brand_key(value: str, words: tuple[str, ...]) -> tuple[str, ...] | None:
    """Extract a canonical quoted brand core when `value` names an org by a quoted brand plus
    legal/descriptor words (e.g. «Бәйтерек» ұлттық инвестициялық холдингі -> ('бәйтерек',))."""
    m = _QUOTED_BRAND_RE.search(value)
    if not m:
        return None
    inner = _words("ORGANIZATION", m.group(1))
    if not inner or len("".join(inner)) < 4 or all(w in _GENERIC_BRAND_STOP for w in inner):
        return None
    if _has_subdivision(words) and not _has_subdivision(inner):
        return None
    return tuple(_kk_voicing_key(w) for w in inner)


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
    qbrand_index: dict[str, set[int]] = {}
    qbrand_meta: dict[int, tuple[tuple[str, ...], frozenset, str | None, bool]] = {}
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
        if not candidates and entity_type == "ORGANIZATION":
            # 1. Acronym surface (bare «ҚМГ» or state-qualified «ҚР ҰБ»).
            ac_key = None
            if _is_acronym_surface(value, words):
                ac_key = words[0]
            elif len(keyed) == 1 and 2 <= len(keyed[0]) <= 8 and keyed[0].isalpha():
                raw_last = value.strip(" «»\"“”'()[]").split()[-1] if value.strip() else ""
                if _is_acronym_surface(raw_last, keyed):
                    ac_key = keyed[0]
            if ac_key is not None:
                my_place = _org_core(words)[0]
                ac_groups = [
                    g for g in sorted(acronym_index.get(ac_key, ()))
                    if my_place <= _org_core(canonical[g][1])[0] or _org_core(canonical[g][1])[0] <= my_place
                ]
                if len(ac_groups) == 1:
                    candidates = ac_groups
        if not candidates and entity_type == "ORGANIZATION" and not _has_subdivision(words):
            # 2. Quoted-brand core matching («Бәйтерек» ұлттық инвестициялық холдингі <-> «Бәйтерек» холдингі <-> Бәйтерек,
            # and «АТФ Банк» <-> «АТФБанк», «Алматы сауда - қаржы банкі» <-> «Алматы сауда - қаржы банкін»).
            my_qkey = _quoted_brand_key(value, words)
            if my_qkey is None and 1 <= len(keyed) <= 3 and len("".join(keyed)) >= 4 and not all(w in _GENERIC_BRAND_STOP for w in keyed):
                my_qkey = tuple(_kk_voicing_key(w) for w in keyed)
            if my_qkey is not None:
                lookup_keys = set(_org_stems(my_qkey[0])) | {"§j:" + "".join(my_qkey)}
                cand_pool = set().union(*(qbrand_index.get(k, set()) for k in lookup_keys))
                my_place = _org_core(words)[0]
                my_type = _org_type_head(words)
                qb_groups = []
                for g in sorted(cand_pool):
                    g_qkey, g_place, g_type, g_sub = qbrand_meta[g]
                    if g_sub:
                        continue
                    if not (my_place <= g_place or g_place <= my_place):
                        continue
                    if my_type and g_type and my_type != g_type:
                        continue
                    same_q = (
                        (len(my_qkey) == len(g_qkey) and all(_same_org_word(a, b) for a, b in zip(my_qkey, g_qkey)))
                        or ("".join(my_qkey) == "".join(g_qkey) and len("".join(my_qkey)) >= 4)
                    )
                    if same_q:
                        qb_groups.append(g)
                if len(qb_groups) == 1:
                    candidates = qb_groups
        if len(candidates) == 1:
            members[pair] = candidates[0]
            if entity_type == "ORGANIZATION":
                for key in joined:
                    index.setdefault(key, set()).add(members[pair])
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
                qkey = _quoted_brand_key(value, words)
                if qkey is not None:
                    for k in (set(_org_stems(qkey[0])) | {"§j:" + "".join(qkey)}):
                        qbrand_index.setdefault(k, set()).add(members[pair])
                    qbrand_meta[members[pair]] = (qkey, _org_core(words)[0], _org_type_head(words), _has_subdivision(words))
    first: dict[int, int] = {}
    for pair in order:
        first.setdefault(members[pair], order[pair])
    rank = {group: position for position, group in enumerate(sorted(first, key=first.get))}
    return {pair: rank[members[pair]] for pair in order}

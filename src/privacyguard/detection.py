"""Local Presidio detection over the original, unmodified Segment text."""

import logging
import re
from bisect import bisect_left
from dataclasses import dataclass, field, replace

import regex
from presidio_analyzer import EntityRecognizer, RecognizerRegistry, RecognizerResult
from presidio_analyzer.nlp_engine import NlpArtifacts, NoOpNlpEngine
from presidio_analyzer.predefined_recognizers import (
    CreditCardRecognizer, CryptoRecognizer, IbanRecognizer, IpRecognizer,
)

from ._office_vocabulary import FONTS
from .detection_context import CONTEXT_RULES, DetectionContext, context_entities, validate_field
from .detection_ner import (
    KAZAKH_LETTERS, NER_RULES, NerModel, NerModelError, NerRecognizer, is_structured_stopword, packaged_model,
    prefetch_models,
)
from .detection_prose import PROSE_RULES, REQUIRED_HEADS as _PROSE_HEADS
from .detection_rules import BASE_RULES, CASE_HEAD, LANGUAGES, Rule, phone_evidence_allowed
from .detection_text import DetectionText
from .segments import Segment
from .validation import Validation, kz_identifier_kind, validate_bin, validate_iin


# SR-12: one regex pass may take at most this long; a timeout blocks the segment.
REGEX_SECONDS = 2
# Presidio logs some rejected candidates verbatim ("Failed to validate text …") and swallows
# regex timeouts with a warning. Values must never reach a console or log (SR-11), and the
# timeouts are enforced by PrivacyGuard itself below.
for _name in ("presidio-analyzer", "presidio-anonymizer"):
    logging.getLogger(_name).disabled = True

_DIGIT = re.compile(r"[0-9]")
_MAIL_PADDING = re.compile(r"[ \t]@|@[ \t]|[ \t][.-][ \t]")
_UPPER = regex.compile(r"\p{Lu}")
_ET_AL = regex.compile(r"al\.?", regex.IGNORECASE)
_FONT_CONTEXT = re.compile(r"\b(?:шрифт|қаріп|font)[ \t:]+$", re.IGNORECASE)
# Identifier and currency labels (detection.v22).
_IDENTIFIER_WORDS = r"(?:ИИН|БИН|ЖСН|БСН|ИНН|КПП|ОГРНИП|ОГРН|СНИЛС|БИК|ИИК|ЖСК|IBAN|IIN|BIN|INN)"
_NAME_HEAD = regex.compile(rf"\A[ \t\u00a0,;:]*{_IDENTIFIER_WORDS}[ \t\u00a0]*[,;:]?[ \t\u00a0]+")
_NAME_TAIL = regex.compile(
    rf"(?:[ \t\u00a0]*[,;:]?[ \t\u00a0]+{_IDENTIFIER_WORDS}"
    rf"(?:[ \t\u00a0]*[:#№]?[ \t\u00a0]*[A-Z0-9][A-Z0-9\s/-]{{5,33}}[A-Z0-9])?)+[ \t\u00a0,;:]*\Z"
)
# A model organization never starts or ends with a date or the operative formula of a Kazakh act:
# «... әкімдігінің 2016 жылғы», «... мәслихатының2021», «ШЕШТІ:Маңғыстау ...», «... мәслихат ШЕШІМ ЕТТІ»,
# and «... вице-министрі» names a person's position, not the ministry (detection.v33).
_ORG_ACT_FORMULA = r"(?:ШЕШІМ[ \t\u00a0]+(?:ЕТТІ|ҚАБЫЛДАДЫ\p{Lu}*)|ШЕШТІ|ҚАУЛЫ[ \t\u00a0]+ЕТЕДІ|БҰЙЫРАМЫН)"
_ORG_TAIL = regex.compile(
    r"(?:(?<=\p{Script=Cyrillic})[ \t\u00a0,]*(?:\d{1,2}[ \t\u00a0]+)?(?:19|20)\d\d(?:[ \t\u00a0]*(?:жылғы|жылы|ж\.?))?"
    rf"|[ \t\u00a0]+{_ORG_ACT_FORMULA}[ \t\u00a0:.]*)\Z")
_ORG_POSITION_PREFIX = regex.compile(r"[ \t\u00a0]+(?:вице|бас|орынбасар)\Z", regex.IGNORECASE)
_ORG_HEAD = regex.compile(rf"\A{_ORG_ACT_FORMULA}[ \t\u00a0]*[:.]?[ \t\u00a0]*(?=\p{{Lu}}|«|\")")
# One Kazakh generic word standing for an organization already named («Ұйым», «Агенттікпен», «Министрлікке»,
# «Офистің») identifies nothing; a model finding of that word alone is dropped (detection.v33).
_KK_GENERIC_ORG = regex.compile(
    r"(?:ұйым|агенттік|агенттіг|министрлік|министрліг|комитет|департамент|басқарма|офис|серіктестік|"
    r"серіктестіг|қоғам|банк|компания|корпорация|қор|кеңес|орталық|орталығ|мекеме|кәсіпорын|кәсіпорн|палата|"
    r"әкімдік|әкімдіг|мәслихат|институт|университет|партия|бірлестік|бірлестіг|"
    # names of documents, not of organizations («Регламентін», «Ережесін», «бұйрықтың»)
    r"регламент|ереже|қағида|бұйрық|шешім|қаулы|кодекс|бағдарлама|тұжырымдама|тізбе|актіл)\p{Ll}{0,7}",
    regex.IGNORECASE)
_KK_UNIT_ADJECTIVE = regex.compile(r"(?:аудандық|облыстық|қалалық|ауылдық|кенттік|республикалық)", regex.IGNORECASE)
_ROMAN_NUMERAL = regex.compile(r"[IVXLCDMХІ]{2,}(?:[-‐]\p{Ll}{1,6})?")  # «XХХХII», «VІІІ-сессиясының», never «Хабар»
# A state named alone is a country, not an organization («Қазақстан Республикасының заңнамасы», «Ресей
# Федерациясы», «Қазақстанға»); the organizations it heads keep their own words (detection.v34).
# A model span that is the first words of a minister's title («Қазақстан Республикасы Экология», геология және ...
# министрінің) names a person's position; a name followed by its kind of system («"Әділет" ақпараттық-құқықтық
# жүйесі») or the reference control bank of legal acts is a database, not an organization (detection.v34).
_KK_TITLE_AFTER = regex.compile(
    r"\A(?:[ \t\u00a0,]+(?:\p{L}[\p{L}\-]*))*?[ \t\u00a0]+(?:вице-)?министр(?:і|інің|іне|ін|імен|і\.)?(?![\p{L}])",
    regex.IGNORECASE)
_KK_SYSTEM_AFTER = regex.compile(r"\A[»\"”]?[ \t\u00a0]+(?:ақпараттық[ \t\u00a0-]*құқықтық[ \t\u00a0]+)?жүйе", regex.IGNORECASE)
_KK_REFERENCE_BANK = regex.compile(r"(?:эталондық[ \t\u00a0]+бақылау[ \t\u00a0]+банк|бақылау[ \t\u00a0]+банк)\p{Ll}*\Z",
                                   regex.IGNORECASE)
_KK_STATE_ONLY = regex.compile(
    r"(?:(?:\p{Lu}\p{Ll}+[ \t\u00a0]+){0,2}(?:Республика|Федерация|Корольдіг|Әмірліг|Штаттар)\p{Ll}*"
    r"|Қазақстан\p{Ll}*|ҚР|РФ|Мемлекет\p{Ll}*)")
# A Kazakh position after an organization: the title of an official is not part of the name
# («Ақтау қалалық мәслихатының төрағасы»), and an akim, minister or president is a person, not the
# akimat, ministry or presidency («Семей қаласы әкімінің», «... Ауыл шаруашылығы министрінің»).
_KK_POSITION_TITLE = regex.compile(
    r"[ \t\u00a0]+(?:төраға|басшы|орынбасар|хатшы|бастығ|бастық|директор)\p{Ll}{0,6}\Z", regex.IGNORECASE)
_KK_PERSON_POSITION = regex.compile(
    r"(?:\A|[ \t\u00a0-])(?:әкім(?:і|інің|іне|ін|імен|нің|ге)?|министр(?:і|інің|іне|ін|імен)?|"
    r"президент(?:і|інің|іне|ін|імен)?)\Z", regex.IGNORECASE)
_AKIM_APPARATUS = regex.compile(r"[ \t\u00a0]+аппарат", regex.IGNORECASE)
# Kazakh organization boundaries (detection.v34). A model often stops at a quoted name or at the
# first organization word of a compound name; the guide's mention runs to the organization's type
# word: «ӘДІЛЕТ» [партиясының], "Жер қатынастары бөлімі" [мемлекеттік мекемесі], [Қазақстан
# Республикасының] Бәсекелестікті қорғау және дамыту агенттігі, ... әкімдігі [жанындағы ...
# комиссиясы], ... министрлігінің [Заң қызметі департаменті]. Extension crosses only lower-case
# descriptor words (or one quoted name), never a sentence end, and must reach a type word.
_KK_ORG_TYPE = (r"(?:партия|қор(?=\p{Ll}|[ \t\u00a0,.;:)]|\Z)|қоғам(?!дық)|мекеме|кәсіпор|корпорация|бірлест|компания|"
                r"серіктест|филиал|орталығ|орталық|ұйым|газет|журнал|телеарна|агентт|холдинг|банк|"
                r"университет|институт|колледж|мектеб|мектеп|лицей|гимназия|аурухана|емхана|театр|клуб|"
                r"одағ|одақ|қауымдаст|комиссия|комитет|департамент|басқарма|бөлім|кеңсе|инспекция|палата|"
                r"академия|кооператив|зауыт|фабрика|комбинат|кеңес(?!ші)|ассоциация|соты|сотын|сотқа|министрлі|"
                r"әкімді|мәслихат|үкімет|парламент|сенат|мәжіліс|прокуратура)\p{Ll}*")
_KK_DESCRIPTOR = r"(?:\p{Ll}[\p{Ll}\-]*)"
# Words between a name and its type word are adjectives (мемлекеттік, коммуналдық, қайырымдылық,
# шаруашылық жүргізу құқығындағы, коммерциялық емес), never verbs or nouns of the sentence.
_KK_ADJECTIVE = (r"(?:\p{Ll}[\p{Ll}\-]*(?:лық|лік|дық|дік|тық|тік|ғы|гі|қы|кі|дағы|дегі|тағы|тегі)"
                 r"|емес|шектеулі|жауапкершілігі|жүргізу|құқығындағы|ашық|жабық|қазақ)")
_KK_TYPE_AFTER = regex.compile(
    rf"\A[»\"”]?(?:[ \t\u00a0]+{_KK_ADJECTIVE}){{0,5}}?[ \t\u00a0]+{_KK_ORG_TYPE}")
_KK_UNDER = regex.compile(
    rf"\A[ \t\u00a0]+жанындағы(?:[ \t\u00a0]+{_KK_DESCRIPTOR}){{0,8}}?[ \t\u00a0]+{_KK_ORG_TYPE}", regex.IGNORECASE)
_KK_SUBUNIT = regex.compile(
    rf"\A[ \t\u00a0]+(?:[«\"“][^«»\"“”\n]{{2,120}}[»\"”]|\p{{Lu}}\p{{Ll}}+(?:[ \t\u00a0]+(?:{_KK_DESCRIPTOR}|және|,))"
    rf"{{0,4}}?)(?:[ \t\u00a0]+{_KK_ADJECTIVE}){{0,5}}?[ \t\u00a0]+{_KK_ORG_TYPE}")
_KK_GENITIVE_TYPE = regex.compile(rf"{_KK_ORG_TYPE}(?:ның|нің|дың|дің|тың|тің)\Z", regex.IGNORECASE)
_KK_ENDS_WITH_TYPE = regex.compile(rf"{_KK_ORG_TYPE}\Z", regex.IGNORECASE)
_KK_COUNTRY_BEFORE = regex.compile(r"(?:Қазақстан[ \t\u00a0]+Республикасы(?:ның)?|ҚР)[ \t\u00a0]+\Z")
_KK_REPUBLIC_START = regex.compile(r"Республикасы(?:ның)?[ \t\u00a0]")
_OPEN_QUOTE = {"«": "»", "“": "”", "\"": "\""}
_KK_HYPHEN_CASE_TAIL = (
    r"(?:ның|нің|дың|дің|тың|тің|ға|ге|қа|ке|на|не|да|де|та|те|"
    r"дан|ден|тан|тен|нан|нен|мен|бен|пен|ны|ні|ды|ді|ты|ті|дағы|дегі|тағы|тегі)(?![\p{L}\p{M}])"
)
_KK_HYPHEN_CASE_AFTER = regex.compile(rf"\A[-‐‑–]{_KK_HYPHEN_CASE_TAIL}")
_KK_HYPHEN_CASE_CONT = regex.compile(rf"\A{_KK_HYPHEN_CASE_TAIL}")
_KK_TRAILING_CONJ = regex.compile(r"[ \t\u00a0]+(?:және|немесе|мен|бен|пен|и)\Z", regex.IGNORECASE)
_KK_ORG_BOUNDARY = True  # module switch for development comparisons only


def _kk_org_boundary(text: str, start: int, end: int) -> tuple[int, int]:
    """Extend a Kazakh organization mention to the whole compound name (detection.v34, v36)."""
    value = text[start:end]
    conj = _KK_TRAILING_CONJ.search(value)
    if conj is not None and conj.start() > 0:
        end = start + conj.start()
        value = text[start:end]
    before = text[max(0, start - 40):start]
    country = _KK_COUNTRY_BEFORE.search(before)
    if country is not None and value[:1].isupper():
        start -= len(before) - country.start()
    elif _KK_REPUBLIC_START.match(value) and text[max(0, start - 10):start] == "Қазақстан ":
        start -= 10
    if start > 0 and text[start - 1] in _OPEN_QUOTE and _OPEN_QUOTE[text[start - 1]] in text[end:end + 2]:
        start -= 1  # «ӘДІЛЕТ» found as ӘДІЛЕТ: the quotes belong to the name
    # Close an unclosed opening quote immediately at the right boundary («КаР-Тел -> «КаР-Тел»).
    value = text[start:end]
    if value and value[0] in _OPEN_QUOTE:
        closer = _OPEN_QUOTE[value[0]]
        if closer not in value[1:] and end < len(text) and text[end] == closer:
            end += 1
            value = text[start:end]
    # Include a Kazakh hyphenated case suffix attached to the organization («КаР-Тел» ЖШС- -> ЖШС-ны).
    if value and value[-1] in "-‐‑–":
        cont = _KK_HYPHEN_CASE_CONT.match(text[end:end + 12])
        if cont is not None:
            end += cont.end()
    else:
        after_hyphen = _KK_HYPHEN_CASE_AFTER.match(text[end:end + 12])
        if after_hyphen is not None:
            end += after_hyphen.end()
    for _ in range(3):  # a chain: quoted name, its type, the unit it belongs to
        tail = text[end:end + 400]
        value = text[start:end]
        match = None
        if value.rstrip()[-1:] in "»\"”" or tail[:1] in "»\"”":
            match = _KK_TYPE_AFTER.match(tail)
        if match is None and _KK_ENDS_WITH_TYPE.search(value):
            match = _KK_UNDER.match(tail)
        if match is None and _KK_GENITIVE_TYPE.search(value):
            match = _KK_SUBUNIT.match(tail)
        if match is None:
            break
        end += match.end()
    return start, end
_NOT_A_NAME = frozenset(word.casefold() for word in (
    "ИИН", "БИН", "ЖСН", "БСН", "ИНН", "КПП", "ОГРН", "ОГРНИП", "СНИЛС", "БИК", "ИИК", "ЖСК", "IBAN", "SWIFT",
    "BIC", "IIN", "BIN", "INN", "KZT", "RUB", "USD", "EUR", "GBP", "CHF", "CNY", "тенге", "теңге",
))
# A model name ends before the full stop of its sentence, unless its last word is an abbreviation that
# keeps the dot: a legal form ("Ltd.", "Inc."), an initial ("М. А.") or a dotted short form (detection.v23).
_KEEPS_DOT = regex.compile(
    r"(?:^|[\s«\"“(])(?:\p{Lu}|Ltd|Inc|Corp|Co|Bros|Jr|Sr|Plc|Pty|Kft|Corp|Mfg|Assn|Dept|Univ|Intl|St|Mt|Ft"
    r"|[\p{L}]{1,4}\.[\p{L}]{1,4})\.\Z", regex.IGNORECASE)
# Generic document headings written in capitals («ҚЫЗМЕТТІК ХАТ», "INTERNATIONAL PROJECT",
# «СЛУЖЕБНАЯ ЗАПИСКА») name a kind of document, not an organization (detection.v23). A capitalised
# span is dropped only when every word starts with one of these stems; a name in capitals keeps a
# word of its own («ТОО «АЛЬТАИР ДЕМО»», "KAZMUNAYGAS").
_HEADING_STEMS = tuple(word.casefold() for word in """
    қызметтік хат бұйрық шешім қаулы анықтама хаттама келісімшарт шарт есеп жоба өтініш хабарлама ақпарат
    бекітемін келісілді халықаралық ішкі құпия қосымша жоспар тапсырма ұсыныс мәлімдеме нұсқаулық ереже
    служебн записк письм приказ распоряжен решени протокол договор контракт соглашени справк акт отчет отчёт
    заявлени уведомлени информаци проект международн приложени утверждаю согласован памятк положени
    инструкци техническ задани коммерческ предложени накладн доверенност внутренн конфиденциальн план
    international project memo memorandum letter official agreement contract report invoice notice proposal
    minutes order decision appendix annex schedule confidential internal draft summary statement terms
    reference purchase service services technical specification plan policy procedure
""".split())
_HEADING_LINKS = frozenset("of and the for to on мен және и по о об на для".split())
_WORDS = regex.compile(r"[\p{L}\p{M}]+")
_BANK_FIELD_HEADING = regex.compile(
    r"банк[ \t\u00a0]+(?:поставщика|покупателя|заказчика|исполнителя|получателя|плательщика)\Z",
    regex.IGNORECASE,
)
# Non-identifying bare single-word organization/legal/contract nouns, corporate organs, bare
# country/state names, and financial instrument/ISIN/ticker codes dropped from neural NER
# ORGANIZATION findings (detection.v38, parallel to Kazakh _KK_GENERIC_ORG / _KK_STATE_ONLY).
# Never alters deterministic rules or locked categories (SR-17, PR-09).
_EN_GENERIC_ORG_1W = frozenset({
    "company", "companies", "corporation", "corporations", "organization", "organizations",
    "organisation", "organisations", "enterprise", "enterprises", "firm", "firms",
    "business", "businesses", "entity", "entities", "issuer", "issuers", "exchange", "exchanges",
    "agreement", "agreements", "contract", "contracts", "section", "article", "clause",
    "buyer", "buyers", "seller", "sellers", "customer", "customers", "client", "clients",
    "vendor", "vendors", "supplier", "suppliers", "contractor", "contractors",
    "lender", "lenders", "borrower", "borrowers", "licensor", "licensors", "licensee", "licensees",
    "landlord", "landlords", "tenant", "tenants", "employer", "employers", "employee", "employees",
    "shareholder", "shareholders", "stockholder", "stockholders", "partner", "partners",
    "affiliate", "affiliates", "subsidiary", "subsidiaries", "party", "parties",
    "defendant", "defendants", "plaintiff", "plaintiffs", "respondent", "respondents",
    "applicant", "applicants", "appellant", "appellants", "petitioner", "petitioners",
    "director", "directors", "officer", "officers", "manager", "managers", "trustee", "trustees",
    "board", "committee", "commission", "department", "ministry", "agency", "bureau",
    "office", "division", "authority", "council", "service", "court", "courts",
    "bank", "banks", "fund", "funds", "group", "trust", "institute", "university",
    "state", "states", "republic", "federation", "kingdom", "nation",
    "management", "administration", "executive", "executives", "staff", "team",
})
_RU_GENERIC_ORG_1W = regex.compile(
    r"(?:обществ|компан|организац|предприяти|учреждени|эмитент|бирж|договор|контракт|соглашени|"
    r"сторон|поставщик|заказчик|покупател|продав|исполнител|подрядчик|клиент|кредитор|"
    r"за[её]мщик|арендатор|арендодател|работодател|работник|акционер|участник|директор|"
    r"правлени|коллеги|комисси|комитет|департамент|министерств|ведомств|агентств|управлени|"
    r"инспекц|служб|отдел|филиал|представительств|суд|банк|фонд|корпорац|холдинг|групп|"
    r"фирм|палат|совет|федерац|республик|государств|администрац|институт|"
    r"университет|парти|ассоциац|объединени|кооператив|товариществ)\p{Ll}{0,6}",
    regex.IGNORECASE,
)
_NON_ORG_PHRASE = regex.compile(
    r"(?:board[ \t\u00a0]+of[ \t\u00a0]+directors|audit[ \t\u00a0]+committee|"
    r"compensation[ \t\u00a0]+committee|executive[ \t\u00a0]+committee|"
    r"general[ \t\u00a0]+meeting(?:[ \t\u00a0]+of[ \t\u00a0]+shareholders)?|"
    r"united[ \t\u00a0]+states(?:[ \t\u00a0]+of[ \t\u00a0]+america)?|"
    r"совет[ауе]?[ \t\u00a0]+директоров(?:[ \t\u00a0]+общества)?|"
    r"обще[егм]+[ \t\u00a0]+собрани[еяюи][ \t\u00a0]+акционеров|"
    r"ревизионн\p{Ll}+[ \t\u00a0]+комисси\p{Ll}+|российск\p{Ll}+[ \t\u00a0]+федерац\p{Ll}+|"
    r"рф|ссср|рсфср|рк|сша|usa|u\.s\.a\.?|u\.s\.|u\.k\.|uk)",
    regex.IGNORECASE,
)
_INSTRUMENT_CODE = regex.compile(
    r"(?:[A-Z]{2}[A-Z0-9]{9}\d|"
    r"[A-Z]{2,6}[a-z]{1,2}\d{1,3}|"
    r"[A-Z]{3,6}_[A-Z0-9]{2,6}|"
    r"LIBOR|SOFR|EURIBOR|TONIA|ISIN|EBITDA|IPO|GDP|VAT|NDS|НДС|ВВП|МРП|ЦФА|МЕУКАМ|ГЦБ)"
)


def _non_identifying_org(value: str) -> bool:
    """Drop non-identifying generic 1-word org/role nouns, corporate organs, bare states, and
    financial instrument/ISIN/bond ticker codes emitted by neural NER (detection.v38)."""
    stripped = value.strip(" «»\"“”'()[].,;:")
    if not stripped:
        return True
    if _INSTRUMENT_CODE.fullmatch(stripped) or _NON_ORG_PHRASE.fullmatch(stripped):
        return True
    if len(stripped.split()) == 1:
        if stripped.casefold() in _EN_GENERIC_ORG_1W or _RU_GENERIC_ORG_1W.fullmatch(stripped):
            return True
    return False


def _generic_heading(value: str) -> bool:
    words = [word.casefold() for word in _WORDS.findall(value)]
    return (bool(words) and not any(char.islower() for char in value)
            and all(word in _HEADING_LINKS or any(word.startswith(stem) and len(word) - len(stem) <= 5
                                                  for stem in _HEADING_STEMS) for word in words))


# Necessary subexpressions checked before a rule's full pattern (long-segment cost).
REQUIRED_HEADS = {**_PROSE_HEADS, "case.number.label.v1": CASE_HEAD, "case.number.registry.v1": CASE_HEAD,
                  "case.number.parenthesized.v1": r"\([ \t\u00a0]*[0-9]{4}"}
# Default for `Detector(ner_model=...)`: the verified model shipped with PrivacyGuard.
PACKAGED = object()
_DIGIT_ENTITIES = frozenset({
    "PHONE_NUMBER", "DOCUMENT_NUMBER", "IBAN_CODE", "KZ_IIN", "KZ_BIN",
    "KZ_IDENTIFIER", "RU_SNILS", "RU_INN", "RU_OGRN", "RU_BIK", "RU_BANK_ACCOUNT",
    "ADDRESS", "COMMERCIAL_AMOUNT", "CREDIT_CARD", "IP_ADDRESS", "CASE_NUMBER", "CONTRACT_NUMBER",
})
# Lower bounds for the digit runs in BASE_RULES (including split passport
# matches, whose patterns require both parts). Never infer this from a
# category supplied by a custom recognizer.
_MIN_DIGITS = {
    **dict.fromkeys(("kz.iin.label.v1", "kz.bin.label.v1", "kz.identifier.combined_label.v1",
                     "kz.identifier.shape.v1", "kz.iin.grouped.v1", "kz.bin.grouped.v1"), 12),
    **dict.fromkeys(("ru.passport.series.v1", "ru.passport.split_series.v1", "ru.passport.split_number.v1",
                     "ru.inn.label.v1"), 10),
    **dict.fromkeys(("ru.snils.label.v1", "ru.snils.formatted.v1", "phone.kz_ru.v1"), 11),
    **dict.fromkeys(("phone.international.v1", "phone.international.grouped.v1",
                     "phone.international.padded.v1"), 8),
    "ru.ogrn.label.v1": 13, "ru.bik.label.v1": 9, "ru.bank_account.label.v1": 20,
}
# Presidio's predefined checksum recognizers cover international formats. The
# PrivacyGuard rules keep the KZ/RU identifiers, Unicode handling and contexts.
PRESIDIO_RULES = (
    Rule("presidio.credit_card.v1", "CREDIT_CARD", "(?!)", 1.0, priority=9),
    Rule("presidio.iban.v1", "IBAN_CODE", "(?!)", 1.0, priority=8),
    Rule("presidio.crypto.v1", "CRYPTO", "(?!)", 1.0, priority=5),
    Rule("presidio.ip.v1", "IP_ADDRESS", "(?!)", 0.6),
)
_PRESIDIO_FACTORIES = {
    "presidio.credit_card.v1": CreditCardRecognizer, "presidio.iban.v1": IbanRecognizer,
    "presidio.crypto.v1": CryptoRecognizer, "presidio.ip.v1": IpRecognizer,
}


__all__ = [
    "DetectionContext", "DetectionError", "DetectionReport", "Detector",
    "Evidence", "Finding", "Rule", "Validation",
]


class DetectionError(RuntimeError):
    """A stable error code with no input text or underlying exception details."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class Evidence:
    entity_type: str
    start: int
    end: int
    rule_id: str
    score: float
    validation: Validation
    priority: int


@dataclass(frozen=True, slots=True)
class Finding:
    """A protected span; the primary rule's original span is in evidence[0]."""

    segment_id: str = field(repr=False)
    start: int
    end: int
    evidence: tuple[Evidence, ...]
    requires_mask: bool
    source: str = field(default="presidio", init=False)

    @property
    def entity_type(self) -> str:
        return self.evidence[0].entity_type

    @property
    def rule_id(self) -> str:
        return self.evidence[0].rule_id

    @property
    def score(self) -> float:
        return self.evidence[0].score

    @property
    def validation(self) -> Validation:
        return self.evidence[0].validation


@dataclass(frozen=True, slots=True)
class DetectionReport:
    """Successful execution inventory for a single segment and language mode."""

    segment_id: str = field(repr=False)
    language: str
    findings: tuple[Finding, ...]
    rules_run: frozenset[str]
    categories_scanned: frozenset[str]


class _RuleRecognizer(EntityRecognizer):
    """Presidio adapter with a timeout that propagates instead of dropping matches."""

    def __init__(self, rule: Rule, language: str, pattern: regex.Pattern) -> None:
        self.rule = rule
        self.pattern = pattern
        head = REQUIRED_HEADS.get(rule.rule_id)
        self._head = regex.compile(head) if head else None
        self._value_group = "value" if "value" in pattern.groupindex else 0
        super().__init__(
            supported_entities=[rule.entity_type],
            supported_language=language,
            name=rule.rule_id,
        )

    def load(self) -> None:
        """Rules are compiled during detector initialization."""

    def analyze(
        self, text: str, entities: list[str], nlp_artifacts: NlpArtifacts | None = None
    ) -> list[RecognizerResult]:
        if self.rule.entity_type not in entities:
            return []
        results = []
        if self._head is not None and self._head.search(text, timeout=REGEX_SECONDS) is None:
            return []
        # Releasing and reacquiring the GIL for each tiny table cell contends
        # with the other job and inference threads. Keep long scans interruptible.
        for match in self.pattern.finditer(text, overlapped=True, timeout=REGEX_SECONDS, concurrent=len(text) > 128):
            start, end = match.span(self._value_group)
            results.append(RecognizerResult(self.rule.entity_type, start, end, self.rule.score))
        return results

    def to_evidence(self, result: RecognizerResult, view: DetectionText) -> Evidence:
        if result.entity_type != self.rule.entity_type or result.score != self.rule.score:
            raise ValueError
        validation = Validation.FORMAT_ONLY
        if (
            type(result.start) is not int
            or type(result.end) is not int
        ):
            raise ValueError
        start, end = view.source_range(result.start, result.end)
        value = view.text[result.start:result.end]
        if self.rule.validator is not None:
            validation = self.rule.validator(value)
            if type(validation) is not Validation:
                raise ValueError
        elif self.rule.checksum is not None:
            valid = self.rule.checksum(value)
            if type(valid) is not bool:
                raise ValueError
            validation = Validation.CHECKSUM_VALID if valid else Validation.CHECKSUM_INVALID
        if (view.omissions or view.ends) and view.uncertain_range(result.start, result.end):
            validation = Validation.AMBIGUOUS
        return Evidence(
            result.entity_type, start, end, self.rule.rule_id,
            result.score, validation, self.rule.priority,
        )


class _PresidioRecognizer(EntityRecognizer):
    """Adapter for a Presidio predefined recognizer with checksum validation.

    Presidio's own pattern loop catches a regex timeout, logs it and returns the other
    matches as if the scan were complete (after 60 s). The adapter therefore runs the
    recognizer's patterns itself with the PrivacyGuard timeout and lets the timeout
    propagate, while the patterns, flags, checksums and scoring stay Presidio's.
    """

    def __init__(self, rule: Rule, language: str) -> None:
        self.rule = rule
        self._inner = _PRESIDIO_FACTORIES[rule.rule_id](supported_language=language)
        flags = self._inner.global_regex_flags
        self._patterns = tuple((regex.compile(item.regex, flags), item.score) for item in self._inner.patterns)
        # IbanRecognizer has its own loop: it trims trailing groups until a checksum passes.
        self._trim_groups = isinstance(self._inner, IbanRecognizer)
        super().__init__(supported_entities=[rule.entity_type], supported_language=language, name=rule.rule_id)

    def load(self) -> None:
        """Patterns are compiled during detector initialization."""

    def _score(self, value: str, score: float) -> float:
        valid = self._inner.validate_result(value)
        if valid is not None:
            score = EntityRecognizer.MAX_SCORE if valid else EntityRecognizer.MIN_SCORE
        if not self._trim_groups and self._inner.invalidate_result(value):
            score = EntityRecognizer.MIN_SCORE
        return score

    def _scan(self, text: str) -> list[RecognizerResult]:
        entity = self.rule.entity_type
        results = []
        for pattern, base in self._patterns:
            for match in pattern.finditer(text, timeout=REGEX_SECONDS):
                if self._trim_groups:
                    # Same candidate order as IbanRecognizer: longest group end first.
                    for group in reversed(range(1, len(match.groups()) + 1)):
                        start = match.span(0)[0]
                        end = match.span(group)[1] if match.span(group)[1] > 0 else match.span(0)[1]
                        if start == end:
                            continue
                        score = self._score(text[start:end], base)
                        if score > EntityRecognizer.MIN_SCORE:
                            results.append(RecognizerResult(entity, start, end, score))
                            break
                    continue
                start, end = match.span()
                if start == end:
                    continue
                score = self._score(text[start:end], base)
                if score > EntityRecognizer.MIN_SCORE:
                    results.append(RecognizerResult(entity, start, end, score))
        return results if self._trim_groups else EntityRecognizer.remove_duplicates(results)

    def analyze(
        self, text: str, entities: list[str], nlp_artifacts: NlpArtifacts | None = None
    ) -> list[RecognizerResult]:
        if self.rule.entity_type not in entities:
            return []
        results = self._scan(text)
        if self.rule.entity_type == "IP_ADDRESS":
            # The unspecified and very short IPv6 forms collide with ordinary punctuation.
            results = [item for item in results if item.end - item.start >= 7]
        return results

    def to_evidence(self, result: RecognizerResult, view: DetectionText) -> Evidence:
        if (result.entity_type != self.rule.entity_type or type(result.start) is not int
                or type(result.end) is not int or not 0 <= result.start < result.end <= len(view.text)):
            raise ValueError
        start, end = view.source_range(result.start, result.end)
        # Presidio sets the maximum score only after Luhn, mod 97 or address checksums.
        # An IP address has a valid structure, yet version and clause numbers share it.
        validation = (Validation.CHECKSUM_VALID if result.score >= 1.0 and self.rule.entity_type != "IP_ADDRESS"
                      else Validation.FORMAT_ONLY)
        if (view.omissions or view.ends) and view.uncertain_range(result.start, result.end):
            validation = Validation.AMBIGUOUS
        return Evidence(result.entity_type, start, end, self.rule.rule_id, self.rule.score,
                        validation, self.rule.priority)


@dataclass(frozen=True, slots=True)
class _Step:
    """One recognizer in a language plan with the input signals its built-in pattern requires."""

    recognizer: EntityRecognizer
    builtin: bool
    min_digits: int
    needs_at: bool
    needs_padding: bool
    needs_plus: bool
    needs_separator: bool
    needs_upper: bool
    needs_org: bool
    needs_model_scope: bool = False


def _compile_rule(rule: Rule) -> regex.Pattern:
    if (
        not isinstance(rule, Rule)
        or type(rule.rule_id) is not str
        or not re.fullmatch(r"[a-z][a-z0-9_.-]{0,79}", rule.rule_id)
        or rule.rule_id.startswith("field.")
        or type(rule.entity_type) is not str
        or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", rule.entity_type)
        or type(rule.pattern) is not str
        or not rule.pattern
        or type(rule.score) not in (int, float)
        or not 0 < rule.score <= 1
        or type(rule.priority) is not int
        or type(rule.languages) is not tuple
        or not rule.languages
        or any(type(lang) is not str or lang not in LANGUAGES for lang in rule.languages)
        or len(set(rule.languages)) != len(rule.languages)
        or (rule.checksum is not None and not callable(rule.checksum))
        or (rule.validator is not None and not callable(rule.validator))
        or (rule.validator is not None and rule.checksum is not None)
    ):
        raise ValueError
    pattern = regex.compile(rule.pattern, regex.IGNORECASE | regex.VERSION0)
    match = pattern.match("", timeout=2)
    if match is not None:
        raise ValueError
    return pattern


_VALIDATION_RANK = {
    Validation.CHECKSUM_VALID: 4,
    Validation.STRUCTURE_VALID: 4,
    Validation.CONTEXTUAL: 3,
    Validation.FORMAT_ONLY: 2,
    Validation.AMBIGUOUS: 1,
    Validation.CHECKSUM_INVALID: 0,
    Validation.INVALID: 0,
}


def _precedence(item: Evidence) -> tuple[int, int, int, str, int, int]:
    return (
        -item.priority, -_VALIDATION_RANK[item.validation], item.start - item.end,
        item.rule_id, item.start, item.end,
    )


def _resolve(segment_id: str, candidates: list[Evidence]) -> tuple[Finding, ...]:
    """Sweep connected overlaps, preserving every contributor and the full union."""
    findings = []
    group: list[Evidence] = []
    group_end = 0
    for candidate in sorted(set(candidates), key=lambda item: (item.start, item.end, item.rule_id)):
        if group and candidate.start >= group_end:
            findings.append(_resolve_group(segment_id, group, group_end))
            group = []
        group_end = max(group_end, candidate.end)
        group.append(candidate)
    if group:
        findings.append(_resolve_group(segment_id, group, group_end))
    return tuple(findings)


def _resolve_group(segment_id: str, group: list[Evidence], end: int) -> Finding:
    start = group[0].start
    evidence = tuple(sorted(group, key=_precedence))
    winner = evidence[0]
    requires_mask = (
        (winner.start, winner.end) != (start, end)
        or any(item.entity_type != winner.entity_type for item in evidence)
    )
    return Finding(segment_id, start, end, evidence, requires_mask)


def _extends_compact_email(item: Evidence, compact: list[tuple[int, int]]) -> bool:
    if item.rule_id != "email.spaced.v1" or not compact:
        return False
    index = bisect_left(compact, (item.start,))
    # Both grammars have one @. A complete compact address inside a spaced
    # candidate is stronger evidence than an adjoining punctuation fragment.
    return index < len(compact) and compact[index][1] <= item.end


class Detector:
    """Run an immutable set of local rules; a failed scan returns no partial result."""

    def __init__(self, *, extra_rules: tuple[Rule, ...] = (),
                 ner_model: NerModel | tuple[NerModel, ...] | None | object = PACKAGED,
                 corporate=None) -> None:
        """`ner_model` is one model or a tuple of models with disjoint categories, each serving the
        recognizers of its categories; `None` runs the rules alone (measurements and rule tests).
        `corporate` adds an organization's dictionaries and patterns (`corporate.CorporateRules`)."""
        try:
            if type(extra_rules) is not tuple:
                raise ValueError
            from .corporate import CorporateRules

            if corporate is not None and not isinstance(corporate, CorporateRules):
                raise ValueError
            if corporate is not None:
                extra_rules = extra_rules + corporate.pattern_rules()
            dictionaries = {language: corporate.recognizers(language) for language in LANGUAGES} if corporate else {}
            chosen = packaged_model() if ner_model is PACKAGED else ner_model
            models = () if chosen is None else chosen if type(chosen) is tuple else (chosen,)
            if not all(isinstance(model, NerModel) for model in models):
                raise ValueError
            owner = {}
            for model in models:
                if not model.entities or owner.keys() & model.entities:
                    raise ValueError
                owner.update(dict.fromkeys(model.entities, model))
            ner_rules = tuple(rule for rule in NER_RULES if rule.entity_type in owner)
            languages = list(LANGUAGES)
            self._nlp = NoOpNlpEngine(
                models=[{"lang_code": lang, "model_name": ""} for lang in languages]
            )
            self._nlp.load()
            registry = RecognizerRegistry(supported_languages=languages)
            rule_ids: set[str] = set()
            builtins = BASE_RULES + CONTEXT_RULES + PROSE_RULES
            dictionary_rules = tuple(recognizer.rule for recognizer in dictionaries.get(LANGUAGES[0], ()))
            rules = builtins + PRESIDIO_RULES + ner_rules + extra_rules + dictionary_rules
            self._builtin_ids = frozenset(rule.rule_id for rule in builtins + PRESIDIO_RULES)
            self.corporate_digest = None if corporate is None else corporate.digest
            self._ner_ids = frozenset(rule.rule_id for rule in ner_rules)
            self.ner_model_sha256 = "+".join(model.sha256 for model in models) or None
            self._models = models
            for rule in rules:
                if rule.rule_id in rule_ids:
                    raise ValueError
                rule_ids.add(rule.rule_id)
                if rule in PRESIDIO_RULES:
                    for language in rule.languages:
                        registry.add_recognizer(_PresidioRecognizer(rule, language))
                    continue
                if rule in ner_rules:
                    for language in rule.languages:
                        registry.add_recognizer(NerRecognizer(rule, language, owner[rule.entity_type]))
                    continue
                if rule in dictionary_rules:
                    for language in rule.languages:
                        registry.add_recognizer(next(item for item in dictionaries[language]
                                                     if item.rule.rule_id == rule.rule_id))
                    continue
                pattern = _compile_rule(rule)
                for language in rule.languages:
                    registry.add_recognizer(_RuleRecognizer(rule, language, pattern))
            registry.validate_nlp_engine_compatibility(self._nlp)
            self._registry = registry
            self._expected = {
                language: {rule.rule_id: rule.entity_type for rule in rules
                           if language == "mixed" or language in rule.languages}
                for language in (*LANGUAGES, "mixed")
            }
            # The registry is immutable after construction, so each language mode gets a
            # fixed execution plan once instead of querying the registry for every segment.
            self._plans = {
                language: self._plan(LANGUAGES if language == "mixed" else (language,), self._expected[language])
                for language in (*LANGUAGES, "mixed")
            }
            self._inventory = {lang: (frozenset(rules), frozenset(rules.values()))
                               for lang, rules in self._expected.items()}
            return
        except NerModelError:
            code = "NER_MODEL_UNAVAILABLE"
        except Exception:
            # Leave the handler before raising so even __context__ omits input details.
            code = "DETECTION_CONFIG_INVALID"
        raise DetectionError(code)

    def _plan(self, languages: tuple[str, ...], expected: dict[str, str]) -> tuple[_Step, ...]:
        steps: list[_Step] = []
        seen: set[str] = set()
        for language in languages:
            # Presidio's high-level analyzer deduplicates raw spans before callers
            # can enforce protection precedence. The local adapters use no NLP artifacts.
            for recognizer in self._registry.get_recognizers(language=language, all_fields=True):
                name = recognizer.name
                if name in seen:
                    continue
                entity = recognizer.rule.entity_type
                if expected.get(name) != entity:
                    raise ValueError
                seen.add(name)
                builtin = name in self._builtin_ids
                prose = builtin and name.startswith("prose.")
                steps.append(_Step(
                    recognizer, builtin,
                    min_digits=_MIN_DIGITS.get(name, int(entity in _DIGIT_ENTITIES)) if builtin else 0,
                    needs_at=builtin and entity == "EMAIL_ADDRESS",
                    needs_padding=builtin and name == "email.spaced.v1",
                    needs_plus=builtin and name == "phone.international.padded.v1",
                    needs_separator=builtin and (name.startswith("context.") or ".role." in name),
                    needs_upper=prose and entity == "PERSON",
                    needs_org=prose and entity == "ORGANIZATION",
                    # The model reads only texts within its qualified scope (NerModel.applies_to).
                    needs_model_scope=name in self._ner_ids,
                ))
        if seen != expected.keys():
            raise ValueError
        return tuple(steps)

    def prefetch(self, segments) -> None:
        """Prepare model artifacts for the next segments of a document in one batch (optional)."""
        texts = dict.fromkeys(segment.text for segment in segments if isinstance(segment, Segment))
        prefetch_models(self._models, texts)

    def release(self) -> None:
        for model in self._models:
            model.release()

    def detect(
        self, segment: Segment, *, language: str = "mixed",
        context: DetectionContext | None = None, structured: bool = False,
    ) -> tuple[Finding, ...]:
        return self.scan(segment, language=language, context=context, structured=structured).findings

    def scan(
        self, segment: Segment, *, language: str = "mixed",
        context: DetectionContext | None = None, structured: bool = False,
    ) -> DetectionReport:
        """`structured` marks a table cell, shared string, sheet name or Excel defined name: there a
        model finding on a one-word line is dropped, since the models were qualified on running
        text and mark structure words such as «Итого», «Сальдо» or "Max" as names (detection.v10)."""
        if not isinstance(segment, Segment):
            raise DetectionError("DETECTION_SEGMENT_INVALID")
        if type(language) is not str or language not in (*LANGUAGES, "mixed"):
            raise DetectionError("DETECTION_LANGUAGE_UNSUPPORTED")
        if type(structured) is not bool:
            raise DetectionError("DETECTION_CONTEXT_INVALID")
        try:
            if context is not None and type(context) is not DetectionContext:
                raise ValueError
            entities = context_entities(context) if context is not None else ()
        except ValueError:
            pass
        else:
            return self._scan(segment, language, entities, structured)
        raise DetectionError("DETECTION_CONTEXT_INVALID")

    def _scan(self, segment: Segment, language: str, entities: tuple[str, ...], structured: bool) -> DetectionReport:
        try:
            findings, expected = self._detect(segment, self._plans[language], self._expected[language], entities,
                                              structured)
            inventory = self._inventory[language] if not entities else (frozenset(expected), frozenset(expected.values()))
            return DetectionReport(segment.segment_id, language, findings, *inventory)
        except TimeoutError:
            code = "DETECTION_TIMEOUT"
        except Exception:
            code = "COVERAGE_INCOMPLETE"
        raise DetectionError(code)

    def _detect(
        self, segment: Segment, plan: tuple["_Step", ...], expected: dict[str, str], entities: tuple[str, ...],
        structured: bool = False,
    ) -> tuple[tuple[Finding, ...], dict[str, str]]:
        candidates: list[Evidence] = []
        source = DetectionText(segment.text)
        normalized = DetectionText.from_source(segment.text)
        text = normalized.text
        # Count only on short cells. For prose retain the constant-space
        # presence test and conservatively allow every digit rule on a hit.
        digits = len(_DIGIT.findall(text)) if len(text) <= 128 else (len(text) if _DIGIT.search(text) else 0)
        has_upper = _UPPER.search(text) is not None
        has_org_signal = has_upper or any(quote in text for quote in ('"', "«", "“"))
        has_label_separator = ":" in text or "=" in text
        has_at = "@" in text
        has_mail_padding = has_at and _MAIL_PADDING.search(text) is not None
        for step in plan:
            # These conditions are necessary for the corresponding built-in
            # patterns. A skipped pattern has a provably empty result.
            if ((step.min_digits > digits) or (step.needs_at and not has_at)
                    or (step.needs_padding and not has_mail_padding) or (step.needs_plus and "+" not in text)
                    or (step.needs_separator and not has_label_separator)
                    or (step.needs_upper and not has_upper) or (step.needs_org and not has_org_signal)
                    or (step.needs_model_scope and not step.recognizer.applies_to(segment.text))):
                continue
            recognizer = step.recognizer
            name = recognizer.name
            view = normalized if step.builtin else source
            results = recognizer.analyze(view.text, recognizer.supported_entities)
            for result in results:
                if name == "email.spaced.v1" and not (
                    " " in (value := text[result.start:result.end]) or "	" in value
                ):
                    continue
                item = recognizer.to_evidence(result, view)
                if structured and name in self._ner_ids and is_structured_stopword(segment.text, item.start, item.end):
                    continue
                # "et al." abbreviates further parties; its second word is never a name (detection.v21).
                if name in self._ner_ids:
                    if (segment.text[item.start:item.end] in FONTS
                            and _FONT_CONTEXT.search(segment.text, max(0, item.start - 32), item.start)):
                        continue
                    if segment.text[item.start:item.end].casefold() in _NOT_A_NAME:
                        continue
                    # "ИИН Армана" / "Петров Сергей, ИИН": a name never includes a leading or trailing identifier label.
                    leading = _NAME_HEAD.match(segment.text, item.start, item.end)
                    if leading is not None and leading.end() < item.end:
                        item = replace(item, start=leading.end())
                    trimmed = _NAME_TAIL.search(segment.text, item.start, item.end)
                    if trimmed is not None and trimmed.start() > item.start:
                        item = replace(item, end=trimmed.start())
                    # Kazakh organization hygiene (detection.v33) applies to Kazakh text only: the
                    # words, formulas and numerals it knows are Kazakh («LLC» is not a numeral).
                    if item.entity_type == "ORGANIZATION" and not KAZAKH_LETTERS.isdisjoint(segment.text):
                        head = _ORG_HEAD.match(segment.text, item.start, item.end)
                        if head is not None and head.end() < item.end:
                            item = replace(item, start=head.end())
                        tail = _ORG_TAIL.search(segment.text, item.start, item.end)
                        if tail is not None and tail.start() > item.start:
                            item = replace(item, end=tail.start())
                        if (segment.text[item.end:item.end + 1] in "-‐‑"
                                and _ORG_POSITION_PREFIX.search(segment.text, item.start, item.end)):
                            continue  # «... денсаулық сақтау вице-министрі»: a person's position
                        title = _KK_POSITION_TITLE.search(segment.text, item.start, item.end)
                        if title is not None and title.start() > item.start:
                            item = replace(item, end=title.start())
                        if _KK_ORG_BOUNDARY:
                            wider = _kk_org_boundary(segment.text, item.start, item.end)
                            if wider != (item.start, item.end):
                                item = replace(item, start=wider[0], end=wider[1])
                        value = segment.text[item.start:item.end]
                        words = value.split()
                        if (_KK_PERSON_POSITION.search(value) and not _AKIM_APPARATUS.match(segment.text, item.end)
                                or (len(words) == 1 and _KK_GENERIC_ORG.fullmatch(value.strip(" «»\"“”")))
                                or _ROMAN_NUMERAL.fullmatch(value.strip(" «»\"“”"))
                                or _KK_REFERENCE_BANK.search(value)
                                or _KK_SYSTEM_AFTER.match(segment.text[item.end:item.end + 80])
                                or (not _KK_ENDS_WITH_TYPE.search(value)
                                    and _KK_TITLE_AFTER.match(segment.text[item.end:item.end + 120]) is not None
                                    and not any(ch in segment.text[item.end:item.end + _KK_TITLE_AFTER.match(
                                        segment.text[item.end:item.end + 120]).end()] for ch in ".;:«»\"\n"))
                                # a heading line holding only the state opens a multi-line institution name
                                or (_KK_STATE_ONLY.fullmatch(value.strip(" «»\"“”,"))
                                    and segment.text.strip(" \t\u00a0:,.") != value.strip())
                                # lower-case words only, no number or quote: a common noun phrase
                                # («актілерінің», «аудандық мәслихат»), never a name (KazNERD keeps
                                # numbered units such as «41-інші мектепте»)
                                or (not any(char.isupper() or char.isdigit() or char in "«\"“" for char in value)
                                    and (len(words) == 1 or all(_KK_GENERIC_ORG.fullmatch(word)
                                                                or _KK_UNIT_ADJECTIVE.fullmatch(word) for word in words)))):
                            continue
                    value = segment.text[item.start:item.end]
                    if item.entity_type == "ORGANIZATION" and (_generic_heading(value) or _non_identifying_org(value)):
                        continue
                    if (item.entity_type == "ORGANIZATION"
                            and _BANK_FIELD_HEADING.fullmatch(value)
                            and segment.text[item.end:].lstrip(" \t\u00a0").startswith(":")):
                        continue
                    if value.endswith(".") and len(value) > 1 and not _KEEPS_DOT.search(value):
                        item = replace(item, end=item.end - 1)
                if (name in self._ner_ids and _ET_AL.fullmatch(segment.text, item.start, item.end)
                        and segment.text[max(0, item.start - 3):item.start].casefold() == "et "):
                    continue
                if (name in {"email.spaced.v1", "phone.international.padded.v1", "phone.nanp.v1",
                             "phone.national.label.v1", "kz.iban.label.v1",
                             "case.number.label.v1", "case.number.registry.v1",
                             "case.number.parenthesized.v1"}
                        and item.validation is Validation.INVALID):
                    continue
                if (name in {"ru.snils.formatted.v1", "kz.iin.grouped.v1", "kz.bin.grouped.v1",
                             "kz.iin.bare.v1", "kz.bin.bare.v1"}
                        and item.validation is not Validation.CHECKSUM_VALID):
                    continue
                if name == "phone.kz_ru.v1":
                    value = text[result.start:result.end]
                    if not phone_evidence_allowed(text, result.start, value, item.validation):
                        continue
                    if value.startswith("7"):
                        item = replace(item, validation=Validation.AMBIGUOUS)
                elif name.startswith("phone.international.") and (
                    item.validation is Validation.INVALID and text[result.start:result.end].startswith("00")
                ):
                    continue
                # A compatibility-folded bare number needs corroboration.
                # Explicit labels and schema-provided fields have separate rules.
                if name == "kz.identifier.shape.v1":
                    value = view.text[result.start:result.end]
                    if kz_identifier_kind(value) is not None and value == segment.read_span(item.start, item.end):
                        continue  # Found as an IIN or a BIN by kz.iin.bare.v1 / kz.bin.bare.v1.
                    if (value != segment.read_span(item.start, item.end)
                            and Validation.CHECKSUM_VALID not in (validate_iin(value), validate_bin(value))):
                        continue
                candidates.append(item)
        if entities:
            expected = expected.copy()
        start = len(segment.text) - len(segment.text.lstrip())
        end = len(segment.text.rstrip())
        confirmed_fields: set[tuple[str, int, int]] = set()
        for entity in entities:
            rule_id = f"field.{entity.lower()}.v1"
            expected[rule_id] = entity
            if start < end:
                field_text = DetectionText.from_source(segment.read_span(start, end))
                validation = (Validation.AMBIGUOUS if field_text.omissions or not field_text.text
                              else validate_field(entity, field_text.text))
                candidates.append(Evidence(entity, start, end, rule_id, 0.9, validation, 20))
                if _VALIDATION_RANK[validation] >= 3:
                    confirmed_fields.add((entity, start, end))
        specific_ids = {
            (item.start, item.end) for item in candidates if item.entity_type in {"KZ_IIN", "KZ_BIN"}
        }
        compact_emails = sorted((item.start, item.end) for item in candidates
                                if item.rule_id == "email.format.v1"
                                and item.validation is Validation.STRUCTURE_VALID)
        # The organization's own code («ДОГ-2024/17» as CORPORATE_ID) names its category; a contract
        # number found inside it adds nothing and would only force an unrestorable mask (detection.v23).
        corporate = [(item.start, item.end) for item in candidates if item.rule_id.startswith("corp.")]
        findings = _resolve(segment.segment_id, [
            item for item in candidates
            if not (item.rule_id == "prose.contract.number.v1"
                    and any(start <= item.start and item.end <= end for start, end in corporate))
            and not (item.rule_id == "kz.identifier.shape.v1" and (item.start, item.end) in specific_ids)
            and not _extends_compact_email(item, compact_emails)
            and not ((item.rule_id.startswith(("prose.", "ner."))
                      or (item.rule_id == "phone.kz_ru.v1" and item.validation is Validation.AMBIGUOUS))
                     and (item.entity_type, item.start, item.end) in confirmed_fields)
        ])
        return findings, expected

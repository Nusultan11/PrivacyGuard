"""Limited label grammars and context furnished by an approved local schema."""

from collections.abc import Callable
from dataclasses import dataclass, field
from unicodedata import normalize

import regex

from .detection_rules import LANGUAGES, Rule
from .validation import (
    Validation,
    validate_bin,
    validate_document,
    validate_email,
    validate_iban,
    validate_iin,
    validate_phone,
    validate_ru_bank_account,
    validate_ru_bik,
    validate_ru_inn,
    validate_ru_ogrn,
    validate_snils,
)


@dataclass(frozen=True, slots=True)
class DetectionContext:
    """Supply only schema-confirmed labels. Do not copy untrusted doc headings here."""

    field_name: str | None = field(default=None, repr=False)
    header: str | None = field(default=None, repr=False)
    metadata_key: str | None = field(default=None, repr=False)


_SPACE = r"[ \t\u00a0]"
_WORD = r"(?-i:[\p{Lu}][\p{Latin}\p{Cyrillic}\p{M}]*(?:[-'’][\p{Latin}\p{Cyrillic}\p{M}]+)*)"
_INITIAL = r"(?-i:[\p{Lu}]\.)"
_INITIALS = rf"{_INITIAL}(?:{_SPACE}*{_INITIAL})?"
_NAME = rf"(?:{_WORD}(?:{_SPACE}+{_WORD}){{1,3}}|{_INITIALS}{_SPACE}*{_WORD}|{_WORD}{_SPACE}+{_INITIALS})"
_LINE = r"[^;\r\n]"
_ADDRESS = (
    rf"(?={_LINE}{{0,180}}?(?:\b(?:көшесі|көше|к-сі|көш\.|шағынауданы|ықшамауданы|даңғылы|даңғ\.|"
    rf"үй|пәтер|ул\.|улица|проспект|пр-т|пр-кт|пр\.|пл\.|мкр\.|микрорайон|пер\.|бул\.|шоссе|д\.|дом|кв\.|"
    rf"street|st\.|road|rd\.|avenue|ave\.|lane|ln\.|drive|dr\.|boulevard|blvd\.|parkway|pkwy\.|"
    rf"court|ct\.|square|sq\.|plaza|place|p\.?o\.?[ \t]+box)\b|"
    rf"\b(?:ул|д|кв|пр|пл|мкр|пер|бул|көш|даңғ|st|rd|ave|ln|dr|blvd|ct|sq)\.))?"
    rf"(?={_LINE}{{0,180}}?(?:көшесі|көше|к-сі|шағынауданы|ықшамауданы|даңғылы|үй|пәтер|"
    rf"ул\.|улица|проспект|пр-т|пр-кт|пр\.|пл\.|мкр\.|микрорайон|пер\.|бул\.|шоссе|д\.|дом|кв\.|"
    rf"street|st\.|road|rd\.|avenue|ave\.|lane|ln\.|drive|dr\.|boulevard|blvd\.|parkway|pkwy\.|"
    rf"court|ct\.|square|sq\.|plaza|place|p\.?o\.?[ \t]+box))"
    rf"(?={_LINE}{{0,180}}?[0-9])[\p{{L}}0-9]{_LINE}{{0,178}}?[\p{{L}}\p{{M}}0-9]"
)
_ORG = (
    rf"(?:[«\"“][^»\"”;\r\n]{{1,100}}[»\"”]|[\p{{L}}0-9]{_LINE}{{0,126}}?[\p{{L}}\p{{M}}0-9»\"”])"
    r"(?:[ \t\u00a0]+(?:LLC|Ltd\.?|Inc\.?|ЖШС|АҚ|ТОО|ООО|АО))?"
)
_AMOUNT_NUMBER = r"[0-9]+(?:[ ,.\u00a0][0-9]{3})*(?:[.,][0-9]{1,2})?"
_SCALE = r"(?:тыс\.?|млн\.?|млрд\.?|thousand|million|billion|K|M|B)"
# Kazakh case forms of the tenge («теңгені», «теңгеге») and Russian forms of the rouble and dollar
# belong to the sum (detection.v23).
_MONEY = (
    r"(?:KZT|RUB|USD|EUR|GBP|CHF|CNY|₸|₽|\$|€|£|¥|теңге(?:ні|ге|ден|мен|нің|лік|дей)?|тенге|тг\.?|"
    r"руб(?:\.|лей|ля|ль|лями|лях)?|долл(?:\.|ар(?:ов|а|ы|ах|ами)?)?|евро)"
)
_AMOUNT = (
    rf"(?:{_MONEY}{_SPACE}*{_AMOUNT_NUMBER}(?:{_SPACE}*{_SCALE}\b)?|"
    rf"{_AMOUNT_NUMBER}(?:{_SPACE}*{_SCALE})?{_SPACE}*(?:{_MONEY}|%))"
)
_TERMS = rf"[\p{{L}}0-9]{_LINE}{{0,238}}?{_SPACE}[\p{{L}}0-9]{_LINE}{{0,238}}?[\p{{L}}\p{{M}}0-9]"
_END = rf"(?=\.?{_SPACE}*(?:[;\r\n]|\Z))"

# Each entity lists explicit labels in application-language order (kk, ru, en).
_CONTEXTUAL = {
    "PERSON": (
        _NAME, (("аты-жөні", "толық аты", "қызметкердің аты", "тегі", "клиент", "жауапты", "орындаушы"),
                ("фио", "ф.и.о.", "полное имя", "имя сотрудника", "фамилия", "имя", "фамилия и имя",
                 "фамилия имя отчество", "клиент", "сотрудник", "менеджер", "исполнитель",
                 "ответственный", "получатель", "директор", "руководитель"),
                ("full name", "employee name", "contact name", "surname", "last name", "first name",
                 "name", "client", "employee", "manager", "recipient", "owner")),
    ),
    "ADDRESS": (
        _ADDRESS, (("мекенжай", "мекенжайы", "тұрғылықты мекенжай", "пошта мекенжайы", "заңды мекенжай"),
                   ("адрес", "почтовый адрес", "адрес проживания", "адрес регистрации", "юридический адрес", "фактический адрес"),
                   ("street address", "postal address", "home address", "mailing address", "billing address", "address")),
    ),
    "ORGANIZATION": (
        _ORG, (("ұйым", "ұйым атауы", "компания атауы", "жеткізуші", "тапсырыс беруші"),
               ("организация", "компания", "название компании", "контрагент", "поставщик", "заказчик", "подрядчик"),
               ("organization", "organisation", "company", "company name", "vendor", "supplier", "counterparty")),
    ),
    "COMMERCIAL_AMOUNT": (
        _AMOUNT, (("өзіндік құн", "бірлік бағасы", "маржа", "шарт сомасы", "жалақы", "еңбекақы", "несие лимиті"),
                  ("себестоимость", "цена за единицу", "маржа", "сумма договора", "выручка", "оклад", "зарплата",
                   "заработная плата", "вознаграждение", "кредитный лимит", "бюджет проекта", "цена контракта"),
                  ("unit price", "margin", "contract value", "cost price", "revenue", "salary", "base salary",
                   "annual salary", "compensation", "credit limit", "liability cap", "license fee")),
    ),
    "COMMERCIAL_TERMS": (
        _TERMS, (("шарт талаптары", "коммерциялық талаптар", "төлем шарттары", "құпиялылық талаптары"),
                 ("условия договора", "коммерческие условия", "условия оплаты", "условия конфиденциальности",
                  "штрафные санкции"),
                 ("contract terms", "commercial terms", "payment terms", "exclusivity terms", "non-compete terms")),
    ),
}


# An organization or an address in a field ends before the requisites that follow it on the same line
# ("Поставщик: ТОО «Алтын Жол Сервис», БИН 150440000122"), so the name never absorbs them (detection.v22).
_REQUISITE = (
    r"(?:БИН|БСН|ИИН|ЖСН|ИНН|КПП|ОГРНИП|ОГРН|БИК|ИИК|ЖСК|IBAN|BIN|IIN|INN|р/с|к/с|тел\.?|телефон|факс|fax|"
    r"phone|e-mail|email|почта|адрес|мекенжай|address)"
)
_FIELD_END = rf"(?:{_END}|(?={_SPACE}*[,(]{_SPACE}*{_REQUISITE}(?![\p{{L}}])))"


def _labelled(pattern: str, labels: tuple[str, ...], end: str = _END) -> str:
    alternatives = "|".join(regex.escape(label) for label in labels)
    return rf"(?<!\w)(?:{alternatives}){_SPACE}*[:=]{_SPACE}*(?P<value>{pattern}){end}"


def _contextual(_: str) -> Validation:
    return Validation.CONTEXTUAL


CONTEXT_RULES = tuple(
    Rule(f"context.{entity.lower()}.{lang}.v1", entity,
         _labelled(pattern, labels, _FIELD_END if entity in ("ORGANIZATION", "ADDRESS") else _END), 0.65,
         languages=(lang,), validator=_contextual)
    for entity, (pattern, locales) in _CONTEXTUAL.items()
    for lang, labels in zip(LANGUAGES, locales, strict=True)
)

_FIELD_VALIDATORS: dict[str, Callable[[str], Validation]] = {
    "KZ_IIN": validate_iin,
    "KZ_BIN": validate_bin,
    "RU_SNILS": validate_snils,
    "RU_INN": validate_ru_inn,
    "RU_OGRN": validate_ru_ogrn,
    "RU_BIK": validate_ru_bik,
    "RU_BANK_ACCOUNT": validate_ru_bank_account,
    "IBAN_CODE": validate_iban,
    "PHONE_NUMBER": validate_phone,
    "EMAIL_ADDRESS": validate_email,
    "DOCUMENT_NUMBER": validate_document,
}
_FIELD_PATTERNS = {
    entity: regex.compile(pattern, regex.IGNORECASE | regex.VERSION0)
    for entity, (pattern, _) in _CONTEXTUAL.items()
}
_FORMAL_ALIASES = {
    "KZ_IIN": ("жсн", "иин", "iin", "kz_iin", "жеке сәйкестендіру нөмірі",
               "индивидуальный идентификационный номер"),
    "KZ_BIN": ("бсн", "бин", "bin", "kz_bin", "бизнес-сәйкестендіру нөмірі",
               "бизнес-идентификационный номер"),
    "RU_SNILS": ("снилс", "snils", "ru_snils", "страховой номер индивидуального лицевого счета",
                 "страховой номер индивидуального лицевого счёта"),
    "RU_INN": ("инн", "ru_inn"),
    "RU_OGRN": ("огрн", "огрнип", "ru_ogrn"),
    "RU_BIK": ("бик", "ru_bik"),
    "RU_BANK_ACCOUNT": ("ru_bank_account", "корр. счет", "корр. счёт", "корреспондентский счет",
                        "корреспондентский счёт", "к/с"),
    "IBAN_CODE": ("iban", "iban_code", "иик", "жск", "р/с", "расчетный счет", "расчётный счёт",
                  "банк шоты", "банковский счёт", "банковский счет", "bank account", "account number"),
    "PHONE_NUMBER": ("phone", "phone_number", "телефон", "байланыс телефоны", "телефон нөмірі",
                     "ұялы телефон", "мобильный", "моб. телефон", "факс", "fax"),
    "EMAIL_ADDRESS": ("email", "email_address", "e-mail", "электронная почта", "электрондық пошта"),
    "DOCUMENT_NUMBER": ("document_number", "passport number", "passport no.", "id number", "identity card",
                        "номер документа", "номер паспорта", "удостоверение личности", "құжат нөмірі", "куәлік нөмірі"),
}
_ALIASES = {label: entity for entity, labels in _FORMAL_ALIASES.items() for label in labels}
_ALIASES.update(
    (label, entity)
    for entity, (_, locales) in _CONTEXTUAL.items()
    for label in (entity.lower(), *(label for labels in locales for label in labels))
)


def context_entities(context: DetectionContext) -> tuple[str, ...]:
    entities = set()
    for label in (context.field_name, context.header, context.metadata_key):
        if label is None:
            continue
        if type(label) is not str or not 1 <= len(label) <= 120 or not label.strip():
            raise ValueError
        key = " ".join(normalize("NFC", label).casefold().split())
        if key in _ALIASES:
            entities.add(_ALIASES[key])
    return tuple(sorted(entities))


def validate_field(entity: str, value: str) -> Validation:
    pattern = _FIELD_PATTERNS.get(entity)
    if pattern is not None and pattern.fullmatch(value, timeout=2) is None:
        return Validation.AMBIGUOUS
    return _FIELD_VALIDATORS.get(entity, _contextual)(value)

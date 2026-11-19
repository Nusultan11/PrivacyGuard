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
    rf"(?={_LINE}{{0,160}}?\b(?:көшесі|көше|шағынауданы|даңғылы|ул\.|улица|проспект|д\.|"
    rf"street|st\.|road|rd\.|avenue|ave\.|lane|drive)\b|{_LINE}{{0,160}}?\b(?:ул|д|st|rd|ave)\.)"
    rf"(?={_LINE}{{0,160}}?[0-9])[\p{{L}}0-9]{_LINE}{{0,158}}?[\p{{L}}\p{{M}}0-9]"
)
_ORG = (
    rf"(?:[«\"“][^»\"”;\r\n]{{1,100}}[»\"”]|[\p{{L}}0-9]{_LINE}{{0,126}}?[\p{{L}}\p{{M}}0-9»\"”])"
    r"(?:[ \t\u00a0]+(?:LLC|Ltd\.?|Inc\.?|ЖШС|АҚ|ТОО|ООО|АО))?"
)
_AMOUNT_NUMBER = r"[0-9]+(?:[ ,.\u00a0][0-9]{3})*(?:[.,][0-9]{1,2})?"
_MONEY = r"(?:KZT|RUB|USD|EUR|GBP|₸|₽|\$|€|£|теңге|тенге|руб\.?)"
_AMOUNT = rf"(?:{_MONEY}{_SPACE}*{_AMOUNT_NUMBER}|{_AMOUNT_NUMBER}{_SPACE}*(?:{_MONEY}|%))"
_TERMS = rf"[\p{{L}}0-9]{_LINE}{{0,238}}?{_SPACE}[\p{{L}}0-9]{_LINE}{{0,238}}?[\p{{L}}\p{{M}}0-9]"
_END = rf"(?=\.?{_SPACE}*(?:[;\r\n]|\Z))"

# Each entity lists explicit labels in application-language order (kk, ru, en).
_CONTEXTUAL = {
    "PERSON": (
        _NAME, (("аты-жөні", "толық аты", "қызметкердің аты"),
                ("фио", "полное имя", "имя сотрудника"),
                ("full name", "employee name", "contact name")),
    ),
    "ADDRESS": (
        _ADDRESS, (("мекенжай", "мекенжайы", "тұрғылықты мекенжай"),
                   ("адрес", "почтовый адрес", "адрес проживания"),
                   ("street address", "postal address", "home address", "address")),
    ),
    "ORGANIZATION": (
        _ORG, (("ұйым", "ұйым атауы", "компания атауы"),
               ("организация", "компания", "название компании"),
               ("organization", "organisation", "company", "company name")),
    ),
    "COMMERCIAL_AMOUNT": (
        _AMOUNT, (("өзіндік құн", "бірлік бағасы", "маржа", "шарт сомасы"),
                  ("себестоимость", "цена за единицу", "маржа", "сумма договора", "выручка"),
                  ("unit price", "margin", "contract value", "cost price", "revenue")),
    ),
    "COMMERCIAL_TERMS": (
        _TERMS, (("шарт талаптары", "коммерциялық талаптар"),
                 ("условия договора", "коммерческие условия"),
                 ("contract terms", "commercial terms")),
    ),
}


def _labelled(pattern: str, labels: tuple[str, ...]) -> str:
    alternatives = "|".join(regex.escape(label) for label in labels)
    return rf"(?<!\w)(?:{alternatives}){_SPACE}*[:=]{_SPACE}*(?P<value>{pattern}){_END}"


def _contextual(_: str) -> Validation:
    return Validation.CONTEXTUAL


CONTEXT_RULES = tuple(
    Rule(f"context.{entity.lower()}.{lang}.v1", entity, _labelled(pattern, labels), 0.65,
         languages=(lang,), validator=_contextual)
    for entity, (pattern, locales) in _CONTEXTUAL.items()
    for lang, labels in zip(LANGUAGES, locales, strict=True)
)

_FIELD_VALIDATORS: dict[str, Callable[[str], Validation]] = {
    "KZ_IIN": validate_iin,
    "KZ_BIN": validate_bin,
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
    "IBAN_CODE": ("iban", "iban_code", "банк шоты", "банковский счёт"),
    "PHONE_NUMBER": ("phone", "phone_number", "телефон", "байланыс телефоны", "телефон нөмірі"),
    "EMAIL_ADDRESS": ("email", "email_address", "e-mail", "электронная почта", "электрондық пошта"),
    "DOCUMENT_NUMBER": ("document_number", "passport number", "passport no.", "номер документа",
                        "номер паспорта", "құжат нөмірі", "куәлік нөмірі"),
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

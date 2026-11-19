"""Trusted configuration and built-in patterns for rule-based detection."""

from collections.abc import Callable
from dataclasses import dataclass, field

import regex
from .validation import (
    DOCUMENT,
    EMAIL,
    Validation,
    validate_bin,
    validate_document,
    validate_email,
    validate_iban,
    validate_iin,
    validate_phone,
)


LANGUAGES = ("kk", "ru", "en")


@dataclass(frozen=True, slots=True)
class Rule:
    """A trusted local pattern; an optional 'value' group defines the finding."""

    rule_id: str
    entity_type: str
    pattern: str = field(repr=False)
    score: float
    priority: int = 0
    languages: tuple[str, ...] = LANGUAGES
    checksum: Callable[[str], bool] | None = field(default=None, repr=False)
    validator: Callable[[str], Validation] | None = field(default=None, repr=False)


_LABEL_GAP = r"(?:[ \t]*[:=№#–—-][ \t]*|[ \t]+)(?:\r?\n[ \t]*)?"
_IIN_ALIAS = r"(?:ЖСН|ИИН|IIN|JSN)"
_BIN_ALIAS = r"(?:БСН|БИН|BIN|BSN)"
_IIN_LABEL = (
    rf"(?<!\b{_BIN_ALIAS}[ \t]*/[ \t]*)"
    rf"\b(?:жеке сәйкестендіру нөмірі|индивидуальный идентификационный номер|{_IIN_ALIAS})\b"
    r"(?:[ \t]+(?:сотрудника|клиента|иесі|owner))?" + _LABEL_GAP
)
_BIN_LABEL = (
    rf"(?<!\b{_IIN_ALIAS}[ \t]*/[ \t]*)"
    rf"\b(?:бизнес[- ]сәйкестендіру нөмірі|бизнес[- ]идентификационный номер|{_BIN_ALIAS})\b"
    r"(?:[ \t]+(?:организации|компании|контрагента|ұйымның|company))?" + _LABEL_GAP
)
_KZ_ID = r"(?<!\w)[0-9]{12}(?!\w)"
_KZ_ID_LABELLED = (
    r"(?<!\w)(?:[0-9](?:[ \t-]?[0-9]){11}|[0-9]{6}[ \t]*\r?\n[ \t]*[0-9]{6})"
    r"(?!\w|[ \t-][0-9])"
)

_NUMBER_END = r"(?!\w|[-.\u00a0 ][0-9])"
_REGIONAL_PHONE = (
    r"(?<![\w+])(?<!\b00[ .-]?)(?:\+?7|8)[ .-]?(?:\([ ]?[0-9]{3}[ ]?\)|[0-9]{3})"
    r"[ .-]?[0-9]{3}(?:[ .-]?[0-9]{2}){2}"
)
_SNILS_LABEL = (
    r"(?<!\w)(?:СНИЛС|SNILS|страховой номер индивидуального лицевого сч[её]та)\b"
    r"(?:[ \t]+(?!(?:телефон|тел|phone|мобильный|mobile)\b)[\p{L}]{2,20}){0,4}"
    r"[ \t]*(?:[:=№#-][ \t]*)?"
)
_NON_PHONE_LABEL = regex.compile(_SNILS_LABEL + r"\Z", regex.IGNORECASE)


def phone_evidence_allowed(text: str, start: int, value: str, validation: Validation) -> bool:
    """Keep ambiguous explicit numbers; reject unsupported guesses for compact bare forms."""
    if value.startswith(("+", "00")):
        return True
    if _NON_PHONE_LABEL.search(text[max(0, start - 96):start]):
        return False
    return not value.isdecimal() or validation in {Validation.STRUCTURE_VALID, Validation.AMBIGUOUS}


BASE_RULES = (
    Rule(
        "email.format.v1", "EMAIL_ADDRESS",
        r"(?<![\w.!#$%&'*+/=?^\x60{|}~@-])"
        + EMAIL + r"(?![\w@-]|\.[\w.])",
        0.85, validator=validate_email,
    ),
    Rule(
        "phone.kz_ru.v1", "PHONE_NUMBER",
        _REGIONAL_PHONE + _NUMBER_END,
        0.8, priority=1, validator=validate_phone,
    ),
    Rule(
        "phone.international.v1", "PHONE_NUMBER",
        r"(?<![\w+])(?:\+|00)[1-9][0-9]{7,14}" + _NUMBER_END,
        0.65, validator=validate_phone,
    ),
    Rule(
        "phone.international.grouped.v1", "PHONE_NUMBER",
        r"(?<![\w+])(?:\+|00[ .-]?)(?=(?:[ .()-]{0,3}[0-9]){8})"
        r"[1-9][0-9]{0,2}(?:[ .-][0-9]{1,8}|[ .-]?\([ ]?[0-9]{1,5}[ ]?\)[ .-]?[0-9]{1,8})"
        r"(?:[ .-][0-9]{1,8}){0,5}"
        + _NUMBER_END,
        0.65, validator=validate_phone,
    ),
    Rule(
        "phone.national.label.v1", "PHONE_NUMBER",
        r"\b(?:тел\b\.?|(?:телефон(?: нөмірі)?|байланыс нөмірі|номер телефона|phone(?: number)?|mobile)\b)"
        + _LABEL_GAP +
        r"(?P<value>(?:\([0-9]{2,5}\)[ \u00a0-]?[0-9]{2,8}|[0-9]{2,12})"
        r"(?:[ \u00a0.-][0-9]{2,8}){0,4})" + _NUMBER_END,
        0.6, validator=validate_phone,
    ),
    Rule(
        "ru.snils.label.v1", "RU_SNILS",
        _SNILS_LABEL + r"(?P<value>(?<!\w)[0-9]{3}[ -]?[0-9]{3}[ -]?[0-9]{3}[ -]?[0-9]{2})" + _NUMBER_END,
        0.65, priority=10, validator=lambda _: Validation.AMBIGUOUS,
    ),
    Rule(
        "kz.iin.label.v1", "KZ_IIN",
        rf"{_IIN_LABEL}(?P<value>{_KZ_ID_LABELLED})", 0.8, priority=10, validator=validate_iin,
    ),
    Rule(
        "kz.bin.label.v1", "KZ_BIN",
        rf"{_BIN_LABEL}(?P<value>{_KZ_ID_LABELLED})", 0.8, priority=10, validator=validate_bin,
    ),
    Rule(
        "kz.identifier.combined_label.v1", "KZ_IDENTIFIER",
        rf"\b(?:{_IIN_ALIAS}[ \t]*/[ \t]*{_BIN_ALIAS}|{_BIN_ALIAS}[ \t]*/[ \t]*{_IIN_ALIAS})\b"
        + _LABEL_GAP + rf"(?P<value>{_KZ_ID_LABELLED})",
        0.7, priority=10, validator=lambda _: Validation.AMBIGUOUS,
    ),
    Rule(
        "kz.identifier.shape.v1", "KZ_IDENTIFIER",
        rf"(?<!{_IIN_LABEL}|{_BIN_LABEL})(?<!\+){_KZ_ID}", 0.45,
        validator=lambda _: Validation.AMBIGUOUS,
    ),
    Rule(
        "document.label.v1", "DOCUMENT_NUMBER",
        r"\b(?:номер (?:документа|паспорта|удостоверения(?: личности)?)|"
        r"(?:жеке )?куәлік(?:тің)?(?: нөмірі)?|төлқұжат(?:тың)?(?: нөмірі)?|"
        r"паспорт(?:а)?|удостоверени[ея](?: личности)?|passport|document)\b"
        r"(?:[ \t]+(?:no\.?|number|номер|нөмірі))?" + _LABEL_GAP +
        rf"(?P<value>(?<!\w){DOCUMENT}(?!\w|[ -][0-9]))",
        0.75, priority=10, validator=validate_document,
    ),
    Rule(
        "kz.iban.v1", "IBAN_CODE",
        r"(?<!\w)KZ[0-9]{2}(?:(?a:[A-Z0-9]){16}|"
        r"(?:[ \u00a0](?a:[A-Z0-9]){4}){4})(?!\w)",
        0.85, priority=10, validator=validate_iban,
    ),
    Rule(
        "kz.iban.label.v1", "IBAN_CODE",
        r"\b(?:IBAN|банк(?:тік)? шот(?:ы)?|банковский сч[её]т)\b" + _LABEL_GAP
        + r"(?P<value>[KК][ZЗ][ \t-]?[0-9]{2}(?:[ \t-]?[\p{Latin}\p{Cyrillic}0-9]){16})"
        r"(?!\w|[ \t-][0-9])",
        0.7, priority=9, validator=validate_iban,
    ),
)

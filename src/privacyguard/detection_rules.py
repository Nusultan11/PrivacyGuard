"""Trusted configuration and built-in patterns for rule-based detection."""

from collections.abc import Callable
from dataclasses import dataclass, field

import regex
from .validation import (
    DOCUMENT,
    EMAIL,
    EMAIL_SPACED,
    Validation,
    kz_identifier_kind,
    validate_bin,
    validate_case_number,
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
    validate_spaced_email,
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
    r"(?<!\w)(?:[0-9](?:[ \t\u00a0.-]?[0-9]){11}|[0-9]{6}[ \t]*\r?\n[ \t]*[0-9]{6}|"
    r"[0-9]{4}[ \t]*\r?\n[ \t]*[0-9]{4}[ \t]*\r?\n[ \t]*[0-9]{4})"
    r"(?!\w|[ \t-][0-9])"
)

_NUMBER_END = r"(?!\w|[-.\u00a0 ][0-9])"
_MAIL_START = r"(?<![\w.!#$%&'*+/=?^\x60{|}~@-])"
_MAIL_END = r"(?![\w@-]|\.[\w.])"
_REGIONAL_PHONE = (
    r"(?<![\w+])(?<!\b00[ .\u00a0-]?)(?:\+?7|8)[ .\u00a0-]?(?:\([ ]?[0-9]{3}[ ]?\)|[0-9]{3})"
    r"[ .\u00a0-]?[0-9]{3}(?:[ .\u00a0-]?[0-9]{2}){2}"
)
_SNILS_LABEL = (
    r"(?<!\w)(?:СНИЛС|SNILS|страховой номер индивидуального лицевого сч[её]та)\b"
    r"(?:[ \t]+(?!(?:телефон|тел|phone|мобильный|mobile)\b)[\p{L}]{2,20}){0,4}"
    r"[ \t]*(?:[:=№#-][ \t]*)?(?:\r?\n[ \t]*)?"
)
_NON_PHONE_LABEL = regex.compile(_SNILS_LABEL + r"\Z", regex.IGNORECASE)
_SNILS_GAP = r"(?:[ \t\u00a0]{0,3}[-.][ \t\u00a0]{0,3}|[ \t\u00a0]{0,3})"
# «Паспорт РФ», «паспорт гражданина Республики Казахстан» (detection.v24).
_CITIZEN = (r"(?:[ \t]+(?:гражданина[ \t]+)?(?:РФ|РК|России|Российской[ \t]+Федерации|"
            r"Республики[ \t]+Казахстан))?")
_RU_PASSPORT_LABEL = rf"\bпаспорт(?:а|ные данные)?{_CITIZEN}"
_RU_PASSPORT_GAP = r"(?:[ \t]*[:,][ \t]*|[ \t]+)"
_RU_PASSPORT = r"[0-9]{2}[ \t-]?[0-9]{2}[ \t-]+[0-9]{6}|[0-9]{10}"
_RU_PASSPORT_SPLIT = rf"{_RU_PASSPORT_LABEL}{_RU_PASSPORT_GAP}серия[ \t]*[:№]?[ \t]*"
_PASSPORT_SERIES = r"[0-9]{2}[ \t-]?[0-9]{2}"
_PASSPORT_SEPARATOR = r"[ \t]*(?:,[ \t]*)?(?:номер[ \t]*[:№]?[ \t]*|№[ \t]*)"
_PASSPORT_NUMBER = r"[0-9]{6}(?!\w|[ -][0-9])"
_PHONE_LABEL = (
    r"\b(?:тел\b\.?|моб\.?(?:[ \t]+тел\.?)?|сот\.|факс|fax|"
    r"ұялы(?:[ \t]+тел\.?)?|"
    r"(?:телефон(?: нөмірі| для связи)?|байланыс (?:нөмірі|тел\.?|телефоны)|"
    r"номер телефона|phone(?: number)?|mobile(?: number)?)\b)"
)
_KZ_ID_GROUPED = (
    r"(?<!\w)(?:[0-9]{6}[ \t\u00a0-][0-9]{6}|[0-9]{4}(?:[ \t\u00a0-][0-9]{4}){2}|"
    r"[0-9]{3}(?:[ \t\u00a0-][0-9]{3}){3}|[0-9]{6}[ \t\u00a0-][0-9]{3}[ \t\u00a0-][0-9]{3})"
    r"(?!\w|[ \t\u00a0-][0-9])"
)

# Court cases, complaints and applications (CASE_NUMBER, detection.v20). A number counts only
# after its label: "application no.", "case No", "file nos.", "дело №", "по делу №", "іс №".
# A list after one label ("nos. 31706/10 and 33088/10", "№ 2-15/2024, 2-16/2024") is found
# item by item. The value needs a digit and a slash, a dash or at least three digits (checked by
# `validate_case_number`), so "Article 6" or "Protocol No. 1" never match.
_CASE_LABEL = (
    r"(?:\b(?:applications?|case|cases|files?|complaints?|petitions?|dockets?|appeals?)"
    r"[ \t\u00a0]*\(?[ \t\u00a0]*(?:nos?\.|numbers?|№)|"
    r"\b(?:номер(?:а|у|ом)?|№)[ \t\u00a0]+дела\b|"
    r"\b(?:(?:уголовн|гражданск|административн|арбитражн)\p{L}*[ \t\u00a0]+)?"
    r"(?:дел(?:о|а|у|ом|е)|жалоб(?:а|ы|е|у|ой)|материал(?:а|у|е)?)[ \t\u00a0]*№|"
    r"\b(?:іс(?:і|ті|тің|ке|те)?|шағым(?:ы|ды|ға)?)[ \t\u00a0]*№)"
)
_CASE_ITEM = r"[\p{L}0-9](?:[\p{L}0-9]|[-\u2010\u2011/:.](?=[\p{L}0-9])){0,40}"
_CASE_SEPARATOR = r"[ \t\u00a0]*(?:[,;&]|,?[ \t\u00a0]+(?:and|и|және|or|или))[ \t\u00a0]*(?:№[ \t\u00a0]*)?"
# A bare "no." or "nos." cites a case only with the application form of a court registry
# ("Prencipe v. Monaco, no. 43376/06"): three to six digits, a slash and a two-digit year; a
# joined range shares the year ("nos. 14553-14554/89"). In parentheses the same form needs no
# label ("an application (32340/96)", "Beet (47676/99)"), but four digits must not read as a
# year ("(1998/99)").
_CASE_REGISTRY = r"[0-9]{3,6}(?:[-\u2010\u2011][0-9]{3,6})?/[0-9]{2}(?![\w/])"
_CASE_PARENTHESIZED = r"(?<=(?<!\w)\([ \t\u00a0]*)(?!(?:19|20)[0-9]{2}/)[0-9]{4,6}/[0-9]{2}(?=[ \t\u00a0]*[),;])"
CASE_HEAD = (
    r"(?i:application|case|file|complaint|petition|docket|appeal|дел|жалоб|материал|іс|шағым|\bnos?\.)"
)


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
        _MAIL_START + EMAIL + _MAIL_END,
        0.85, validator=validate_email,
    ),
    Rule(
        "email.spaced.v1", "EMAIL_ADDRESS", _MAIL_START + EMAIL_SPACED + _MAIL_END,
        0.6, validator=validate_spaced_email,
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
        _PHONE_LABEL
        + _LABEL_GAP +
        r"(?P<value>(?:\([0-9]{2,5}\)[ \u00a0-]?[0-9]{2,8}|[0-9]{2,12})"
        r"(?:[ \u00a0.-][0-9]{2,8}){0,4})" + _NUMBER_END,
        0.6, validator=validate_phone,
    ),
    Rule(
        # North American numbers: "(302) 555-0147", "302-555-0147", "302.555.0147" (detection.v22).
        "phone.nanp.v1", "PHONE_NUMBER",
        r"(?<![\w+(.-])(?:\([2-9][0-9]{2}\)[ \u00a0]?[2-9][0-9]{2}[-. \u00a0][0-9]{4}|"
        r"[2-9][0-9]{2}-[2-9][0-9]{2}-[0-9]{4}|[2-9][0-9]{2}\.[2-9][0-9]{2}\.[0-9]{4})" + _NUMBER_END,
        # The country is inferred, so a valid number stays ambiguous like any national number.
        0.6, validator=lambda value: Validation.AMBIGUOUS if validate_phone(
            "+1" + "".join(c for c in value if "0" <= c <= "9")) is Validation.STRUCTURE_VALID else Validation.INVALID,
    ),
    Rule(
        "phone.international.padded.v1", "PHONE_NUMBER",
        r"(?<![\w+])\+[ \t]{1,3}[1-9](?:[ \t().-]{0,3}[0-9]){7,14}" + _NUMBER_END,
        0.6, validator=lambda value: validate_phone("+" + value[1:].lstrip(" \t")),
    ),
    Rule(
        "ru.snils.label.v1", "RU_SNILS",
        _SNILS_LABEL +
        rf"(?P<value>(?<!\w)(?:[0-9]{{3}}{_SNILS_GAP}){{3}}[0-9]{{2}})" + _NUMBER_END,
        0.75, priority=10, validator=validate_snils,
    ),
    Rule(
        "ru.snils.formatted.v1", "RU_SNILS",
        r"(?<!\w)(?:[0-9]{3}-[0-9]{3}-[0-9]{3}[ \t\u00a0-][0-9]{2}|"
        r"[0-9]{3}[ \t\u00a0][0-9]{3}[ \t\u00a0][0-9]{3}[ \t\u00a0-][0-9]{2})" + _NUMBER_END,
        0.75, priority=9, validator=validate_snils,
    ),
    Rule(
        "ru.passport.series.v1", "DOCUMENT_NUMBER",
        rf"(?:\bпаспортные данные{_RU_PASSPORT_GAP}(?:серия[ \t]+)?|"
        rf"\bпаспорта?{_CITIZEN}{_RU_PASSPORT_GAP}серия[ \t]+)"
        rf"(?P<value>{_RU_PASSPORT})(?!\w|[ -][0-9])",
        0.65, priority=9, validator=validate_document,
    ),
    Rule(
        "ru.passport.split_series.v1", "DOCUMENT_NUMBER",
        rf"{_RU_PASSPORT_SPLIT}(?P<value>{_PASSPORT_SERIES}){_PASSPORT_SEPARATOR}{_PASSPORT_NUMBER}",
        0.65, priority=10, validator=lambda _: Validation.AMBIGUOUS,
    ),
    Rule(
        "ru.passport.split_number.v1", "DOCUMENT_NUMBER",
        rf"{_RU_PASSPORT_SPLIT}{_PASSPORT_SERIES}{_PASSPORT_SEPARATOR}(?P<value>{_PASSPORT_NUMBER})",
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
    # A bare twelve-digit number whose checksum and structure fit only an IIN, or only a BIN, is that
    # identifier; one that fits both stays "IIN or BIN" (detection.v22).
    Rule(
        "kz.iin.bare.v1", "KZ_IIN",
        rf"(?<!{_IIN_LABEL}|{_BIN_LABEL})(?<!\+){_KZ_ID}", 0.75, priority=5,
        validator=lambda value: validate_iin(value) if kz_identifier_kind(value) == "KZ_IIN" else Validation.INVALID,
    ),
    Rule(
        "kz.bin.bare.v1", "KZ_BIN",
        rf"(?<!{_IIN_LABEL}|{_BIN_LABEL})(?<!\+){_KZ_ID}", 0.75, priority=5,
        validator=lambda value: validate_bin(value) if kz_identifier_kind(value) == "KZ_BIN" else Validation.INVALID,
    ),
    Rule(
        "kz.iin.grouped.v1", "KZ_IIN",
        rf"(?<!{_IIN_LABEL}|{_BIN_LABEL})(?<!\+){_KZ_ID_GROUPED}", 0.75,
        priority=5, validator=validate_iin,
    ),
    Rule(
        "kz.bin.grouped.v1", "KZ_BIN",
        rf"(?<!{_IIN_LABEL}|{_BIN_LABEL})(?<!\+){_KZ_ID_GROUPED}", 0.75,
        priority=5, validator=validate_bin,
    ),
    Rule(
        "document.label.v1", "DOCUMENT_NUMBER",
        r"\b(?:номер (?:документа|паспорта|удостоверения(?: личности)?)|"
        r"(?:жеке |жүргізуші )?куәлік(?:тің)?(?: нөмірі)?|төлқұжат(?:тың)?(?: нөмірі)?|"
        rf"(?:загран)?паспорт(?:а)?{_CITIZEN}|(?:водительск(?:ое|ого)[ \t]+)?удостоверени[ея](?: личности)?|"
        r"passport|document|identity card|driver'?s?[ \t]+licen[cs]e|id[ \t]+(?:no\.?|number))\b"
        r"(?:[ \t]+(?:no\.?|number|номер|нөмірі))?" + _LABEL_GAP +
        rf"(?P<value>(?<!\w){DOCUMENT}(?!\w|[ -][0-9]))",
        0.75, priority=10, validator=validate_document,
    ),
    Rule(
        "case.number.label.v1", "CASE_NUMBER",
        rf"(?<![\w/-])(?=[\p{{L}}0-9])"
        rf"(?<={_CASE_LABEL}[ \t\u00a0]*(?:{_CASE_ITEM}{_CASE_SEPARATOR})*)"
        rf"{_CASE_ITEM}(?![\w/-])",
        0.7, priority=8, validator=validate_case_number,
    ),
    Rule(
        "case.number.registry.v1", "CASE_NUMBER",
        rf"(?<![\w/-])(?=[0-9])(?<=\bnos?\.[ \t\u00a0]*(?:{_CASE_REGISTRY}{_CASE_SEPARATOR})*){_CASE_REGISTRY}",
        0.7, priority=8, validator=validate_case_number,
    ),
    Rule(
        "case.number.parenthesized.v1", "CASE_NUMBER", rf"(?<![\w/-]){_CASE_PARENTHESIZED}",
        0.7, priority=8, validator=validate_case_number,
    ),
    Rule(
        "kz.iban.v1", "IBAN_CODE",
        r"(?<!\w)KZ[0-9]{2}(?:(?a:[A-Z0-9]){16}|"
        r"(?:[ \u00a0-](?a:[A-Z0-9]){4}){4})(?!\w)",
        0.85, priority=10, validator=validate_iban,
    ),
    Rule(
        "kz.iban.label.v1", "IBAN_CODE",
        r"\b(?:IBAN|ИИК|ЖСК|р/с(?:ч)?\.?|расч[её]тный сч[её]т|"
        r"банк(?:тік)? шот(?:ы)?|банковский сч[её]т|bank account|current account)\b" + _LABEL_GAP
        + r"(?P<value>[KК][ZЗ][ \t\u00a0-]?[0-9]{2}(?:[ \t\u00a0-]?[\p{Latin}\p{Cyrillic}0-9]){16}|"
        r"[KК][ZЗ][0-9]{2}[ \t\u00a0-]?[\p{Latin}\p{Cyrillic}0-9]{4,12}[ \t]*\r?\n[ \t]*[\p{Latin}\p{Cyrillic}0-9]{4,12})"
        r"(?!\w|[ \t-][0-9])",
        0.7, priority=9, validator=validate_iban,
    ),
    Rule(
        "ru.inn.label.v1", "RU_INN",
        r"\bИНН(?:/КПП)?\b" + _LABEL_GAP + r"(?P<value>(?<!\w)(?:[0-9]{12}|[0-9]{10})(?!\w))",
        0.8, priority=10, languages=("ru",), validator=validate_ru_inn,
    ),
    Rule(
        "ru.ogrn.label.v1", "RU_OGRN",
        r"\bОГРН(?:ИП)?\b" + _LABEL_GAP + r"(?P<value>(?<!\w)(?:[0-9]{15}|[0-9]{13})(?!\w))",
        0.8, priority=10, languages=("ru",), validator=validate_ru_ogrn,
    ),
    Rule(
        "ru.bik.label.v1", "RU_BIK",
        r"\bБИК\b" + _LABEL_GAP + r"(?P<value>(?<!\w)04[0-9]{7}(?!\w))",
        0.75, priority=9, languages=("ru",), validator=validate_ru_bik,
    ),
    Rule(
        "ru.bank_account.label.v1", "RU_BANK_ACCOUNT",
        r"\b(?:р/с(?:ч)?\.?|к/с(?:ч)?\.?|расч[её]тный сч[её]т|корр(?:еспондентский|\.)? сч[её]т|"
        r"лицевой сч[её]т|банковский сч[её]т)\b" + _LABEL_GAP
        + r"(?P<value>(?<!\w)(?:30[12]|40[1-9]|42[36]|474)[0-9]{17}(?!\w))",
        0.8, priority=10, languages=("ru",), validator=validate_ru_bank_account,
    ),
)

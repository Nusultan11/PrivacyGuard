"""Trusted configuration and built-in patterns for rule-based detection."""

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum


LANGUAGES = ("kk", "ru", "en")


class Validation(StrEnum):
    FORMAT_ONLY = "format_only"
    CHECKSUM_VALID = "checksum_valid"
    CHECKSUM_INVALID = "checksum_invalid"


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


_IIN_LABEL = r"\b(?:ЖСН|ИИН|IIN)[ \t]*[:=№]?[ \t]*"
_BIN_LABEL = r"\b(?:БСН|БИН|BIN)[ \t]*[:=№]?[ \t]*"
_KZ_ID = r"(?<!\w)[0-9]{12}(?!\w)"


def _iban_checksum(value: str) -> bool:
    compact = "".join(value.split()).upper()
    rearranged = compact[4:] + compact[:4]
    digits = "".join(c if c.isdigit() else str(ord(c) - ord("A") + 10) for c in rearranged)
    return int(digits) % 97 == 1


BASE_RULES = (
    Rule(
        "email.format.v1", "EMAIL_ADDRESS",
        r"(?<![\w.!#$%&'*+/=?^\x60{|}~@-])"
        r"[\w!#$%&'*+/=?^\x60{|}~-]+(?:\.[\w!#$%&'*+/=?^\x60{|}~-]+)*@"
        r"(?:[^\W_](?:[^\W_]|-(?=[^\W_]))*\.)+"
        r"[^\W\d_]{2,63}(?![\w@-]|\.[\w.])",
        0.85,
    ),
    Rule(
        "phone.kz_ru.v1", "PHONE_NUMBER",
        r"(?<![\w+])(?:\+7|8)[ \u00a0-]?(?:\([0-9]{3}\)|[0-9]{3})"
        r"[ \u00a0-]?[0-9]{3}[ \u00a0-]?[0-9]{2}[ \u00a0-]?[0-9]{2}(?!\w)",
        0.8,
    ),
    Rule(
        "phone.international.v1", "PHONE_NUMBER",
        r"(?<![\w+])\+[1-9][0-9]{7,14}(?!\w)",
        0.65,
    ),
    Rule(
        "kz.iin.label.v1", "KZ_IIN",
        rf"{_IIN_LABEL}(?P<value>{_KZ_ID})", 0.8, priority=10,
    ),
    Rule(
        "kz.bin.label.v1", "KZ_BIN",
        rf"{_BIN_LABEL}(?P<value>{_KZ_ID})", 0.8, priority=10,
    ),
    Rule(
        "kz.identifier.shape.v1", "KZ_IDENTIFIER",
        rf"(?<!{_IIN_LABEL}|{_BIN_LABEL})(?<!\+){_KZ_ID}", 0.45,
    ),
    Rule(
        "document.label.v1", "DOCUMENT_NUMBER",
        r"\b(?:паспорт(?:а)?|удостоверение(?: личности)?|жеке куәлік|төлқұжат|"
        r"passport(?: number)?|document(?: number)?|номер документа)"
        r"[ \t]*[:=№#]?[ \t]*"
        r"(?P<value>(?<!\w)(?:(?a:[A-Z])[0-9]{8}|[0-9]{2} ?[0-9]{2} ?[0-9]{6}|"
        r"[0-9]{9})(?!\w))",
        0.75, priority=10,
    ),
    Rule(
        "kz.iban.v1", "IBAN_CODE",
        r"(?<!\w)KZ[0-9]{2}(?:(?a:[A-Z0-9]){16}|"
        r"(?:[ \u00a0](?a:[A-Z0-9]){4}){4})(?!\w)",
        0.85, priority=10, checksum=_iban_checksum,
    ),
)

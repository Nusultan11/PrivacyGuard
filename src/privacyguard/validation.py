"""Local structural checks. No check establishes issuance or ownership."""

import re
from datetime import date
from enum import StrEnum

import phonenumbers
import regex


_MAIL_ATOM = r"[\w!#$%&'*+/=?^\x60{|}~-]+"
_DOMAIN_LABEL = r"[\p{L}\p{N}](?:[\p{L}\p{N}\p{M}-]{0,61}[\p{L}\p{N}\p{M}])?"
_TOP_LEVEL = r"(?:xn--[a-z0-9](?:[a-z0-9-]{0,58}[a-z0-9])?|(?:\p{L}\p{M}*){2,63})"
EMAIL = rf"{_MAIL_ATOM}(?:\.{_MAIL_ATOM})*@(?:{_DOMAIN_LABEL}\.)+{_TOP_LEVEL}"
# Symmetric padding on dots/hyphens distinguishes breakage within an address
# from a sentence-final dot followed by another word. Never bridge a newline.
_PAD = r"[ \t]{1,3}"
_MAIL_DOT = rf"(?:\.|{_PAD}\.{_PAD})"
EMAIL_SPACED = (
    rf"{_MAIL_ATOM}(?:(?:{_MAIL_DOT}|{_PAD}-{_PAD}){_MAIL_ATOM}){{0,8}}"
    rf"[ \t]{{0,3}}@[ \t]{{0,3}}(?:{_DOMAIN_LABEL}(?:{_PAD}-{_PAD}{_DOMAIN_LABEL})*"
    rf"{_MAIL_DOT}){{1,6}}{_TOP_LEVEL}"
)
DOCUMENT = (
    r"(?:(?a:[A-Z])[ \u00a0-]?[0-9]{8}|(?a:[A-Z]{2})[ \u00a0-]?[0-9]{6,7}|"
    r"[0-9]{2}[ \u00a0-]?[0-9]{2}[ \u00a0-]?[0-9]{6}|[0-9]{2}[ \u00a0-]?[0-9]{7}|[0-9]{9})"
)
_EMAIL_PATTERN = regex.compile(EMAIL, regex.IGNORECASE | regex.VERSION0)


class Validation(StrEnum):
    FORMAT_ONLY = "format_only"
    CHECKSUM_VALID = "checksum_valid"
    CHECKSUM_INVALID = "checksum_invalid"
    STRUCTURE_VALID = "structure_valid"
    INVALID = "invalid"
    AMBIGUOUS = "ambiguous"
    CONTEXTUAL = "contextual"


def _id_checksum(value: str) -> bool:
    digits = [int(digit) for digit in value]
    check = sum(digit * weight for weight, digit in enumerate(digits[:11], 1)) % 11
    if check == 10:
        weights = (3, 4, 5, 6, 7, 8, 9, 10, 11, 1, 2)
        check = sum(digit * weight for digit, weight in zip(digits, weights)) % 11
    return check == digits[-1]


_CYR_TO_LATIN_IBAN = str.maketrans({
    "А": "A", "а": "A", "В": "B", "в": "B", "Е": "E", "е": "E",
    "З": "Z", "з": "Z", "К": "K", "к": "K", "М": "M", "м": "M",
    "Н": "H", "н": "H", "О": "O", "о": "O", "Р": "P", "р": "P",
    "С": "C", "с": "C", "Т": "T", "т": "T", "Х": "X", "х": "X",
})


def validate_iin(value: str) -> Validation:
    multiline = "\n" in value or "\r" in value
    if multiline and not re.fullmatch(
        r"(?:[0-9]{6}[ \t]*\r?\n[ \t]*[0-9]{6}|[0-9]{4}[ \t]*\r?\n[ \t]*[0-9]{4}[ \t]*\r?\n[ \t]*[0-9]{4})",
        value,
    ):
        return Validation.INVALID
    compact = re.sub(r"[ \t\u00a0\r\n.-]", "", value)
    if not re.fullmatch(r"[0-9]{12}", compact) or compact == "0" * 12:
        return Validation.INVALID
    if not _id_checksum(compact):
        return Validation.CHECKSUM_INVALID
    if multiline:
        return Validation.AMBIGUOUS
    # The current formation rule does not require a birth-date prefix.
    # Use the historical structure as corroboration, never to reject a checksum hit.
    century = int(compact[6])
    if not 1 <= century <= 6:
        return Validation.AMBIGUOUS
    try:
        date(1800 + 100 * ((century - 1) // 2) + int(compact[:2]),
             int(compact[2:4]), int(compact[4:6]))
    except ValueError:
        return Validation.AMBIGUOUS
    return Validation.CHECKSUM_VALID


def kz_identifier_kind(value: str) -> str | None:
    """KZ_IIN or KZ_BIN when only one identifier's checksum and structure fit the number."""
    iin, bin_ = validate_iin(value), validate_bin(value)
    if iin is Validation.CHECKSUM_VALID and bin_ is Validation.INVALID:
        return "KZ_IIN"
    if bin_ is Validation.CHECKSUM_VALID and iin is not Validation.CHECKSUM_VALID:
        return "KZ_BIN"
    return None


def validate_bin(value: str) -> Validation:
    multiline = "\n" in value or "\r" in value
    if multiline and not re.fullmatch(
        r"(?:[0-9]{6}[ \t]*\r?\n[ \t]*[0-9]{6}|[0-9]{4}[ \t]*\r?\n[ \t]*[0-9]{4}[ \t]*\r?\n[ \t]*[0-9]{4})",
        value,
    ):
        return Validation.INVALID
    compact = re.sub(r"[ \t\u00a0\r\n.-]", "", value)
    if not re.fullmatch(r"[0-9]{12}", compact) or compact == "0" * 12:
        return Validation.INVALID
    # Official KZ BIN structure: digits 3-4 month (01-12), digit 5 entity type (4=resident,
    # 5=non-resident, 6=joint IE/peasant farm), digit 6 attribute (0=head, 1=branch,
    # 2=representative, 3=joint peasant/farming enterprise when digit 5 is 6, 4=other subdivision).
    allowed_sixth = "01234" if compact[4] == "6" else "0124"
    if not 1 <= int(compact[2:4]) <= 12 or compact[4] in "0123" or compact[5] not in allowed_sixth:
        return Validation.INVALID
    if not _id_checksum(compact):
        return Validation.CHECKSUM_INVALID
    if multiline or compact[4] in "789":
        return Validation.AMBIGUOUS
    return Validation.CHECKSUM_VALID


def validate_snils(value: str) -> Validation:
    """Validate Russian SNILS (Federal Law 27-FZ, mod-101 weighted checksum)."""
    if not re.fullmatch(r"[0-9]{3}(?:[ \t\u00a0.-]{0,4}[0-9]{3}){2}[ \t\u00a0.-]{0,4}[0-9]{2}", value):
        return Validation.INVALID
    digits = re.sub(r"[^0-9]", "", value)
    if len(digits) != 11 or digits == "0" * 11:
        return Validation.INVALID
    # Numbers <= 001-001-998 predate the check-digit requirement.
    if int(digits[:9]) <= 1_001_998:
        return Validation.FORMAT_ONLY
    total = sum(int(digit) * (9 - index) for index, digit in enumerate(digits[:9]))
    expected = total % 101
    if expected >= 100:
        expected = 0
    return Validation.CHECKSUM_VALID if expected == int(digits[9:]) else Validation.CHECKSUM_INVALID


def validate_iban(value: str) -> Validation:
    folded = value.translate(_CYR_TO_LATIN_IBAN)
    homoglyph = folded != value
    if not folded.replace("\u00a0", "").isascii():
        return Validation.INVALID
    multiline = "\n" in folded or "\r" in folded
    if not multiline and re.search(r"[ \u00a0-]", folded) and not re.fullmatch(
        r"[A-Za-z0-9]{4}(?:[ \u00a0-][A-Za-z0-9]{4})*[ \u00a0-][A-Za-z0-9]{1,4}", folded,
    ):
        return Validation.INVALID
    compact = re.sub(r"[ \t\u00a0\r\n-]", "", folded).upper()
    if not compact.startswith("KZ"):
        return (
            Validation.AMBIGUOUS if re.fullmatch(r"[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}", compact)
            else Validation.INVALID
        )
    if not re.fullmatch(r"KZ[0-9]{5}[A-Z0-9]{13}", compact):
        return Validation.INVALID
    if not 2 <= int(compact[2:4]) <= 98:
        return Validation.CHECKSUM_INVALID
    rotated = compact[4:] + compact[:4]
    digits = "".join(c if c.isdigit() else str(ord(c) - ord("A") + 10) for c in rotated)
    if int(digits) % 97 != 1:
        return Validation.CHECKSUM_INVALID
    return Validation.AMBIGUOUS if (multiline or homoglyph) else Validation.CHECKSUM_VALID


def validate_ru_inn(value: str) -> Validation:
    """Validate Russian INN (10-digit organization or 12-digit individual tax ID, FNS mod-11 checksum)."""
    digits = re.sub(r"[ \t\u00a0-]", "", value)
    if not re.fullmatch(r"[0-9]{10}|[0-9]{12}", digits) or digits == "0" * len(digits):
        return Validation.INVALID
    nums = [int(c) for c in digits]
    if len(nums) == 10:
        w = (2, 4, 10, 3, 5, 9, 4, 6, 8)
        check = sum(a * b for a, b in zip(nums[:9], w)) % 11 % 10
        return Validation.CHECKSUM_VALID if check == nums[9] else Validation.CHECKSUM_INVALID
    w1 = (7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
    w2 = (3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
    c1 = sum(a * b for a, b in zip(nums[:10], w1)) % 11 % 10
    c2 = sum(a * b for a, b in zip(nums[:11], w2)) % 11 % 10
    return Validation.CHECKSUM_VALID if (c1 == nums[10] and c2 == nums[11]) else Validation.CHECKSUM_INVALID


def validate_ru_ogrn(value: str) -> Validation:
    """Validate Russian OGRN (13 digits, mod-11) or OGRNIP (15 digits, mod-13)."""
    digits = re.sub(r"[ \t\u00a0-]", "", value)
    if len(digits) == 13 and digits.isdecimal() and digits != "0" * 13:
        expected = (int(digits[:12]) % 11) % 10
        return Validation.CHECKSUM_VALID if expected == int(digits[12]) else Validation.CHECKSUM_INVALID
    if len(digits) == 15 and digits.isdecimal() and digits != "0" * 15:
        expected = (int(digits[:14]) % 13) % 10
        return Validation.CHECKSUM_VALID if expected == int(digits[14]) else Validation.CHECKSUM_INVALID
    return Validation.INVALID


def validate_ru_bik(value: str) -> Validation:
    """Validate Russian 9-digit bank BIK (prefix 04)."""
    digits = re.sub(r"[ \t\u00a0-]", "", value)
    if re.fullmatch(r"04[0-9]{7}", digits):
        return Validation.STRUCTURE_VALID
    return Validation.INVALID


def validate_ru_bank_account(value: str) -> Validation:
    """Validate Russian 20-digit settlement/correspondent bank account number."""
    digits = re.sub(r"[ \t\u00a0.-]", "", value)
    if re.fullmatch(r"(?:30[12]|40[1-9]|42[36]|474)[0-9]{17}", digits):
        return Validation.STRUCTURE_VALID
    return Validation.INVALID

def validate_phone(value: str) -> Validation:
    if not re.fullmatch(
        r"(?:\+?[0-9]+|\([ ]?[0-9]{2,5}[ ]?\)[ .\u00a0-]?[0-9]+)"
        r"(?:[ .\u00a0-][0-9]+|[ .\u00a0-]?\([ ]?[0-9]+[ ]?\)[ .\u00a0-]?[0-9]+)*", value
    ):
        return Validation.INVALID
    digits = "".join(c for c in value if "0" <= c <= "9")
    if value.startswith("+"):
        canonical = "+" + digits
    elif digits.startswith("00"):
        canonical = "+" + digits[2:]
    elif len(digits) == 11 and digits.startswith("7"):
        canonical = "+" + digits
    elif len(digits) == 11 and digits.startswith("8"):
        canonical = "+7" + digits[1:]
    else:
        return Validation.AMBIGUOUS if 7 <= len(digits) <= 12 else Validation.INVALID
    if not 8 <= len(digits) <= 15:
        return Validation.INVALID
    try:
        number = phonenumbers.parse(canonical, None)
    except phonenumbers.NumberParseException:
        return Validation.INVALID
    if phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164) != canonical:
        return Validation.INVALID
    return Validation.STRUCTURE_VALID if phonenumbers.is_valid_number(number) else Validation.INVALID


def validate_email(value: str) -> Validation:
    local, separator, domain = value.rpartition("@")
    local_bytes = len(local.encode("utf-8"))
    if (
        not separator or not 1 <= local_bytes <= 64 or len(domain) > 253
        or _EMAIL_PATTERN.fullmatch(value, timeout=2) is None
    ):
        return Validation.INVALID
    try:
        ascii_domain = domain.encode("idna")
    except UnicodeError:
        return Validation.INVALID
    if local_bytes + 1 + len(ascii_domain) > 254 or any(
        re.fullmatch(rb"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label) is None
        for label in ascii_domain.split(b".")
    ):
        return Validation.INVALID
    return Validation.STRUCTURE_VALID


def validate_spaced_email(value: str) -> Validation:
    compact = re.sub(r"[ \t]", "", value)
    return Validation.AMBIGUOUS if validate_email(compact) is Validation.STRUCTURE_VALID else Validation.INVALID


def validate_case_number(value: str) -> Validation:
    """A labelled court case, complaint or application number: a digit and a slash, a dash or
    at least three digits; a short word with a number ("1", "Article") is not a case number."""
    digits = sum(char.isascii() and char.isdigit() for char in value)
    if not digits or len(value) > 40 or not ("/" in value or "-" in value or "\u2010" in value
                                             or "\u2011" in value or digits >= 3):
        return Validation.INVALID
    if not "".join(char for char in value if char.isdigit()).strip("0"):
        return Validation.INVALID
    return Validation.FORMAT_ONLY


def validate_document(value: str) -> Validation:
    # Issuance and jurisdiction cannot be inferred from a shared label.
    if re.fullmatch(DOCUMENT, value, flags=re.IGNORECASE) is None:
        return Validation.INVALID
    digits = "".join(char for char in value if char.isascii() and char.isdigit())
    if not digits.strip("0"):
        return Validation.INVALID
    return Validation.FORMAT_ONLY

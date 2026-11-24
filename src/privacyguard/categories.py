"""One registry of protected categories, their user-facing names and protection rules."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Category:
    entity_type: str
    label: str
    """Short Russian name shown to people."""
    tag: str
    """Upper-case word used inside replacement labels, e.g. [ИМЯ-1]."""
    locked: bool
    """Identifiers that the default profile always hides; review cannot keep them in clear text."""
    description: str


_ITEMS = (
    Category("PERSON", "Имя", "ИМЯ", False, "Фамилия, имя или инициалы человека"),
    Category("PHONE_NUMBER", "Телефон", "ТЕЛЕФОН", False, "Номер телефона"),
    Category("EMAIL_ADDRESS", "Эл. почта", "ПОЧТА", False, "Адрес электронной почты"),
    Category("ADDRESS", "Адрес", "АДРЕС", False, "Почтовый адрес или адрес проживания"),
    Category("ORGANIZATION", "Организация", "ОРГАНИЗАЦИЯ", False, "Название компании или учреждения"),
    Category("KZ_IIN", "ИИН", "ИИН", True, "Индивидуальный идентификационный номер (Казахстан)"),
    Category("KZ_BIN", "БИН", "БИН", True, "Бизнес-идентификационный номер (Казахстан)"),
    Category("KZ_IDENTIFIER", "ИИН или БИН", "ИИН_БИН", True, "12-значный идентификатор (Казахстан)"),
    Category("DOCUMENT_NUMBER", "Номер документа", "ДОКУМЕНТ", True, "Паспорт, удостоверение личности"),
    Category("RU_SNILS", "СНИЛС", "СНИЛС", True, "Страховой номер (Россия)"),
    Category("IBAN_CODE", "Банковский счёт", "СЧЁТ", True, "Номер счёта IBAN"),
    Category("CREDIT_CARD", "Банковская карта", "КАРТА", True, "Номер платёжной карты"),
    Category("CRYPTO", "Криптокошелёк", "КОШЕЛЁК", True, "Адрес криптовалютного кошелька"),
    Category("IP_ADDRESS", "IP-адрес", "IP", False, "Сетевой адрес компьютера"),
    Category("COMMERCIAL_AMOUNT", "Сумма или цена", "СУММА", False, "Денежная сумма, цена, маржа"),
    Category("COMMERCIAL_TERMS", "Условия договора", "УСЛОВИЯ", False, "Коммерческие условия"),
    Category("SENSITIVE_OTHER", "Другое", "СКРЫТО", False, "Фрагмент, отмеченный вручную"),
)

CATEGORIES = {item.entity_type: item for item in _ITEMS}
REVIEW_ONLY = frozenset({"SENSITIVE_OTHER"})


def describe(entity_type: str) -> Category:
    """Return the category; unknown types get a neutral name and stay hidden."""
    return CATEGORIES.get(entity_type, Category(entity_type, "Чувствительные данные", "СКРЫТО", True, ""))

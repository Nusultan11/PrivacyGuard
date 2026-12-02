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
    Category("RU_INN", "ИНН", "ИНН", True, "Идентификационный номер налогоплательщика (Россия)"),
    Category("RU_OGRN", "ОГРН", "ОГРН", True, "Основной государственный регистрационный номер (Россия)"),
    Category("RU_BIK", "БИК", "БИК", False, "Банковский идентификационный код (Россия)"),
    Category("RU_BANK_ACCOUNT", "Банковский счёт (РФ)", "СЧЁТ_РФ", True, "20-значный расчётный или корреспондентский счёт"),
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


_RULE_HINTS = {
    "prose.amount.kk.v1": "цена или сумма",
    "prose.amount.ru.v1": "цена или сумма",
    "prose.amount.en.v1": "цена или лимит",
    "prose.terms.payment.ru.v1": "условия оплаты",
    "prose.terms.payment.kk.v1": "условия оплаты",
    "prose.terms.payment.en.v1": "условия оплаты",
    "prose.terms.advance.ru.v1": "аванс или отсрочка",
    "prose.terms.discount.en.v1": "скидка",
    "prose.terms.discount.cyrillic.v1": "скидка",
    "prose.terms.nda.v1": "конфиденциальность",
    "prose.terms.penalty.cyrillic.v1": "неустойка",
    "prose.terms.penalty.en.v1": "неустойка",
    "prose.terms.share.en.v1": "роялти или доля",
    "prose.terms.share.cyrillic.v1": "роялти или доля",
    "prose.terms.liability_cap.en.v1": "лимит ответственности",
    "prose.terms.liability_cap.cyrillic.v1": "лимит ответственности",
    "prose.terms.exclusivity.en.v1": "эксклюзивность",
    "prose.terms.exclusivity.cyrillic.v1": "эксклюзивность",
    "prose.terms.non_compete.en.v1": "запрет на конкуренцию",
    "prose.terms.no_solicit.en.v1": "запрет переманивания",
    "prose.terms.min_commit.en.v1": "минимальный объём",
    "prose.terms.min_commit.cyrillic.v1": "минимальный объём",
    "prose.terms.price_restrict.en.v1": "ценовое ограничение",
    "prose.terms.price_restrict.cyrillic.v1": "ценовое ограничение",
    "prose.terms.restrictive.cyrillic.v1": "ограничение конкуренции",
}


def rule_hint(rule_id: str) -> str:
    """Short plain-Russian hint explaining why a commercial fragment was marked for review."""
    return _RULE_HINTS.get(rule_id, "")

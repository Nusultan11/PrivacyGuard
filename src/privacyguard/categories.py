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
    Category("CASE_NUMBER", "Номер дела", "ДЕЛО", False, "Номер судебного дела, жалобы или заявления"),
    Category("CONTRACT_NUMBER", "Номер договора", "ДОГОВОР", False, "Номер договора, контракта или соглашения"),
    Category("COMMERCIAL_AMOUNT", "Сумма или цена", "СУММА", False, "Денежная сумма, цена, маржа"),
    Category("COMMERCIAL_TERMS", "Условия договора", "УСЛОВИЯ", False, "Коммерческие условия"),
    Category("CORPORATE_PROJECT", "Проект", "ПРОЕКТ", False, "Внутренний проект организации"),
    Category("CORPORATE_PRODUCT", "Продукт", "ПРОДУКТ", False, "Внутренний продукт или разработка"),
    Category("CORPORATE_TERM", "Внутренний термин", "ТЕРМИН", False, "Служебный термин организации"),
    Category("CORPORATE_ID", "Внутренний код", "КОД", False, "Внутренний номер или идентификатор организации"),
    Category("SENSITIVE_OTHER", "Другое", "СКРЫТО", False, "Фрагмент, отмеченный вручную"),
)

CATEGORIES = {item.entity_type: item for item in _ITEMS}
REVIEW_ONLY = frozenset({"SENSITIVE_OTHER"})


LANGUAGES = ("ru", "kk", "en")
# Kazakh and English names of every category: (label, description). Russian lives in `Category`.
_NAMES = {
    "PERSON": (("Аты-жөні", "Адамның тегі, аты немесе инициалдары"), ("Name", "A person's surname, name or initials")),
    "PHONE_NUMBER": (("Телефон", "Телефон нөмірі"), ("Phone", "Telephone number")),
    "EMAIL_ADDRESS": (("Эл. пошта", "Электрондық пошта мекенжайы"), ("E-mail", "E-mail address")),
    "ADDRESS": (("Мекенжай", "Пошта немесе тұрғылықты мекенжай"), ("Address", "Postal or home address")),
    "ORGANIZATION": (("Ұйым", "Компания немесе мекеме атауы"), ("Organization", "Company or institution name")),
    "KZ_IIN": (("ЖСН", "Жеке сәйкестендіру нөмірі (Қазақстан)"), ("IIN", "Individual identification number (Kazakhstan)")),
    "KZ_BIN": (("БСН", "Бизнес-сәйкестендіру нөмірі (Қазақстан)"), ("BIN", "Business identification number (Kazakhstan)")),
    "KZ_IDENTIFIER": (("ЖСН немесе БСН", "12 таңбалы сәйкестендіргіш (Қазақстан)"),
                      ("IIN or BIN", "12-digit identifier (Kazakhstan)")),
    "DOCUMENT_NUMBER": (("Құжат нөмірі", "Төлқұжат, жеке куәлік"), ("Document number", "Passport or identity card")),
    "RU_SNILS": (("СНИЛС", "Сақтандыру нөмірі (Ресей)"), ("SNILS", "Insurance number (Russia)")),
    "RU_INN": (("ИНН", "Салық төлеушінің нөмірі (Ресей)"), ("INN", "Taxpayer number (Russia)")),
    "RU_OGRN": (("ОГРН", "Мемлекеттік тіркеу нөмірі (Ресей)"), ("OGRN", "State registration number (Russia)")),
    "RU_BIK": (("БИК", "Банк сәйкестендіру коды (Ресей)"), ("BIK", "Bank identification code (Russia)")),
    "RU_BANK_ACCOUNT": (("Банк шоты (РФ)", "20 таңбалы есеп айырысу шоты"), ("Bank account (RU)", "20-digit bank account")),
    "IBAN_CODE": (("Банк шоты", "IBAN шот нөмірі"), ("Bank account", "IBAN account number")),
    "CREDIT_CARD": (("Банк картасы", "Төлем картасының нөмірі"), ("Bank card", "Payment card number")),
    "CRYPTO": (("Криптоәмиян", "Криптовалюта әмиянының мекенжайы"), ("Crypto wallet", "Cryptocurrency wallet address")),
    "IP_ADDRESS": (("IP-мекенжай", "Компьютердің желілік мекенжайы"), ("IP address", "Network address of a computer")),
    "CASE_NUMBER": (("Іс нөмірі", "Сот ісінің, шағымның немесе өтініштің нөмірі"),
                    ("Case number", "Number of a court case, complaint or application")),
    "CONTRACT_NUMBER": (("Шарт нөмірі", "Шарттың, келісімшарттың немесе келісімнің нөмірі"),
                        ("Contract number", "Number of a contract or agreement")),
    "COMMERCIAL_AMOUNT": (("Сома немесе баға", "Ақша сомасы, баға, үстеме"), ("Amount or price", "Money amount, price, margin")),
    "COMMERCIAL_TERMS": (("Шарт талаптары", "Коммерциялық талаптар"), ("Contract terms", "Commercial terms")),
    "CORPORATE_PROJECT": (("Жоба", "Ұйымның ішкі жобасы"), ("Project", "Internal project of the organization")),
    "CORPORATE_PRODUCT": (("Өнім", "Ішкі өнім немесе әзірлеме"), ("Product", "Internal product or development")),
    "CORPORATE_TERM": (("Ішкі термин", "Ұйымның қызметтік термині"), ("Internal term", "Internal term of the organization")),
    "CORPORATE_ID": (("Ішкі код", "Ұйымның ішкі нөмірі немесе сәйкестендіргіші"),
                     ("Internal code", "Internal number or identifier of the organization")),
    "SENSITIVE_OTHER": (("Басқа", "Қолмен белгіленген үзінді"), ("Other", "Fragment marked by hand")),
}


def localized(entity_type: str, language: str = "ru") -> tuple[str, str]:
    """(label, description) of a category in `ru`, `kk` or `en`; unknown categories stay neutral."""
    item = describe(entity_type)
    names = _NAMES.get(entity_type)
    if language == "kk" and names:
        return names[0]
    if language == "en" and names:
        return names[1]
    if entity_type not in CATEGORIES:
        return {"kk": ("Құпия деректер", ""), "en": ("Sensitive data", "")}.get(language, (item.label, ""))
    return item.label, item.description


def describe(entity_type: str) -> Category:
    """Return the category; unknown types get a neutral name and stay hidden."""
    return CATEGORIES.get(entity_type, Category(entity_type, "Чувствительные данные", "СКРЫТО", True, ""))


_RULE_HINTS = {
    "prose.amount.kk.v1": "цена или сумма",
    "prose.amount.ru.v1": "цена или сумма",
    "prose.amount.currency.v1": "цена или сумма",
    "prose.amount.en.v1": "цена или лимит",
    "prose.terms.payment.ru.v1": "условия оплаты",
    "prose.terms.payment.kk.v1": "условия оплаты",
    "prose.terms.payment.en.v1": "условия оплаты",
    "prose.terms.advance.ru.v1": "аванс или отсрочка",
    "prose.contract.number.v1": "номер договора",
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


_HINT_TRANSLATIONS = {
    "цена или сумма": ("баға немесе сома", "price or amount"),
    "цена или лимит": ("баға немесе лимит", "price or limit"),
    "условия оплаты": ("төлем талаптары", "payment terms"),
    "аванс или отсрочка": ("аванс немесе кейінге қалдыру", "advance or deferral"),
    "номер договора": ("шарт нөмірі", "contract number"),
    "скидка": ("жеңілдік", "discount"),
    "конфиденциальность": ("құпиялылық", "confidentiality"),
    "неустойка": ("тұрақсыздық айыбы", "penalty"),
    "роялти или доля": ("роялти немесе үлес", "royalty or share"),
    "лимит ответственности": ("жауапкершілік лимиті", "liability cap"),
    "эксклюзивность": ("эксклюзивтілік", "exclusivity"),
    "запрет на конкуренцию": ("бәсекелестікке тыйым", "non-compete"),
    "запрет переманивания": ("қызметкерлерді азғыруға тыйым", "non-solicitation"),
    "минимальный объём": ("ең аз көлем", "minimum commitment"),
    "ценовое ограничение": ("баға шектеуі", "price restriction"),
    "ограничение конкуренции": ("бәсекелестікті шектеу", "restriction of competition"),
}


def rule_hint(rule_id: str, language: str = "ru") -> str:
    """Short plain hint explaining why a commercial fragment was marked for review."""
    hint = _RULE_HINTS.get(rule_id, "")
    if hint and language in ("kk", "en"):
        return _HINT_TRANSLATIONS[hint][0 if language == "kk" else 1]
    return hint

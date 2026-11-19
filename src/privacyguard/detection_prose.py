"""Conservative cues for names, addresses, legal entities and trade terms."""

from .detection_context import _AMOUNT
from .detection_rules import Rule
from .validation import Validation


_S = r"[ \t]"
_WORD = r"(?-i:(?=\p{Lu}[\p{Ll}\p{M}’'-])\p{Lu}[\p{Ll}\p{M}]*(?:[’'-][\p{Lu}\p{Ll}][\p{Ll}\p{M}]*)*)"
_CYR = rf"(?=\p{{Cyrillic}}){_WORD}"
_INITIAL = r"(?-i:\p{Lu}\.)"
_PARTICLE = r"(?:(?:al|ben|da|de|del|di|du|ibn|la|le|van|von) )?"
_FULL_NAME = rf"{_WORD}{_S}+{_PARTICLE}{_WORD}(?:{_S}+{_WORD})?"
_NAME_BOUNDARY = r"(?![\w@'-])"
_HOUSE = r"[0-9]{1,5}(?:к[0-9]{1,4}|[A-ZА-Я]|[/-][0-9]{1,4})?(?![\w/-])"
_STREET_WORD = rf"(?:{_WORD}|[0-9]{{1,3}}(?:-я|-й|-ші|-шы|th|st|nd|rd))"
_STREET_NAME = rf"{_STREET_WORD}(?:{_S}+{_STREET_WORD}){{0,3}}"
_EN_ROAD = r"(?:Street|St\.?|Avenue|Ave\.?|Road|Rd\.?|Drive|Dr\.?|Lane|Ln\.?|Boulevard|Blvd\.?|Way|Court|Ct\.?|Terrace|Place|Highway)"
_RU_ROAD = r"(?:ул\.|улиц[аыеу]|проспект[аеу]?|пр-т|пер\.|переулок|наб\.|набережная|шоссе|бульвар|бул\.|проезд)"
_KK_ROAD = r"(?:көшесі|көше|даңғылы|шағынауданы|тұйығы|орам[ыі])"
_PLACE_NAME = rf"{_WORD}(?:{_S}+{_WORD})?"
_PLACE = rf"(?:(?:г\.|город|қ\.){_S}+{_PLACE_NAME}(?:{_S}*,)?|{_PLACE_NAME}{_S}*,){_S}+"
_HOUSE_MARK = rf"(?:(?:д\.|дом|үй|№){_S}*)?"
_UNIT = (
    rf"(?:(?:,{_S}*|{_S}+)(?:кв\.|квартир[аыеу]|офис|пәтер|корп\.|"
    rf"корпус|стр\.|строение|подъезд){_S}*[0-9]{{1,6}}(?!\w)){{0,3}}"
)
_RU_POST = rf"(?:,{_S}*(?:[0-9]{{6}}\b|[0-9]{{1,3}}{_S}*этаж\b))?"
_ASCII_LEGAL = r"(?:LLC|LLP|Ltd\.?|Inc\.?|Corp\.?|PLC|GmbH|Cooperative)"
_CYR_LEGAL = r"(?-i:ЖШС|АҚ|ҚБ|ТОО|ООО|ПАО|ОАО|ЗАО|АО|НКО)"
_QUOTED = r'(?:«[^«»;\r\n]{1,99}»|"[^";\r\n]{1,99}"|“[^“”;\r\n]{1,99}”)'
_ORG_WORD = rf"(?:{_WORD}|(?-i:\p{{Lu}}[\p{{L}}\p{{M}}]{{1,23}}))"
_ORG_NAME = rf"{_ORG_WORD}(?:{_S}+{_ORG_WORD}){{0,3}}"

_FIRST_NAMES = {
    "kk": (
        "Абат|Абылай|Айбар|Айбек|Айгерім|Айгүл|Айдана|Айдос|Айжан|Айзат|Айман|Айнұр|"
        "Айтжан|Ақбота|Алмас|Амангелді|Арман|Аружан|Асылбек|Әділ|Әлия|Әсел|Бауыржан|"
        "Бекзат|Берік|Болат|Гүлмира|Данияр|Дәурен|Ербол|Ержан|Ерлан|Ермек|Жанар|"
        "Жандос|Жанна|Жасұлан|Жомарт|Зере|Кенже|Мадина|Мақсат|Марат|Мейіржан|Меруерт|"
        "Мөлдір|Назгүл|Нұрдәулет|Нұржан|Нұрлан|Нұртас|Олжас|Раушан|Самат|Сандуғаш|"
        "Сәуле|Серік|Талғат|Темірлан|Шолпан"
    ),
    "ru": (
        "Александр(?:а|у|ом|е|ы|ой)?|Алексей|Ал[её]на|Алина|Анастаси[яиюей]+|"
        "Андре[йяюе]|Анна|Анну|Анны|Антон[а-я]{0,2}|Арт[её]м[а-я]{0,2}|"
        "Борис[а-я]{0,2}|Вадим[а-я]{0,2}|Валентина|Валерий|Вера|Виктор[а-я]{0,2}|"
        "Владимир[а-я]{0,2}|Галина|Денис[а-я]{0,2}|Дмитри[йяюе]|Евгени[йяюе]|"
        "Екатерина|Елена|Иван[ауе]?|Игор[ьяюе]|Иль[яиуе]|Ирина|Кирилл[а-я]{0,2}|"
        "Константин[а-я]{0,2}|Ксения|Лариса|Людмила|Марина|Мари[яиюей]+|Максим[а-я]{0,2}|"
        "Михаил[а-я]{0,2}|Наталья|Никита|Никола[йяюе]|Олег[а-я]{0,2}|Ольга|Павел|"
        "Петр|Пётр|Роман[ау]?|Светлана|Серге[йяюе]|София|Татьяна|Юли[яиюей]+"
    ),
    "en": (
        "Abigail|Adrian|Alice|Amanda|Andrew|Angela|Anthony|Arthur|Benjamin|Brian|"
        "Catherine|Charles|Christopher|Claire|Daniel|David|Deborah|Edward|Elizabeth|Emily|"
        "Emma|Ethan|George|Grace|Hannah|Henry|Isabella|Jacob|James|Jane|Jennifer|Jessica|"
        "John|Jonathan|Joseph|Julia|Laura|Liam|Linda|Lucas|Lucy|Margaret|Maria|Matthew|"
        "Michael|Michelle|Nancy|Natalie|Nathan|Nicholas|Noah|Olivia|Patricia|Peter|Rachel|"
        "Rebecca|Richard|Robert|Samuel|Sarah|Sophia|Stephen|Susan|Thomas|Victoria|William"
    ),
}


def _prose(key: str, entity: str, pattern: str, *languages: str) -> Rule:
    return Rule(f"prose.{key}.v1", entity, pattern, 0.55, languages=languages,
                validator=lambda _: Validation.CONTEXTUAL)


PROSE_RULES = (
    *(
        _prose(f"person.given.{lang}", "PERSON",
               rf"(?<![\w@'-])(?-i:{names}){_S}+(?:{_INITIAL}{_S}+)?{_PARTICLE}{_WORD}{_NAME_BOUNDARY}",
               lang)
        for lang, names in _FIRST_NAMES.items()
    ),
    _prose(
        "person.patronymic", "PERSON",
        rf"(?<![\w@'-]){_CYR}{_S}+(?:{_CYR}{_S}+)?"
        rf"(?-i:\p{{Lu}}[\p{{Ll}}\p{{M}}]{{1,28}}(?:[ое]вич(?:а|у|ем|е)?|"
        rf"[ое]вн(?:а|ы|е|ой|у)|қызы|ұлы|улы))"
        rf"(?:{_S}+(?={_CYR}\b){_CYR})?{_NAME_BOUNDARY}", "kk", "ru",
    ),
    _prose(
        "person.initials", "PERSON",
        rf"(?<![\w@'-])(?:{_INITIAL}{_S}*{_INITIAL}{_S}*{_WORD}|"
        rf"{_WORD}{_S}+{_INITIAL}{_S}*{_INITIAL}){_NAME_BOUNDARY}", "kk", "ru", "en",
    ),
    _prose(
        "person.title.en", "PERSON",
        rf"\b(?:Mr|Mrs|Ms|Dr|Prof)\.{_S}+(?P<value>{_FULL_NAME}){_NAME_BOUNDARY}", "en",
    ),
    _prose(
        "address.en", "ADDRESS",
        rf"(?<![\w+./-]){_HOUSE}{_S}+{_STREET_NAME}{_S}+{_EN_ROAD}(?!\w)"
        rf"(?:(?:,{_S}*|{_S}+)(?:Apt\.?|Suite|Unit|\#){_S}*[A-Z]?[0-9]{{1,6}}(?!\w))?", "en",
    ),
    _prose(
        "address.ru", "ADDRESS",
        rf"(?<!\w)(?:{_PLACE})?{_RU_ROAD}{_S}+{_STREET_NAME}(?:,{_S}*|{_S}+)"
        rf"{_HOUSE_MARK}{_HOUSE}{_UNIT}{_RU_POST}", "ru",
    ),
    _prose(
        "address.ru.named_place", "ADDRESS",
        rf"(?<!\w){_PLACE}{_STREET_NAME}(?:,{_S}*|{_S}+)(?:д\.|дом){_S}*"
        rf"{_HOUSE}{_UNIT}{_RU_POST}", "ru",
    ),
    _prose(
        "address.kk", "ADDRESS",
        rf"(?<!\w)(?:{_PLACE})?{_STREET_NAME}{_S}+{_KK_ROAD}(?:,{_S}*|{_S}+)"
        rf"{_HOUSE_MARK}{_HOUSE}{_UNIT}", "kk",
    ),
    _prose(
        "org.legal.prefix", "ORGANIZATION",
        rf"(?<!\w){_CYR_LEGAL}{_S}+(?:{_QUOTED}|{_ORG_WORD})(?!\w)", "kk", "ru",
    ),
    _prose(
        "org.legal.suffix", "ORGANIZATION",
        rf"(?<!\w)(?:{_QUOTED}|{_ORG_NAME}){_S}+{_CYR_LEGAL}(?!\w)", "kk", "ru",
    ),
    _prose(
        "org.legal.en", "ORGANIZATION",
        rf"(?<!\w)(?:{_QUOTED}|{_ORG_NAME}),?{_S}+{_ASCII_LEGAL}(?!\w)", "en",
    ),
    _prose(
        "org.institution.kk", "ORGANIZATION",
        rf"(?<!\w)(?:{_QUOTED}|{_ORG_NAME}){_S}+(?:университеті|академиясы|"
        r"министрлігі|комитеті|зертханасы|корпорациясы|компаниясы)(?!\w)", "kk",
    ),
    _prose(
        "org.institution.en", "ORGANIZATION",
        rf"(?<!\w){_ORG_NAME}{_S}+(?:University|Corporation|Bank|Foundation|"
        r"Association|Laboratories|Technologies|Financial Group|Capital Partners|"
        r"Credit Union|Medical Center|School District|Industries|Manufacturing|"
        r"Holdings|Asset Management)(?!\w)", "en",
    ),
    _prose(
        "org.affiliation.en", "ORGANIZATION",
        rf"\b(?:the (?:vendor|supplier|employer) is|on behalf of|"
        rf"work(?:s|ed)? (?:at|for)|employed by|operated by){_S}+"
        rf"(?P<value>{_ORG_NAME})(?![\w'’-])", "en",
    ),
    _prose(
        "amount.kk", "COMMERCIAL_AMOUNT",
        rf"\b(?:бірлікке|әр данасына|өзіндік құн(?:ы)?|жеңілдік(?: мөлшері)?|маржа){_S}+"
        rf"(?P<value>{_AMOUNT})(?!\w|[.,][0-9])", "kk",
    ),
    _prose(
        "amount.ru", "COMMERCIAL_AMOUNT",
        r"\b(?:себестоимость|маржа|остаток по договору|оптовая цена|закупочная цена|сумма договора)"
        rf"{_S}+(?:(?:состав(?:ил[аи]?|ляет)|равн[ао]){_S}+)?(?P<value>{_AMOUNT})(?!\w|[.,][0-9])", "ru",
    ),
    _prose(
        "amount.en", "COMMERCIAL_AMOUNT",
        r"\b(?:quoted|wholesale price(?: is)?|net margin(?: is)?|contract value(?: is)?|"
        rf"payable at|unit cost(?: is)?){_S}+(?P<value>{_AMOUNT})(?!\w|[.,][0-9])", "en",
    ),
    _prose(
        "terms.payment.ru", "COMMERCIAL_TERMS",
        r"\b(?:оплата|плат[её]ж|поставка)\s+(?:в течение|не позднее|через)\s+"
        r"(?:[0-9]{1,4}|[а-яё]{2,16})\s+(?:(?:рабочих|банковских|календарных)\s+)?"
        r"(?:дней|дня|суток|недель|часов)\b", "ru",
    ),
    _prose(
        "terms.payment.kk", "COMMERCIAL_TERMS",
        r"\b[0-9]{1,4}[ \t]+(?:(?:жұмыс|күнтізбелік)[ \t]+)?күн(?:нің)?[ \t]+"
        r"ішінде[ \t]+(?:төлеу|жеткізу)\b", "kk",
    ),
    _prose(
        "terms.payment.en", "COMMERCIAL_TERMS",
        r"\b(?:net[ \t]+[0-9]{1,3}[ \t]+(?:business[ \t]+)?days|"
        r"payment[ \t]+(?:due[ \t]+)?(?:within|after)[ \t]+[0-9]{1,3}[ \t]+"
        r"(?:(?:calendar|business)[ \t]+)?days?)\b", "en",
    ),
    _prose(
        "terms.advance.ru", "COMMERCIAL_TERMS",
        r"\b(?:предоплата|аванс|отсрочка платежа)[ \t]+(?:в размере[ \t]+|на[ \t]+)?"
        r"[0-9]{1,3}(?:[.,][0-9]{1,2})?[ \t]*(?:%|дн(?:ей|я))(?!\w)", "ru",
    ),
    _prose(
        "terms.discount.en", "COMMERCIAL_TERMS",
        r"(?<!\w)[0-9]{1,3}(?:\.[0-9]{1,2})?%[ \t]+(?:volume|tiered|early.payment)"
        r"[ \t]+(?:discount|rebate)\b", "en",
    ),
)

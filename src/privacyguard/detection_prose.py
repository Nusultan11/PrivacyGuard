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
_HOUSE = r"[0-9]{1,5}(?:к[0-9]{1,4}|[A-ZА-ЯЁ]|[/-][0-9]{1,4}[A-ZА-ЯЁ]?)?(?![\w/-])"
_STREET_WORD = rf"(?:{_WORD}|(?-i:\p{{Lu}}{{2,24}})|[0-9]{{1,3}}(?:-я|-й|-ші|-шы|th|st|nd|rd))"
_STREET_NAME = rf"{_STREET_WORD}(?:{_S}+{_STREET_WORD}){{0,3}}"
_ADDR_SEP = rf"(?:,{_S}*(?:\r?\n{_S}*)?|{_S}*\r?\n{_S}*)"
_ADDR_GAP = rf"(?:{_ADDR_SEP}|{_S}+)"
_EN_ROAD = (
    r"(?:Street|St\.?|Avenue|Ave\.?|Road|Rd\.?|Drive|Dr\.?|Lane|Ln\.?|Boulevard|Blvd\.?|"
    r"Parkway|Pkwy\.?|Way|Court|Ct\.?|Terrace|Ter\.?|Place|Pl\.?|Highway|Hwy\.?|"
    r"Circle|Cir\.?|Square|Sq\.?|Plaza|Plz\.?|Close|Crescent|Gardens)"
)
_RU_ROAD = (
    r"(?:ул[ \t]*\.|улиц[аыеу]|проспект[аеу]?|пр-кт|пр-т|пр[ \t]*\.|пер[ \t]*\.|переулок|"
    r"наб\.|набережная|шоссе|бульвар|бул\.|проезд|пр-д|пл\.|площадь|мкр\.|мкр-н|микрорайон|"
    r"аллея|тупик|кв-л|квартал|линия|тракт)"
)
_KK_ROAD = (
    r"(?:көшесі|көше|к-сі|көш\.|даңғылы|даңғ\.|шағынауданы|ықшамауданы|шағын ауданы|"
    r"мкр\.|м/а|тұйығы|орам[ыі]|алаңы|жолы)"
)
_PLACE_NAME = rf"{_WORD}(?:{_S}+{_WORD})?"
_POSTAL_PREFIX = rf"(?:(?:[0-9]{{6}}|(?-i:[A-Z][0-9]{{2}}[A-Z][0-9][A-Z][0-9])){_ADDR_SEP})?"
_RU_REGION = (
    rf"(?:(?:Республика{_S}+{_PLACE_NAME}|{_PLACE_NAME}{_S}+(?:обл\.|область|край|р-н|район)){_ADDR_SEP})?"
)
_PLACE = (
    rf"{_POSTAL_PREFIX}{_RU_REGION}"
    rf"(?:(?:г\.|город|қ\.|пос\.|пгт|с\.|село|дер\.){_S}+{_PLACE_NAME}(?:{_S}*,)?|"
    rf"{_PLACE_NAME}{_S}+(?:қаласы|қ\.|облысы|ауданы|ауылы)(?:{_S}*,)?|{_PLACE_NAME}{_S}*,)"
    rf"(?:{_S}*\r?\n{_S}*|{_S}+)"
)
_HOUSE_MARK = rf"(?:(?:д{_S}*\.|дом|вл\.|владение|үй|№){_S}*)?"
_KK_HOUSE = (
    rf"(?:{_HOUSE_MARK}[0-9]{{1,5}}(?:к[0-9]{{1,4}}|[A-ZА-ЯЁ]|[/-][0-9]{{1,4}}[A-ZА-ЯЁ]?)?"
    r"(?:-(?:үй|ү\.)|[ \t]+(?:үй|ү\.)|(?![\w/-])))"
)
_UNIT = (
    rf"(?:{_ADDR_GAP}(?:(?:кв\.|квартир[аыеу]|офис|оф\.|кеңсе|пәтер|п\.|корп\.|корпус|к\.|"
    rf"стр\.|строение|лит\.|литера|пом\.|помещение|каб\.|кабинет|ком\.|комната|блок|секция|"
    rf"подъезд|эт\.|этаж){_S}*[0-9A-ZА-ЯЁ]{{1,6}}(?:/[0-9]{{1,4}})?(?!\w)|"
    rf"[0-9]{{1,5}}-(?:пәтер|кеңсе|қабат|корпус)(?!\w))){{0,4}}"
)
_RU_POST = rf"(?:{_ADDR_SEP}(?:[0-9]{{6}}\b|(?-i:[A-Z][0-9]{{2}}[A-Z][0-9][A-Z][0-9])\b|[0-9]{{1,3}}{_S}*этаж\b))?"
_US_REGION = r"(?-i:AL|AK|AZ|AR|CA|CO|CT|DE|DC|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY)"
_UK_POSTCODE = r"(?-i:[A-Z]{1,2}[0-9][A-Z0-9]?[ \t]+[0-9][A-Z]{2})"
_EN_UNIT = (
    rf"(?:{_ADDR_GAP}(?:Apt\.?|Apartment|Suite|Ste\.?|Unit|Flat|Floor|Fl\.?|Room|Rm\.?|Bldg\.?|Building|\#)"
    rf"{_S}*[A-Z]?[0-9]{{1,6}}[A-Z]?(?!\w))"
)
_EN_LOCALITY = (
    rf"(?:{_ADDR_SEP}{_PLACE_NAME}(?:,{_S}*{_US_REGION}{_S}+[0-9]{{5}}(?:-[0-9]{{4}})?(?![\w-])|"
    rf"(?:,{_S}*|{_S}+){_UK_POSTCODE}(?!\w)|"
    rf",{_S}*(?-i:[A-Z]{{2}}){_S}+(?-i:[A-Z][0-9][A-Z][ \t]?[0-9][A-Z][0-9])(?!\w)))"
)
_ASCII_LEGAL = r"(?:LLC|LLP|Ltd\.?|Inc\.?|Corp\.?|PLC|GmbH|Cooperative)"
_CYR_LEGAL = r"(?-i:ЖШС|АҚ|ҚБ|ТОО|ООО|ПАО|ОАО|ЗАО|АО|НКО)"
_QUOTED = r'(?:«[^«»;\r\n]{1,99}»|"[^";\r\n]{1,99}"|“[^“”;\r\n]{1,99}”)'
_ORG_WORD = (
    r"(?!(?:Орындаушы|Тапсырыс беруші|Жеткізуші|Исполнитель|Заказчик|Поставщик|"
    r"Vendor|Supplier|Customer|Client)\b)"
    rf"(?:{_WORD}|(?-i:\p{{Lu}}[\p{{L}}\p{{M}}]{{1,23}}))"
)
_ORG_NAME = rf"{_ORG_WORD}(?:{_S}+{_ORG_WORD}){{0,3}}"
_ORG_CONNECTOR = rf"{_S}+(?:(?-i:and|of|the|и|имени|атындағы)|&){_S}+"
_COMPOUND_ORG = rf"{_ORG_NAME}(?:{_ORG_CONNECTOR}{_ORG_NAME}){{0,2}}"
_RU_SURNAME = (
    r"(?-i:(?=\p{Cyrillic})\p{Lu}\p{Ll}{2,24}"
    r"(?:[ое]в(?:а|у|ым|ой|ых|е)?|ин(?:а|у|ым|ой|ых|е)?|[сц]к(?:ий|ая|ому|ой|ого)|енко|ян|дзе|швили))"
)
_LETTER_NAME = (
    rf"(?!(?:Team|All|Everyone|Customer|Clients?|Colleagues?|Valued|Support|Sir|Madam)\b)"
    rf"{_WORD}(?:{_S}+{_PARTICLE}{_WORD})?"
)
_ROLE_END = rf"(?={_S}*(?:[.;,|]|\r?$))"
_ROLE_PERSON = {
    "kk": r"өтініш беруші|тапсырыс беруші|қол қоюшы|жауапты тұлға",
    "ru": r"заявитель|получатель|контактное лицо|ответственное лицо|подписант",
    "en": r"applicant|signatory|account holder|contact person|owner|attention|attn\.?",
}
_ROLE_ORG = {
    "kk": r"жұмыс беруші|жеткізуші|мердігер",
    "ru": r"работодатель|поставщик|подрядчик|контрагент|юридическое лицо",
    "en": r"supplier|contractor|employer|legal entity|issuing company",
}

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
        "Екатерина|Елена|Иван(?:[ауе]|ом)?|Игор[ьяюе]|Иль[яиуе]|Ирина|Кирилл[а-я]{0,2}|"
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
        _prose(f"person.role.{lang}", "PERSON",
               rf"(?m:\b(?:{role}){_S}*[:=]{_S}*(?P<value>{_FULL_NAME}){_ROLE_END})",
               lang)
        for lang, role in _ROLE_PERSON.items()
    ),
    *(
        _prose(f"org.role.{lang}", "ORGANIZATION",
               rf"(?m:\b(?:{role}){_S}*[:=]{_S}*(?P<value>{_QUOTED}|{_COMPOUND_ORG}){_ROLE_END})",
               lang)
        for lang, role in _ROLE_ORG.items()
    ),
    *(
        _prose(f"person.given.{lang}", "PERSON",
               rf"(?<![\w@'-])(?-i:{names}){_S}+(?:{_INITIAL}{_S}+)?{_PARTICLE}{_WORD}{_NAME_BOUNDARY}",
               lang)
        for lang, names in _FIRST_NAMES.items()
    ),
    _prose(
        "person.surname_first.ru", "PERSON",
        rf"(?<![\w@'-]){_RU_SURNAME}{_S}+(?-i:{_FIRST_NAMES['ru']}){_NAME_BOUNDARY}",
        "ru",
    ),
    _prose(
        "person.title.cyrillic", "PERSON",
        rf"\b(?:господин[ау]?|госпож[аеу]|уважаем(?:ый|ая)|құрметті|азамат(?:ша)?)"
        rf"{_S}+(?P<value>{_FULL_NAME}){_NAME_BOUNDARY}", "kk", "ru",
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
        "person.apposition.ru", "PERSON",
        rf"(?<![\w@'-])(?P<value>{_CYR}{_S}+{_CYR}(?:{_S}+{_CYR})?),{_S}+"
        r"(?-i:сотрудни(?:к|ца)|заявитель(?:ница)?|подписант|представитель(?:ница)?)\b",
        "ru",
    ),
    _prose(
        "person.correspondence.en", "PERSON",
        rf"(?m:^{_S}*(?:Hi|Hello|Dear|Hey){_S}+(?P<value>{_LETTER_NAME}){_S}*(?:[,!]|\r?$))",
        "en",
    ),
    _prose(
        "person.signature.en", "PERSON",
        rf"(?m:^{_S}*(?:Best(?: regards)?|Kind regards|Regards|Sincerely|Thank you|Thanks|Cheers),"
        rf"{_S}*(?:\r?\n{_S}*)?(?P<value>{_LETTER_NAME}){_S}*(?:\r?$))", "en",
    ),
    _prose(
        "address.en", "ADDRESS",
        rf"(?<![\w+./-])(?:(?:Flat|Apt\.?|Apartment|Suite|Ste\.?|Unit){_S}*[A-Z]?[0-9]{{1,6}}[A-Z]?{_ADDR_SEP})?"
        rf"{_HOUSE}{_S}+{_STREET_NAME}{_S}+{_EN_ROAD}(?!\w)"
        rf"{_EN_UNIT}{{0,2}}{_EN_LOCALITY}?", "en",
    ),
    _prose(
        "address.po_box.en", "ADDRESS",
        rf"\bP\.?{_S}*O\.?{_S}+Box{_S}+[0-9]{{1,7}}(?!\w){_EN_LOCALITY}?", "en",
    ),
    _prose(
        "address.ru", "ADDRESS",
        rf"(?<!\w)(?:{_PLACE}|{_POSTAL_PREFIX})?{_RU_ROAD}{_S}+{_STREET_NAME}(?:,{_S}*|{_S}+)"
        rf"{_HOUSE_MARK}{_HOUSE}{_UNIT}{_RU_POST}", "ru",
    ),
    _prose(
        "address.ru.named_place", "ADDRESS",
        rf"(?<!\w){_PLACE}{_STREET_NAME}(?:,{_S}*|{_S}+)(?:д\.|дом){_S}*"
        rf"{_HOUSE}{_UNIT}{_RU_POST}", "ru",
    ),
    _prose(
        "address.kk", "ADDRESS",
        rf"(?<!\w)(?:{_PLACE}|{_POSTAL_PREFIX})?{_STREET_NAME}{_S}+{_KK_ROAD}(?:,{_S}*|{_S}+)"
        rf"{_KK_HOUSE}{_UNIT}{_RU_POST}", "kk",
    ),
    _prose(
        "org.legal.prefix", "ORGANIZATION",
        rf"(?<!\w){_CYR_LEGAL}{_S}+(?:{_QUOTED}|{_COMPOUND_ORG})(?!\w)", "kk", "ru",
    ),
    _prose(
        "org.legal.suffix", "ORGANIZATION",
        rf"(?<!\w)(?:{_QUOTED}|{_ORG_NAME}){_S}+{_CYR_LEGAL}(?!\w)", "kk", "ru",
    ),
    _prose(
        "org.legal.en", "ORGANIZATION",
        rf"(?<!\w)(?:{_QUOTED}|{_COMPOUND_ORG}),?{_S}+{_ASCII_LEGAL}(?!\w)", "en",
    ),
    _prose(
        "org.institution.kk", "ORGANIZATION",
        rf"(?<!\w)(?:{_QUOTED}|{_COMPOUND_ORG}){_S}+(?:университеті|академиясы|"
        r"министрлігі|комитеті|зертханасы|корпорациясы|компаниясы|банкі|агенттігі|орталығы)"
        r"(?:нің|ның|не|нде|нен|мен)?(?!\w)", "kk",
    ),
    _prose(
        "org.institution.en", "ORGANIZATION",
        rf"(?<!\w){_COMPOUND_ORG}{_S}+(?:University|Corporation|Bank|Foundation|"
        r"Association|Laboratories|Technologies|Financial Group|Capital Partners|"
        r"Credit Union|Medical Center|School District|Industries|Manufacturing|"
        r"Holdings|Asset Management)(?!\w)", "en",
    ),
    _prose(
        "org.institution.ru", "ORGANIZATION",
        rf"(?<!\w)(?:банк|фонд|госкорпорация|медцентр|издательство){_S}+"
        rf"(?:{_QUOTED}|{_COMPOUND_ORG})(?!\w)", "ru",
    ),
    _prose(
        "org.affiliation.en", "ORGANIZATION",
        rf"\b(?:the (?:vendor|supplier|employer|manufacturer|company|client) is|on behalf of|"
        rf"work(?:s|ed)? (?:at|for)|employed by|operated by|manufactured by|"
        rf"under contract with|portfolio company){_S}+"
        rf"(?P<value>{_COMPOUND_ORG})(?![\w'’-])", "en",
    ),
    _prose(
        "org.affiliation.cyrillic", "ORGANIZATION",
        rf"\b(?:работа(?:ет|л[аи]?) (?:в|на)|от имени|представитель|"
        rf"атынан әрекет ететін){_S}+(?P<value>{_QUOTED})(?!\w)", "ru", "kk",
    ),
    _prose(
        "org.corporate_activity.en", "ORGANIZATION",
        rf"(?<!\w)(?P<value>{_COMPOUND_ORG})(?:['’]s{_S}+"
        rf"(?:quarterly earnings|annual report|board of directors|shareholders)|"
        rf"{_S}+(?:filed (?:its|an?) (?:annual report|IPO|prospectus)|"
        r"reported (?:its )?(?:quarterly earnings|annual revenue)))\b", "en",
    ),
    _prose(
        "amount.kk", "COMMERCIAL_AMOUNT",
        r"\b(?:бірлікке|әр данасына|өзіндік құн(?:ы)?|жеңілдік(?: мөлшері)?|маржа|"
        r"шарт сомасы|келісімшарт(?:тың)? (?:сомасы|құны)|жалақы(?:сы)?|еңбекақы(?:сы)?|"
        r"сыйақы(?:сы)?|несие лимиті|жоба бюджеті)"
        rf"{_S}+(?:(?:құрайды|мөлшері){_S}+)?(?P<value>{_AMOUNT})(?!\w|[.,][0-9])", "kk",
    ),
    _prose(
        "amount.ru", "COMMERCIAL_AMOUNT",
        r"\b(?:себестоимость|маржа|наценка|остаток по договору|оптовая цена|закупочная цена|"
        r"отпускная цена|сумма договора|стоимость (?:договора|контракта)|цена (?:договора|контракта)|"
        r"должностной оклад|оклад|зарплата|заработная плата|премия|вознаграждение|гонорар|"
        r"кредитный лимит|чистая прибыль|валовая прибыль|выручка|бюджет проекта|размер скидки)"
        rf"{_S}+(?:(?:состав(?:ил[аи]?|ляет)|равн[ао]|в размере){_S}+)?(?P<value>{_AMOUNT})(?!\w|[.,][0-9])", "ru",
    ),
    _prose(
        "amount.en", "COMMERCIAL_AMOUNT",
        r"\b(?:quoted|wholesale price(?: is)?|net margin(?: is)?|gross margin(?: is)?|"
        r"contract value(?: is)?|contract price(?: is)?|total price(?: is)?|"
        r"(?:negotiated fee|renewal price|purchase price|license fee|royalty(?: rate)?|"
        r"annual salary|monthly salary|base salary|salary|compensation|retainer|hourly rate|"
        r"credit limit|liability cap|cap on liability|aggregate liability|maximum liability|"
        r"minimum(?: annual| quarterly| monthly)? (?:commitment|purchase|order|royalty|fee)|"
        r"annual revenue|net profit|EBITDA|liquidated damages)"
        r"(?: (?:is|of|at|equal to|not to exceed|shall not exceed|up to|of at least))?|"
        r"(?:shall not exceed|not to exceed|capped at|limited to)(?: an? (?:aggregate|total|maximum) (?:amount )?of)?|"
        rf"payable at|unit cost(?: is)?|unit price(?: is)?){_S}+(?P<value>{_AMOUNT})(?!\w|[.,][0-9])", "en",
    ),
    _prose(
        "terms.payment.ru", "COMMERCIAL_TERMS",
        r"\b(?:оплата|плат[её]ж|поставка)\s+(?:в течение|не позднее|через)\s+"
        r"(?:[0-9]{1,4}|[а-яё]{2,16})\s+(?:(?:рабочих|банковских|календарных)\s+)?"
        r"(?:дней|дня|суток|недель|часов)\b", "ru",
    ),
    _prose(
        "terms.payment.kk", "COMMERCIAL_TERMS",
        r"\b(?:[0-9]{1,4}[ \t]+(?:(?:жұмыс|күнтізбелік)[ \t]+)?күн(?:нің)?[ \t]+ішінде[ \t]+(?:төлеу|жеткізу)|"
        r"(?:алдын ала төлем|аванс)[ \t]+[0-9]{1,3}(?:[.,][0-9]{1,2})?[ \t]*%(?!\w))", "kk",
    ),
    _prose(
        "terms.payment.en", "COMMERCIAL_TERMS",
        r"\b(?:net[ \t]+[0-9]{1,3}[ \t]+(?:business[ \t]+)?days|"
        r"payment[ \t]+(?:due[ \t]+)?(?:within|after)[ \t]+[0-9]{1,3}[ \t]+"
        r"(?:(?:calendar|business)[ \t]+)?days?|"
        r"(?:upfront|advance)[ \t]+payment[ \t]+of[ \t]+[0-9]{1,3}(?:\.[0-9]{1,2})?%(?!\w))\b", "en",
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
    _prose(
        "terms.discount.cyrillic", "COMMERCIAL_TERMS",
        r"\b(?:скидка за объ[её]м|ретро-?бонус|көлемдік жеңілдік)[ \t]+(?:в размере[ \t]+)?"
        r"[0-9]{1,3}(?:[.,][0-9]{1,2})?[ \t]*%(?!\w)", "kk", "ru",
    ),
    _prose(
        "terms.nda", "COMMERCIAL_TERMS",
        r"\b(?:(?:non-disclosure|confidentiality)[ \t]+(?:period|term|obligation)|"
        r"(?:срок|режим)[ \t]+(?:неразглашения|конфиденциальности)|құпиялылық мерзімі)"
        r"[ \t]+(?:(?:is|of|составляет|на)[ \t]+)?[0-9]{1,4}[ \t]+"
        r"(?:months?|years?|days?|дней|месяц(?:а|ев)?|лет|год(?:а)?|жыл|ай|күн)\b",
        "kk", "ru", "en",
    ),
    _prose(
        "terms.penalty.cyrillic", "COMMERCIAL_TERMS",
        r"\b(?:неустойк[аиу]|пен[яи]|штраф|айыппұл|өсімпұл)[ \t]+(?:в размере[ \t]+|мөлшері[ \t]+)?"
        r"[0-9]{1,3}(?:[.,][0-9]{1,2})?[ \t]*%(?:[ \t]+(?:за каждый день|от суммы|күніне))?(?!\w)",
        "kk", "ru",
    ),
    _prose(
        "terms.penalty.en", "COMMERCIAL_TERMS",
        r"\b(?:late fee|penalty|interest rate|liquidated damages)[ \t]+(?:of|equal to|up to|at)[ \t]+"
        r"[0-9]{1,3}(?:\.[0-9]{1,2})?%(?:[ \t]+per[ \t]+(?:day|month|annum|year))?(?!\w)", "en",
    ),
    _prose(
        "terms.share.en", "COMMERCIAL_TERMS",
        r"(?:\b(?:royalt(?:y|ies)(?: rate)?|commission(?: rate)?|(?:revenue|profit)[ \t]+share(?: rate)?|"
        r"service fee|management fee|referral fee)[ \t]+(?:of|equal to|at)[ \t]+"
        r"[0-9]{1,3}(?:\.[0-9]{1,2})?%(?!\w)|"
        r"(?<!\w)[0-9]{1,3}(?:\.[0-9]{1,2})?%[ \t]+of[ \t]+(?:(?:all|the)[ \t]+)?"
        r"(?:net|gross|total|adjusted)?[ \t]*(?:revenue|revenues|sales|profits|net sales|gross receipts|royalties)\b)",
        "en",
    ),
    _prose(
        "terms.restrictive.en", "COMMERCIAL_TERMS",
        r"\b(?:non-?compet(?:e|ition)|non-?solicitation|exclusivity)[ \t]+"
        r"(?:period|term|clause|obligation|covenant)[ \t]+"
        r"(?:of[ \t]+|for[ \t]+(?:a[ \t]+period[ \t]+of[ \t]+)?)?"
        r"(?:[0-9]{1,3}|(?:one|two|three|four|five|six|twelve|eighteen|twenty-four)[ \t]*\([0-9]{1,3}\))"
        r"[ \t]+(?:months?|years?|days?)\b", "en",
    ),
    _prose(
        "terms.restrictive.cyrillic", "COMMERCIAL_TERMS",
        r"\b(?:условие эксклюзивности|запрет на конкуренцию|бәсекелестікке тыйым)"
        r"[ \t]+(?:на[ \t]+|сроком[ \t]+)?[0-9]{1,3}[ \t]+(?:месяц(?:а|ев)?|лет|год(?:а)?|жыл|ай)\b",
        "kk", "ru",
    ),
)

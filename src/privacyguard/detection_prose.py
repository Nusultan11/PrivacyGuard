"""Conservative cues for names, addresses, legal entities and trade terms."""

from .detection_context import _AMOUNT, _MONEY, _SCALE, _SPACE
from .detection_rules import Rule
from .validation import Validation


_S = r"[ \t]"
_WORD = r"(?-i:(?=\p{Lu}[\p{Ll}\p{M}’'-])\p{Lu}[\p{Ll}\p{M}]*(?:[’'-][\p{Lu}\p{Ll}][\p{Ll}\p{M}]*)*)"
_CYR = rf"(?=\p{{Cyrillic}}){_WORD}"
_INITIAL = r"(?-i:\p{Lu}\.)"
_PARTICLE = r"(?:(?:al|ben|da|de|del|di|du|ibn|la|le|van|von) )?"
_FULL_NAME = rf"{_WORD}{_S}+{_PARTICLE}{_WORD}(?:{_S}+{_WORD})?"
_NAME_BOUNDARY = r"(?![\w@'-])"
_HOUSE = r"[0-9]{1,5}(?:к[0-9]{1,4}|[A-Za-zА-ЯЁа-яё]|[/-][0-9]{1,4}[A-Za-zА-ЯЁа-яё]?)?(?![\w/-])"
_STREET_WORD = rf"(?:{_WORD}|(?-i:\p{{Lu}}{{2,24}})|[0-9]{{1,3}}(?:-я|-й|-ші|-шы|th|st|nd|rd))"
_STREET_WORD_CI = r"(?:[\p{L}][\p{L}\p{M}'’-]{0,24}|[0-9]{1,3}(?:-я|-й|-ші|-шы|th|st|nd|rd))"
_STREET_NAME = rf"{_STREET_WORD}(?:{_S}+{_STREET_WORD}){{0,3}}"
_STREET_NAME_CI = rf"{_STREET_WORD_CI}(?:{_S}+{_STREET_WORD_CI}){{0,3}}"
_ADDR_SEP = rf"(?:,{_S}*(?:\r?\n{_S}*)?|{_S}*\r?\n{_S}*)"
_ADDR_GAP = rf"(?:{_ADDR_SEP}|{_S}+)"
_EN_ROAD_STRONG = (
    r"(?:Street|St\.|Avenue|Ave\.?|Boulevard|Blvd\.?|Parkway|Pkwy\.?|Highway|Hwy\.?|"
    r"Crescent|Cres\.?|Terrace|Ter\.?|Gardens|Gdns\.?|Alley|Aly\.?|Trail|Trl\.?|"
    r"Turnpike|Tpke\.?|Expressway|Expy\.?|Freeway|Fwy\.?|Mews|Boul\.?|Road|Rd\.)"
)
_EN_ROAD = (
    r"(?:Street|St\.?|Avenue|Ave\.?|Road|Rd\.?|Drive|Dr\.?|Lane|Ln\.?|Boulevard|Blvd\.?|"
    r"Parkway|Pkwy\.?|Way|Court|Ct\.?|Crt\.?|Terrace|Ter\.?|Place|Pl\.?|Highway|Hwy\.?|"
    r"Circle|Cir\.?|Square|Sq\.?|Plaza|Plz\.?|Close|Crescent|Cres\.?|Gardens|Gdns\.?|"
    r"Grove|Grv\.?|Mews|Alley|Aly\.?|Trail|Trl\.?|Turnpike|Tpke\.?|Expressway|Expy\.?|"
    r"Freeway|Fwy\.?|Crossing|Xing\.?|Boul\.?)"
)
_RU_ROAD = (
    r"(?:ул[ \t]*\.|ул(?=[ \t])|улиц[аыеу]|проспект[аеу]?|пр-кт|пр-т|пр[ \t]*\.|пр(?=[ \t])|"
    r"пер[ \t]*\.|переулок|переулк[ае]|наб\.|набережная|шоссе|ш\.|бульвар[ае]?|бул\.|"
    r"проезд[ае]?|пр-д|пл\.|площадь|мкр\.?|мкр-н|микрорайон[ае]?|"
    # "IV квартал", "4-й квартал" name a quarter of the year, not a block (detection.v22).
    r"аллея|тупик|кв-л|(?<!(?-i:\b(?:I{1,3}|IV))[ \t]+|\b[0-9]{1,2}(?:-?(?:й|го|му|м))?[ \t]+)квартал|"
    r"линия|тракт|магистраль)"
)
_KK_ROAD = (
    r"(?:көшесі|көше|к-сі|көш\.?|даңғылы|даңғ\.?|шағынауданы|ықшамауданы|шағын ауданы|"
    r"мкр\.?|м/а|тұйығы|орам[ыі]|алаңы|жолы|кенті|тұрғын алабы)"
)
_PLACE_NAME = rf"{_WORD}(?:{_S}+{_WORD})?"
_PLACE_NAME_CI = rf"{_STREET_WORD_CI}(?:{_S}+{_STREET_WORD_CI})?"
_POSTAL_PREFIX = rf"(?:(?:[0-9]{{6}}|(?-i:[A-Z][0-9]{{2}}[A-Z][0-9][A-Z][0-9])){_ADDR_GAP})?"
_RU_REGION = (
    rf"(?:(?:Республика{_S}+{_PLACE_NAME_CI}|{_PLACE_NAME_CI}{_S}+(?:обл\.?|область|край|р-н|район)){_ADDR_GAP})?"
)
_PLACE = (
    rf"{_POSTAL_PREFIX}{_RU_REGION}"
    rf"(?:(?:г\.?|город|қ\.|пос\.?|пгт|с\.|село|дер\.){_S}+{_PLACE_NAME_CI}(?:{_S}*,)?|"
    rf"{_PLACE_NAME_CI}{_S}+(?:қаласы|қ\.|облысы|ауданы|ауылы)(?:{_S}*,)?|{_PLACE_NAME}{_S}*,)"
    rf"(?:{_S}*\r?\n{_S}*|{_S}+)"
)
_HOUSE_MARK = rf"(?:(?:д{_S}*\.|дом|вл\.|владение|үй|№){_S}*)?"
_KK_HOUSE = (
    rf"(?:{_HOUSE_MARK}[0-9]{{1,5}}(?:к[0-9]{{1,4}}|[A-Za-zА-ЯЁа-яё]|[/-][0-9]{{1,4}}[A-Za-zА-ЯЁа-яё]?)?"
    r"(?:-(?:үй|ү\.)|[ \t]+(?:үй|ү\.)|(?![\w/-])))"
)
_UNIT = (
    rf"(?:{_ADDR_GAP}(?:(?:кв\.?|квартир[аыеу]|офис|оф\.?|кеңсе|пәтер|п\.|корп\.?|корпус|к\.|"
    rf"стр\.?|строение|лит\.|литера|пом\.|помещение|каб\.|кабинет|ком\.|комната|блок|секция|"
    rf"подъезд|эт\.|этаж){_S}*[0-9A-Za-zА-ЯЁа-яё]{{1,6}}(?:/[0-9]{{1,4}})?(?!\w)|"
    rf"[0-9]{{1,5}}-(?:пәтер|кеңсе|қабат|корпус)(?!\w))){{0,4}}"
)
_RU_POST = (
    rf"(?:{_ADDR_GAP}(?:(?:г\.?|город|қ\.){_S}+{_PLACE_NAME_CI}|{_PLACE_NAME_CI}{_S}+қаласы))?"
    rf"(?:{_ADDR_GAP}(?:[0-9]{{6}}\b|(?-i:[A-Z][0-9]{{2}}[A-Z][0-9][A-Z][0-9])\b|[0-9]{{1,3}}{_S}*этаж\b))?"
)
_US_REGION = r"(?:AL|AK|AZ|AR|CA|CO|CT|DE|DC|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY)"
_CA_REGION = r"(?:AB|BC|MB|NB|NL|NS|NT|NU|ON|PE|QC|SK|YT)"
_UK_POSTCODE = r"[A-Za-z]{1,2}[0-9][A-Za-z0-9]?[ \t]+[0-9][A-Za-z]{2}"
_CA_POSTCODE = r"[A-Za-z][0-9][A-Za-z][ \t]?[0-9][A-Za-z][0-9]"
_EN_UNIT = (
    rf"(?:{_ADDR_GAP}(?:Apt\.?|Apartment|Suite|Ste\.?|Unit|Flat|Floor|Fl\.?|Room|Rm\.?|Bldg\.?|Building|\#)"
    rf"{_S}*[A-Za-z]?[0-9]{{1,6}}[A-Za-z]?(?!\w))"
)
_EN_LOCALITY = (
    rf"(?:{_ADDR_GAP}{_PLACE_NAME_CI}(?:(?:,{_S}*|{_S}+)(?-i:{_US_REGION}){_S}+[0-9]{{5}}(?:-[0-9]{{4}})?(?![\w-])|"
    rf"(?:,{_S}*|{_S}+){_UK_POSTCODE}(?!\w)|"
    rf"(?:,{_S}*|{_S}+)(?-i:{_CA_REGION}){_S}+{_CA_POSTCODE}(?!\w)))"
)
_EN_LOCALITY_CI = (
    rf"(?:{_ADDR_GAP}{_PLACE_NAME_CI}(?:(?:,{_S}*|{_S}+){_US_REGION}{_S}+[0-9]{{5}}(?:-[0-9]{{4}})?(?![\w-])|"
    rf"(?:,{_S}*|{_S}+){_UK_POSTCODE}(?!\w)|"
    rf"(?:,{_S}*|{_S}+){_CA_REGION}{_S}+{_CA_POSTCODE}(?!\w)))"
)
_ASCII_LEGAL = r"(?:LLC|L\.L\.C\.|LLP|L\.L\.P\.|LP|L\.P\.|Ltd\.?|Pty\.?\s+Ltd\.?|Inc\.?|Corp\.?|Co\.|PLC|GmbH|AG|SA|S\.A\.|BV|B\.V\.|NV|N\.V\.|SARL|Cooperative)"
# US professional corporations and companies after a firm name ("Lathrop & Gage, LC"). A bare
# "PA" or "S.C." would read as a state, so only the dotted "P.A." is a form here (detection.v21).
_EN_LEGAL = rf"(?:{_ASCII_LEGAL}|(?-i:P\.C\.|PC|PLLC|P\.L\.L\.C\.|L\.C\.|LC|P\.A\.))"
_CYR_LEGAL = r"(?-i:ЖШС|АҚ|ҚБ|ҚҚ|ӨК|ҰАҚ|МКК|КММ|РМҚК|ТОО|ООО|ПАО|ОАО|ЗАО|АО|НАО|НКО|РМК|КМК|МКҚК|ИП|КХ|ПК|ГКП|ГККП|РГП|РГКП|ГУ|КГУ|ФГУП|МУП|ФГБУ|ОФ|ЧУ|ТСЖ)"
_QUOTED = r'(?:«[^«»;\r\n]{1,99}»|"[^";\r\n]{1,99}"|“[^“”;\r\n]{1,99}”)'
_ORG_WORD = (
    r"(?!(?:Орындаушы|Тапсырыс беруші|Жеткізуші|Исполнитель|Заказчик|Поставщик|"
    r"Vendor|Supplier|Customer|Client)\b)"
    rf"(?:{_WORD}|(?-i:\p{{Lu}}[\p{{L}}\p{{M}}]{{1,23}}))"
)
_EN_ORG_LEAD_STOP = (
    r"(?!(?:The|An?|In|On|At|For|To|From|By|With|Of|This|That|These|Those|Its|His|Her|Their|Our|My|Your|"
    r"Each|Every|Any|Some|No|All|Most|Other|Such|New|Old|West|East|North|South|Left|Right|River|Outer|Inner|"
    r"Heavy|Light|Public|Private|Local|State|Federal|National|Central|General|Modern|Global|World|Major|Small|Large)\b)"
)
_EN_INST_NAME = rf"{_EN_ORG_LEAD_STOP}{_ORG_WORD}(?:{_S}+{_ORG_WORD}){{0,3}}"
_EN_INST_COMPOUND = rf"{_EN_INST_NAME}(?:{_S}+(?:(?-i:and|of|the)|&){_S}+{_ORG_WORD}(?:{_S}+{_ORG_WORD}){{0,2}}){{0,2}}"
_GOV_FUNCTION = (
    r"(?!(?-i:Customer|Client|Legal|Sales|Marketing|Finance|Financial|Accounting|Accounts|Human|Personnel|"
    r"Technical|Support|Delivery|Shipping|Purchasing|Procurement|Compliance|Audit|Engineering|Production|"
    r"Maintenance|Operations|Research|Training|Quality|Room|Field|Data|Information|Civil Service|Public|"
    r"Postal|Emergency|Security|IT|HR|Head|Main|Directors|Trustees|Board|Marketing|Development|Conditions|"
    r"Terms|Health|Safety|Product|Products|Services)\b)"
)
# A firm named by three or more partners, "Tyler, Cooper & Alcorn" or "MILBERG, WEISS, BERSHAD,
# HYNES & LERACH". Two names joined only by "&" stay with the name models ("Research & Development").
_FIRM_WORD = r"(?-i:\p{Lu}[\p{L}\p{M}]*(?:[’'-]\p{L}[\p{L}\p{M}]*)*)"
# Each partner but the last is one word, and the first does not continue a capitalised name or an
# "&" pair ("Peter McBride, Kreger & McBride", "Research & Development, Terms & Conditions").
_FIRM_LIST = (
    rf"(?<!(?-i:\p{{Lu}}[\p{{L}}\p{{M}}’'-]*){_S})(?<!&{_S}){_EN_ORG_LEAD_STOP}{_GOV_FUNCTION}{_FIRM_WORD}"
    rf"(?:,{_S}+{_GOV_FUNCTION}{_FIRM_WORD}){{1,5}},?{_S}+&{_S}+{_GOV_FUNCTION}{_FIRM_WORD}(?:{_S}+{_FIRM_WORD})?"
)
# Government bodies, courts and their units: "Office of the United States Trustee", "Court of
# Appeals for the Federal Circuit", "Ohio Department of Rehabilitation and Correction", "Internal
# Revenue Service", "Commercial Litigation Branch", also in capitals. A corporate organ ("Board of
# Directors") or a functional unit ("Customer Service", "Legal Department") is not a body's name.
_GOV_WORD = r"(?-i:\p{Lu}[\p{L}\p{M}]*(?:[’'-]\p{L}*[\p{L}\p{M}]*)*’?)"
_GOV_LINK = r"(?:(?-i:(?:for|of|on|FOR|OF|ON)(?:[ \t]+(?:the|THE))?|and|AND|the|THE)|&)"
# A name ends before the head of another body: "... Federal Circuit and the Board of ...".
_GOV_NEXT = (
    r"(?!(?-i:Department|Office|Bureau|Court|Commission|Administration|Agency|Ministry|Board|Customer|"
    r"DEPARTMENT|OFFICE|BUREAU|COURT|COMMISSION|BOARD)\b)"
)
# Statutes and instruments are not bodies: "Administration of Justice Act", "Court of Appeal Rules".
_GOV_LAW = r"(?!(?-i:Act|Acts|Law|Laws|Code|Rules|Regulations?|Convention|Directive|Treaty|Bill|Order|Statute)\b)"
_GOV_NAME = rf"{_GOV_LAW}{_GOV_WORD}(?:{_S}+(?:{_GOV_LINK}{_S}+{_GOV_NEXT})?{_GOV_LAW}{_GOV_WORD}){{0,5}}"
_GOV_HEAD_OF = (
    r"(?-i:Department|Office|Bureau|Court|Commission|Administration|Agency|Ministry|Board|Executive Office|Corps|"
    r"DEPARTMENT|OFFICE|BUREAU|COURT|COMMISSION|ADMINISTRATION|AGENCY|MINISTRY|BOARD|CORPS)"
)
_GOV_ORGAN = (
    r"(?!(?-i:Directors|Trustees|Managers|Governors|Members|Shareholders|Company|Corporation|Partnership|Firm|"
    r"Group|Contract|Agreement|Buyer|Seller|Customer|Client|DIRECTORS|TRUSTEES|COMPANY)\b)"
)
_GOV_PREFIX = (
    rf"(?:(?-i:United States|U\.S\.|UNITED STATES)|{_EN_ORG_LEAD_STOP}{_GOV_FUNCTION}{_GOV_WORD}(?:{_S}+{_GOV_WORD}){{0,2}})"
)
_GOV_OF = (
    rf"(?:{_GOV_PREFIX}{_S}+)?{_GOV_HEAD_OF}{_S}+(?-i:of|for|OF|FOR){_S}+(?:(?-i:the|THE){_S}+)?"
    rf"{_GOV_ORGAN}{_GOV_NAME}(?!{_S}+(?-i:Act|Acts|Law|Code|Rules|Regulations?)\b)"
)
_GOV_UNIT = (
    r"(?-i:Division|Branch|Section|Service|Administration|Agency|Authority|Corps|Police|Department|Commission|"
    r"Bureau|Board|DIVISION|BRANCH|SECTION|SERVICE|ADMINISTRATION|AGENCY|AUTHORITY|CORPS|POLICE|DEPARTMENT|"
    r"COMMISSION|BUREAU|BOARD|(?<=[’']s[ \t])(?:Office|Department|OFFICE|DEPARTMENT))"
)
# A numbered or evaluated unit ("Fourth Section", "Great Service") and one-word services or
# administrations ("Poor Service", "Davis Administration") are not body names.
_GOV_PLAIN = (
    r"(?!(?-i:First|Second|Third|Fourth|Fifth|Sixth|Seventh|Eighth|Ninth|Tenth|Grand|Former|Old|New|For|The|To|"
    r"A|An|Of|And|In|On|At|By|With|From|Our|My|Your|Their|Very|Great|Good|Best|Poor|Bad|Excellent|Fast|Prompt|"
    r"Friendly|Thanks|Thank|Newsgroup|GREAT|GOOD|BEST)\b)"
)
_GOV_SUFFIX = (
    rf"(?<!(?-i:\p{{Lu}}[\p{{L}}\p{{M}}’'-]*|of|for|OF|FOR|&){_S})(?:(?-i:U\.S\.|United States|UNITED STATES){_S}+)?"
    rf"{_EN_ORG_LEAD_STOP}{_GOV_FUNCTION}{_GOV_PLAIN}{_GOV_WORD}"
    rf"(?:(?:{_S}+(?:(?-i:and|AND|&){_S}+)?{_GOV_PLAIN}{_GOV_WORD}){{1,4}}{_S}+{_GOV_UNIT}|"
    rf"{_S}+(?!(?-i:Service|Administration|SERVICE|ADMINISTRATION)\b){_GOV_UNIT})"
)
# The first party of a case citation when it is one surname ("Moncharsh v. Heily & Blase", "Guz v.
# Bechtel National, Inc."): states, governments and officials name no person.
_CASE_PARTY = (
    r"(?!(?-i:People|State|States|Commonwealth|United|City|County|Town|Village|Township|Borough|Board|"
    r"Department|Commissioner|Secretary|Director|Government|Republic|Kingdom|Federation|Nation|Tribe|Estate|In|"
    r"Re|Ex|Matter|Others|Another|Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia|"
    r"Hawaii|Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|"
    r"Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada|Ohio|Oklahoma|Oregon|Pennsylvania|Tennessee|"
    r"Texas|Utah|Vermont|Virginia|Washington|Wisconsin|Wyoming|Carolina|Dakota|Hampshire|Jersey|Mexico|York|"
    r"Island|Rhode|West|North|South|New)\b)"
    r"(?-i:\p{Lu}\p{Ll}+(?:[’'-]\p{Lu}\p{Ll}+)?)"
)
# Judges named in a panel ("Before RYAN, BOGGS, and COLE, Circuit Judges") or heading an opinion
# ("DYK, Circuit Judge.", "Marvel, Judge:").
_JUDGE = (
    r"(?!(?-i:Chief|Senior|Circuit|District|Bankruptcy|Magistrate|Associate|Special|Administrative|Acting|"
    r"Judge|Justice|Before)\b)(?-i:\p{Lu}(?:\p{Lu}+|\p{Ll}+)(?:[’'-]\p{Lu}[\p{L}]+)?)"
)
_JUDGE_TITLE = (
    r"(?-i:(?:(?:Chief|Senior|Circuit|District|Bankruptcy|Magistrate|Associate|Special Trial|Administrative Law|"
    r"Acting)[ \t]+)*(?:Judge|Justice))"
)
_KK_ORG_LEAD_STOP = r"(?!(?:Облыс|Қала|Аудан|Ауыл|Сауда|Мәдени|Спорт|Республика|Мемлекет)\b)"
_KK_INST_NAME = rf"{_KK_ORG_LEAD_STOP}{_ORG_WORD}(?:{_S}+{_ORG_WORD}){{0,3}}"
_ORG_NAME = rf"{_ORG_WORD}(?:{_S}+{_ORG_WORD}){{0,3}}"
_ORG_CONNECTOR = rf"{_S}+(?:(?-i:and|of|the|и|имени|атындағы)|&){_S}+"
_COMPOUND_ORG = rf"{_ORG_NAME}(?:{_ORG_CONNECTOR}{_ORG_NAME}){{0,2}}"
_LATIN_ABBREV_BLOCK = r"(?!(?-i:U\.S\.|U\.K\.|E\.U\.|U\.N\.|D\.C\.|N\.Y\.|L\.A\.|P\.O\.|S\.A\.|N\.V\.|B\.V\.|A\.G\.|A\.M\.|P\.M\.))"
_RU_SURNAME = (
    r"(?-i:(?=\p{Cyrillic})\p{Lu}\p{Ll}{2,24}"
    r"(?:[ое]в(?:а|у|ым|ой|ых|е)?|ин(?:а|у|ым|ой|ых|е)?|[сц]к(?:ий|ая|ому|ой|ого)|енко|ян|дзе|швили))"
)
_LETTER_NAME = (
    rf"(?!(?:Team|All|Everyone|Customer|Clients?|Colleagues?|Valued|Support|Sir|Madam)\b)"
    rf"{_WORD}(?:{_S}+{_PARTICLE}{_WORD})?"
)
_ROLE_END = rf"(?={_S}*(?:[.;,|]|\r?$))"
# Kazakh state bodies (detection.v13). Names are built from a place chain in the nominative or
# genitive ("Ақмола облысы Бурабай ауданының"), an optional level adjective, and a head noun in any
# case ("мәслихатының", "әкімдігіне"); lower-case words inside a name are part of it. Everything
# is case-sensitive: a capitalised first word is required, and words that open ordinary sentences
# never start a name.
_KK_LEAD_STOP = (
    r"(?!(?:Осы|Бұл|Сол|Және|Заң\p{Ll}*|Мен|Немесе|Сондай-ақ|Сонымен|Егер|Онда|Оның|Олардың|Барлық|Әрбір|"
    r"Аудандық|Облыстық|Қалалық|Ауылдық|Жергілікті|Уәкілетті|Тиісті|"
    r"Аталған|Көрсетілген|Шешім|Қаулы|Бұйрық|Ереже|Қағида|Тармақ|Бап|Қосымша|Комиссия|Комитет|"
    r"Министрлік|Агенттік|Департамент|Басқарма|Бөлім|Мәслихат|Әкімдік|Әкім)(?![\p{L}\p{M}-]))"
)
_KK_CAP = r"(?=\p{Cyrillic})\p{Lu}[\p{Ll}\p{M}]+(?:-\p{L}[\p{Ll}\p{M}]*)?"
# A proper name: capitalised words; "Әйтеке би", "Бұқар жырау" keep their lower-case title.
_KK_PROPER = rf"{_KK_LEAD_STOP}{_KK_CAP}(?:{_S}+(?:{_KK_CAP}|би|батыр|жырау|ақын)){{0,2}}"
_KK_GEO_TYPE = (
    r"(?:облысы(?:ның)?|облыстың|ауданы(?:ның)?|ауданның|қаласы(?:ның)?|қаланың|"
    r"(?:ауылдық|селолық|кенттік)[ \t]+округі(?:нің)?|ауылы(?:ның)?|селосы(?:ның)?|кенті(?:нің)?)"
)
_KK_REPUBLIC = r"Қазақстан[ \t]+Республикасы(?:ның)?"
_KK_GEO_UNIT = rf"(?:{_KK_REPUBLIC}|{_KK_PROPER}{_S}+{_KK_GEO_TYPE})"
_KK_GEO_CHAIN = rf"{_KK_GEO_UNIT}(?:{_S}+{_KK_GEO_UNIT}){{0,3}}"
_KK_LEVEL = r"(?:аудандық|қалалық|облыстық|ауылдық|кенттік)"
_KK_MASLIKHAT = r"мәслихат(?:ы(?:ның|на|н|нан|нда|мен)?|тың|қа|та|тан|пен)?"
_KK_APPARATUS = r"(?:[ \t]+аппарат(?:ы(?:ның|на|н|нан|нда|мен)?)?)?"
_KK_AKIMAT = r"(?:әкімдігі(?:нің|не|н|нен|нде|мен)?|әкімдік|әкімі(?:нің)?[ \t]+аппарат(?:ы(?:ның|на|н|нан|нда|мен)?)?)"
_KK_CENTRAL_HEAD = (
    r"(?:министрлігі(?:нің|не|н|нен|нде|мен)?|агенттігі(?:нің|не|н|нен|нде|мен)?|"
    r"комитеті(?:нің|не|н|нен|нде|мен)?|департаменті(?:нің|не|н|нен|нде|мен)?|"
    r"инспекциясы(?:ның|на|н|нан|нда|мен)?|прокуратурасы(?:ның|на|н|нан|нда|мен)?|"
    r"соты(?:ның|на|н|нан|нда|мен)?|үкіметі(?:нің|не|н|нен|нде|мен)?)"
)
_KK_LOCAL_HEAD = (
    r"(?:басқармасы(?:ның|на|н|нан|нда|мен)?|бөлімі(?:нің|не|н|нен|нде|мен)?|"
    r"департаменті(?:нің|не|н|нен|нде|мен)?|инспекциясы(?:ның|на|н|нан|нда|мен)?)"
)
# Necessary, case-sensitive subexpressions of the two state-body patterns below.
REQUIRED_HEADS = {
    "prose.org.state.central.kk.v1": _KK_CENTRAL_HEAD,
    "prose.org.state.local.kk.v1": _KK_LOCAL_HEAD,
    # No currency, no sum with a currency: the cue lookbehind is not run on such a text.
    "prose.amount.currency.v1": rf"(?i:{_MONEY})",
    "prose.amount.currency.after.v1": rf"(?i:{_MONEY})",
    # Every address has a house or box number and every sum has digits (_HOUSE, _KK_HOUSE, _AMOUNT):
    # a text without a digit cannot match these rules, so they are not run on it.
    **dict.fromkeys((f"prose.{key}.v1" for key in (
        "address.en", "address.en.postal", "address.po_box.en", "address.ru", "address.ru.named_place",
        "address.kk", "amount.kk", "amount.ru", "amount.ru.inverted", "amount.en", "person.requisite.ru",
    )), "[0-9]"),
}
# Lower-case words of a field name ("денсаулық сақтау", "мәдениет және тілдерді дамыту"); function
# words and the head nouns of a body never belong to one, so two bodies joined by "мен" stay two.
_KK_FIELD_WORD = (
    r"(?!(?:осы|бұл|сол|үшін|бойынша|туралы|сәйкес|мен|бен|пен|және[ \t]+(?:оның|олардың))(?![\p{L}\p{M}]))"
    r"(?!(?:министрліг|агенттіг|комитет|департамент|басқарма|бөлім|инспекция|прокуратура|мәслихат|"
    r"әкімдіг|әкімі)\p{Ll}*(?![\p{L}\p{M}]))"
    r"\p{Ll}[\p{Ll}\p{M}-]{1,30}"
)
_KK_FIELD = rf"{_KK_FIELD_WORD}(?:(?:,?{_S}+|{_S}+және{_S}+){_KK_FIELD_WORD}){{0,7}}"
_KK_STATE_FORM = (
    r"(?:(?:коммуналдық|республикалық)[ \t]+)?мемлекеттік[ \t]+(?:(?:коммуналдық|қазыналық|қазынашылық)[ \t]+)?"
    r"(?:мекеме(?:сі(?:нің|не|н|нен|нде|мен)?)?|кәсіпорн(?:ы(?:ның|на|н|нан|нда|мен)?)?|кәсіпорын)"
)
# A central body's name opens with a word in the nominative singular: a possessor in the genitive
# ("Министрліктің", "берушілердің"), a plural ("Кредиторлар"), an object ("Бақылауды") or another
# case ("Жұмыспен") opens a phrase about a body, not its name. After a comma only lower-case field
# words continue the name, so a list of capitalised bodies stays a list.
_KK_CENTRAL_LEAD = (
    rf"{_KK_LEAD_STOP}(?![\p{{L}}\p{{M}}-]*(?:ның|нің|дың|дің|тың|тің|лар|лер|дар|дер|тар|тер|ды|ді|ты|ті|ны|ні|"
    rf"ға|ге|қа|ке|мен|бен|пен|нда|нде|дан|ден|тан|тен|нан|нен)(?![\p{{L}}\p{{M}}])){_KK_CAP}"
)
_KK_CENTRAL_BODY = (
    rf"{_KK_CENTRAL_LEAD}(?:(?:{_S}+(?:{_KK_FIELD_WORD}|{_KK_CAP})|,{_S}+{_KK_FIELD_WORD})){{0,6}}{_S}+{_KK_CENTRAL_HEAD}"
)
# A name starts after a non-letter, or right after a lower-case letter where the source lost the
# space before it ("қосымшаСолтүстік Қазақстан облысы"); it ends before a lower-case letter.
_KK_START = r"(?:(?<![\p{L}\p{M}])|(?<=\p{Ll}))"
_KK_END = r"(?![\p{Ll}\p{M}])"
_KK_SURNAME_STOP = (
    r"(?!(?:Қазақстан|Республика\p{Ll}*|Осы|Бұл|Шешім\p{Ll}*|Қаулы\p{Ll}*|Бұйрық\p{Ll}*|Қосымша\p{Ll}*|"
    r"ШЕШІМ|ШЕШТІ|ҚАУЛЫ|БҰЙРЫҚ|БҰЙЫРАМЫН|КЕЛІСІЛДІ|ҚАБЫЛДАДЫ|БЕКІТІЛДІ)(?![\p{L}\p{M}]))"
)
_KK_SURNAME = rf"{_KK_SURNAME_STOP}(?=\p{{Cyrillic}})\p{{Lu}}(?:[\p{{Ll}}\p{{M}}]{{2,30}}|\p{{Lu}}{{2,30}})(?:-\p{{Lu}}[\p{{Ll}}\p{{M}}]+)?"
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

# A word before a name that is not a part of it (detection.v23): a salutation or title («Құрметті»,
# «Уважаемая», «Господину») or a Kazakh common word in an oblique case («Жобаға», «Компанияның»,
# «Директорымен»), which a given name in front of a nominative patronymic never is.
_NAME_LEAD_STOP = (
    r"(?!(?:Құрметті|Қадірлі|Уважаем\p{Ll}*|Господ\p{Ll}*|Госпож\p{Ll}*|Дорог\p{Ll}*|Директор\p{Ll}*|"
    r"Руководител\p{Ll}*|Начальник\p{Ll}*|Менеджер\p{Ll}*|Исполнител\p{Ll}*|Ответственн\p{Ll}*|Жауапты|"
    r"Басшы\p{Ll}*|Жетекші\p{Ll}*|Директоры|Төраға\p{Ll}*|Сотрудни\p{Ll}*|Заказчик\p{Ll}*|Подрядчик\p{Ll}*)"
    r"(?![\p{L}\p{M}]))"
    r"(?![\p{L}\p{M}]*(?:ға|ге|қа|ке|ның|нің|дың|дің|тың|тің|ымен|імен|ндағы|ндегі)(?![\p{L}\p{M}]))"
)
_CURRENCY_NUMBER = r"(?:[0-9]{1,3}(?:[ ,.\u00a0][0-9]{3})+|[0-9]{1,12})(?:[.,][0-9]{1,2})?"
# A sum repeated in words in brackets («(пятнадцать миллионов)», "(one hundred thousand)") and the
# minor units after the currency («00 копеек», «50 тиын»).
_IN_WORDS = r"\((?=[^()\r\n]{0,160}\p{L})[\p{L}\p{M} \t\u00a0,'’-]{3,160}\)"
_MINOR_UNITS = r"(?:[ \t\u00a0]+[0-9]{1,2}[ \t\u00a0]*(?:копе(?:ек|йки|йка)|коп\.|тиын|cents?)(?!\w))?"
_CONTRACT_NOUN = (
    r"(?:договор|контракт|соглашени[еяю]|допсоглашени[еяю]|дополнительн\p{L}{2,3}[ \t]+соглашени[еяю]|"
    r"шарт|келісімшарт|келісім|contract|agreement|purchase[ \t]+order)(?!(?:or|ors|ор|ора)\b)\p{L}{0,6}"
)
_CONTRACT_DATE = r"(?:[ \t]+(?:от|from|dated)[ \t]+[0-9]{1,2}[./][0-9]{1,2}[./][0-9]{2,4}(?:[ \t]*(?:г\.?|года))?)?"
_CONTRACT_SIGN = r"(?:№|N[o°º]?\.?|No\.?|Nr\.?|#|номер|нөмірі)"
# An identifier with a digit that is not a date: 47/2026, NS-2026-048, 15-ПД.
_CONTRACT_ID = (
    r"(?=[\p{L}0-9/._-]*[0-9])(?![0-9]{1,2}\.[0-9]{1,2}\.[0-9]{2,4}(?![0-9]))"
    r"[\p{L}0-9](?:[\p{L}0-9/._-]{0,30}[\p{L}0-9])?"
)
_GROUPED_NUMBER = r"[0-9]{1,3}(?:[ ,.\u00a0][0-9]{3})+(?:[.,][0-9]{1,2})?"
_COMMERCIAL_CUE = (
    r"(?:стоимост|сумм|цен[аеыуо]|оплат|плат[её]ж|выплат|аванс|задолженност|долг|штраф|неустойк|пен[ия]|"
    r"вознагражден|гонорар|бюджет|кредит|займ|заём|ссуд|счет на оплату|сч[её]т-фактур|инвойс|компенсац|"
    r"ущерб|убыт|иск|взыск|оклад|зарплат|премия|выручк|прибыл|тариф|перечисл|перевод|"
    r"құн|сома|баға|төле|аудар|айыппұл|өсімпұл|сыйақы|жалақ|қарыз|несие|бюджет|шығын|аванс|"
    r"invoic|price|cost|fee|payment|pay|paid|payable|amount|damages|settlement|compensation|salary|"
    r"budget|loan|credit|owe|owing|due|fine|penalty|award|claim|revenue|profit|consideration|deposit|transfer|"
    r"wire|remit|advance)"
)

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
    # A named owner between a personal identifier heading and the corresponding number.
    _prose(
        "person.requisite.ru", "PERSON",
        rf"\b(?:телефон|ИИН|ЖСН){_S}+(?P<value>(?-i:[А-ЯЁӘҒҚҢӨҰҮҺІ][а-яёәғқңөұүһі]{{2,31}}))"
        rf"{_S}*:?{_S}*(?=\+?[0-9](?:[ ()-]{{0,3}}[0-9]){{9,14}}(?!\w))", "ru", "kk",
    ),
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
        rf"(?<![\w@'-]){_NAME_LEAD_STOP}{_CYR}{_S}+(?:{_NAME_LEAD_STOP}{_CYR}{_S}+)?"
        rf"(?-i:\p{{Lu}}[\p{{Ll}}\p{{M}}]{{1,28}}(?:[ое]вич(?:а|у|ем|е)?|"
        rf"[ое]вн(?:а|ы|е|ой|у)|қызы|ұлы|улы))"
        rf"(?:{_S}+(?={_CYR}\b){_CYR})?{_NAME_BOUNDARY}", "kk", "ru",
    ),
    _prose(
        "person.initials", "PERSON",
        rf"(?<![\w@'-]){_LATIN_ABBREV_BLOCK}(?:{_INITIAL}{_S}*{_INITIAL}{_S}*{_WORD}|"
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
        rf"(?<![\w+./-])(?:(?:Flat|Apt\.?|Apartment|Suite|Ste\.?|Unit){_S}*[A-Za-z]?[0-9]{{1,6}}[A-Za-z]?{_ADDR_GAP})?"
        rf"{_HOUSE}{_S}+{_STREET_NAME}{_S}+{_EN_ROAD}(?!\w)"
        rf"{_EN_UNIT}{{0,2}}{_EN_LOCALITY}?", "en",
    ),
    _prose(
        "address.en.postal", "ADDRESS",
        rf"(?<![\w+./-])(?:(?:Flat|Apt\.?|Apartment|Suite|Ste\.?|Unit){_S}*[A-Za-z]?[0-9]{{1,6}}[A-Za-z]?{_ADDR_GAP})?"
        rf"{_HOUSE}{_S}+{_STREET_NAME_CI}{_S}+{_EN_ROAD_STRONG}(?!\w)"
        rf"{_EN_UNIT}{{0,2}}{_EN_LOCALITY_CI}", "en",
    ),
    _prose(
        "address.po_box.en", "ADDRESS",
        rf"\bP\.?{_S}*O\.?{_S}+Box{_S}+[0-9]{{1,7}}(?!\w){_EN_LOCALITY_CI}?", "en",
    ),
    _prose(
        "address.ru", "ADDRESS",
        rf"(?<!\w)(?:{_PLACE}|{_POSTAL_PREFIX})?(?:{_RU_ROAD}{_S}+(?:{_STREET_NAME_CI}|[0-9]{{1,3}}(?:-[йя])?)|{_STREET_NAME_CI}{_S}+{_RU_ROAD})"
        rf"(?:,{_S}*|{_S}+){_HOUSE_MARK}{_HOUSE}{_UNIT}{_RU_POST}", "ru",
    ),
    _prose(
        "address.ru.named_place", "ADDRESS",
        rf"(?<!\w){_PLACE}{_STREET_NAME_CI}(?:,{_S}*|{_S}+)(?:д\.|дом){_S}*"
        rf"{_HOUSE}{_UNIT}{_RU_POST}", "ru",
    ),
    _prose(
        "address.kk", "ADDRESS",
        rf"(?<!\w)(?:{_PLACE}|{_POSTAL_PREFIX})?(?:(?:{_STREET_NAME_CI}|[0-9]{{1,3}}(?:-ші)?){_S}+{_KK_ROAD}|{_KK_ROAD}{_S}+(?:{_STREET_NAME_CI}|[0-9]{{1,3}}))"
        rf"(?:,{_S}*|{_S}+){_KK_HOUSE}{_UNIT}{_RU_POST}", "kk",
    ),
    _prose(
        "org.legal.prefix", "ORGANIZATION",
        rf"(?<!\w){_CYR_LEGAL}{_S}+(?:{_QUOTED}|{_COMPOUND_ORG})(?!\w)", "kk", "ru",
    ),
    _prose(
        "org.legal.suffix", "ORGANIZATION",
        rf"(?<!\w)(?:{_QUOTED}|{_ORG_NAME}){_S}+{_CYR_LEGAL}(?:-(?:ның|нің|дың|дің|тың|тің|на|не|ға|ге|қа|ке|ны|ні|ды|ді|ты|ті|да|де|та|те|дағы|дегі|тағы|тегі|мен|бен|пен|нда|нде|нан|нен|дан|ден|тан|тен))?(?!\w)",
        "kk", "ru",
    ),
    _prose(
        "org.legal.en", "ORGANIZATION",
        # "Emily R. Carter of Carter & Hale LLP": a firm never starts on the surname of a person named
        # by an initial or a given name before it (detection.v22).
        rf"(?<!\w)(?<!(?-i:\p{{Lu}})\.{_S})(?<!(?-i:\b(?:{_FIRST_NAMES['en']})){_S}+)"
        rf"(?!(?-i:(?:{_FIRST_NAMES['en']}){_S}+(?:{_INITIAL}{_S}*)?{_WORD}{_S}+of\b))"
        rf"(?:{_QUOTED}|{_EN_INST_COMPOUND}),?{_S}+{_EN_LEGAL}(?!\w)", "en",
    ),
    _prose(
        "org.firm.en", "ORGANIZATION",
        rf"(?<![\w’'-])(?<!(?-i:\p{{Lu}})\.{_S}){_FIRM_LIST}(?:,?{_S}+{_EN_LEGAL})?(?![\w’'-])", "en",
    ),
    _prose(
        "org.associates.en", "ORGANIZATION",
        rf"(?<!\w){_EN_INST_NAME}{_S}+&{_S}+(?-i:Associates|Partners|Sons|Company)(?:,?{_S}+{_EN_LEGAL})?(?![\w’'-])",
        "en",
    ),
    _prose(
        "org.government.en", "ORGANIZATION",
        rf"(?<![\w’'-])(?:{_GOV_OF}|{_GOV_SUFFIX})(?![\w’'-])", "en",
    ),
    _prose(
        "person.judges.en", "PERSON",
        rf"(?<=\b(?-i:Before|BEFORE):?{_S}+(?:{_JUDGE},?{_S}+(?:(?-i:and){_S}+)?)*){_JUDGE}"
        rf"(?=(?:,?{_S}+(?:(?-i:and){_S}+)?{_JUDGE})*,?{_S}+{_JUDGE_TITLE}s\b)", "en",
    ),
    _prose(
        "person.judge.en", "PERSON",
        rf"(?m:(?:^{_S}*(?:(?-i:Justice|JUSTICE){_S}+)?(?P<value>{_JUDGE})|(?<![\w’'-])(?P<value>(?-i:\p{{Lu}}{{2,}}"
        rf"(?:[’'-]\p{{Lu}}+)?)))(?=,{_S}+{_JUDGE_TITLE}\b))", "en",
    ),
    _prose(
        "person.case.en", "PERSON",
        rf"(?<![\w’'.-]){_CASE_PARTY}(?={_S}+v\.{_S}+\p{{Lu}})", "en",
    ),
    _prose(
        "org.institution.kk", "ORGANIZATION",
        rf"(?<!\w)(?:{_QUOTED}|{_KK_INST_NAME}){_S}+(?:"
        r"жауапкершілігі[ \t]+шектеулі[ \t]+серіктестігі|акционерлік[ \t]+қоғамы|"
        r"университеті|академиясы|институты|"
        r"министрлігі|комитеті|департаменті|басқармасы|әкімдігі|зертханасы|"
        r"корпорациясы|компаниясы|банкі|агенттігі|орталығы|қоры|палатасы|соты)"
        r"(?:нің|ның|не|на|нде|нда|нен|нан|мен|бен|пен)?(?!\w)", "kk",
    ),
    _prose(
        "org.state.maslikhat.kk", "ORGANIZATION",
        rf"(?-i:{_KK_START}(?:{_KK_GEO_CHAIN}{_S}+)?(?:{_KK_PROPER}{_S}+{_KK_LEVEL}|{_KK_GEO_CHAIN})"
        rf"{_S}+{_KK_MASLIKHAT}{_KK_APPARATUS}{_KK_END})", "kk",
    ),
    _prose(
        "org.state.akimat.kk", "ORGANIZATION",
        rf"(?-i:{_KK_START}{_KK_GEO_CHAIN}{_S}+{_KK_AKIMAT}{_KK_END})", "kk",
    ),
    _prose(
        "org.state.central.kk", "ORGANIZATION",
        rf"(?-i:{_KK_START}(?:{_KK_GEO_CHAIN}{_S}+)?{_KK_CENTRAL_BODY}(?:{_S}+{_KK_CENTRAL_BODY})?{_KK_END})", "kk",
    ),
    _prose(
        "org.state.local.kk", "ORGANIZATION",
        rf"(?-i:{_KK_START}(?:{_KK_GEO_CHAIN}(?:{_S}+{_KK_AKIMAT})?|{_KK_PROPER}{_S}+{_KK_LEVEL})"
        rf"{_S}+{_KK_FIELD}{_S}+{_KK_LOCAL_HEAD}{_KK_END})", "kk",
    ),
    _prose(
        "org.state.quoted.kk", "ORGANIZATION",
        rf"(?-i:(?<!\w){_QUOTED}{_S}*(?:шаруашылық{_S}+жүргізу{_S}+құқығындағы{_S}+)?{_KK_STATE_FORM}{_KK_END})",
        "kk",
    ),
    _prose(
        "person.initial.cyrillic", "PERSON",
        rf"(?-i:(?:(?<![\w@'.-])|(?<=\p{{Ll}}))(?=\p{{Cyrillic}})\p{{Lu}}\.(?:{_S}*(?=\p{{Cyrillic}})\p{{Lu}}\.)?"
        rf"{_S}*{_KK_SURNAME}(?![\p{{Ll}}\p{{M}}'’-])(?!{_S}+(?:көше|даңғыл|атындағы|ауылы|улиц|проспект|имени)))",
        "kk", "ru",
    ),
    _prose(
        "org.institution.en", "ORGANIZATION",
        rf"(?<!\w){_EN_INST_COMPOUND}{_S}+(?:University|Corporation|Bank|Foundation|"
        r"Association|Laboratories|Financial Group|Capital Partners|"
        r"Credit Union|Medical Center|School District|Asset Management|(?-i:Company|COMPANY|Coalition|COALITION|"
        r"Institute|INSTITUTE|Property Group|Holdings|HOLDINGS))(?!\w)", "en",
    ),
    _prose(
        "org.institution.ru", "ORGANIZATION",
        rf"(?!банк{_S}+(?:поставщика|покупателя|заказчика|исполнителя|получателя|плательщика){_S}*:)"
        rf"(?<!\w)(?:банк|фонд|госкорпорация|корпорация|медцентр|клиника|больница|издательство|"
        rf"университет|институт|академия|министерство|комитет|департамент|агентство|акимат|"
        rf"администрация|казначейство|биржа|группа компаний|торговый дом|страховая компания){_S}+"
        rf"(?:{_QUOTED}|{_COMPOUND_ORG})(?!\w)", "ru",
    ),
    _prose(
        "org.affiliation.en", "ORGANIZATION",
        rf"\b(?:the (?:vendor|supplier|employer|manufacturer|company|client) is|"
        rf"manufactured by|under contract with|portfolio company){_S}+"
        rf"(?P<value>{_EN_INST_COMPOUND})(?![\w'’-])", "en",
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
        "amount.ru.inverted", "COMMERCIAL_AMOUNT",
        rf"(?P<value>{_AMOUNT}){_S}*(?:[—–-]|,){_S}*"
        r"(?:сумма договора|стоимость (?:договора|контракта)|цена (?:договора|контракта)|"
        r"должностной оклад|оклад|зарплата|вознаграждение|бюджет проекта|кредитный лимит)\b", "ru",
    ),
    _prose(
        "amount.en", "COMMERCIAL_AMOUNT",
        r"\b(?:(?:quoted|wholesale price(?: is)?|net margin(?: is)?|gross margin(?: is)?|"
        r"contract value(?: is)?|contract price(?: is)?|total price(?: is)?|"
        r"negotiated fee|renewal price|purchase price|license fee|royalty(?: rate)?|"
        r"annual salary|monthly salary|base salary|salary|compensation|retainer|hourly rate|"
        r"credit limit|liability cap|cap on liability|aggregate liability|maximum liability|"
        r"minimum(?: annual| quarterly| monthly)? (?:commitment|purchase|order|royalty|fee|spend|guarantee)|"
        r"annual revenue|net profit|EBITDA|liquidated damages)"
        r"(?: (?:under this agreement |hereunder )?(?:is|of|at|equal to|not to exceed|shall not exceed|will not exceed|up to|of at least))?|"
        r"(?:shall not exceed|will not exceed|not to exceed|capped at|limited to)(?: an? (?:aggregate|total|maximum) (?:amount |sum )?of)?|"
        rf"payable at|unit cost(?: is)?|unit price(?: is)?){_S}+(?P<value>{_AMOUNT})(?!\w|[.,][0-9])", "en",
    ),
    # A sum written with its currency after a commercial word of the same sentence (detection.v22):
    # "Общая стоимость поставки составляет 12 450 000 KZT", "will invoice $12,500", "Damages
    # claimed: $1,250,000". A shop price ("купили яблоки за 1500 тенге") has no such word. Thousands
    # must be grouped, so a year or a date before a sum stays outside it. A sum also written in words
    # before its currency is hidden whole, words and kopecks included: «2 500 000 (два миллиона
    # пятьсот тысяч) рублей 00 копеек» (detection.v24; before, «рублей 00» was hidden and the sum stayed).
    _prose(
        "amount.currency", "COMMERCIAL_AMOUNT",
        rf"(?=[0-9]|{_MONEY})(?<=\b{_COMMERCIAL_CUE}(?:[^.;!?\r\n]|\.(?=[0-9])){{0,80}}|"
        rf"(?:^|[\r\n]|[ \t][–—-]){_S}{{0,16}})(?<![\p{{L}}\p{{N}}.,$€£¥₸₽])"
        rf"(?P<value>{_CURRENCY_NUMBER}(?:{_SPACE}*{_SCALE})?{_SPACE}*{_IN_WORDS}{_SPACE}*{_MONEY}{_MINOR_UNITS}|"
        rf"{_MONEY}{_SPACE}*{_CURRENCY_NUMBER}(?:{_SPACE}*{_SCALE}(?!\w))?|"
        rf"{_CURRENCY_NUMBER}(?:{_SPACE}*{_SCALE})?{_SPACE}*{_MONEY})(?![\p{{L}}\p{{N}}]|[.,][0-9])",
        "kk", "ru", "en",
    ),
    # A grouped sum with its currency before the commercial word of its sentence (detection.v23):
    # «Сатып алушы 2 450 000 теңгені төлейді», «850 000 теңгені аударады», "EUR 45,000 is payable".
    _prose(
        "amount.currency.after", "COMMERCIAL_AMOUNT",
        rf"(?<![\p{{L}}\p{{N}}.,$€£¥₸₽])"
        rf"(?P<value>{_MONEY}{_SPACE}*{_GROUPED_NUMBER}(?:{_SPACE}*{_SCALE}(?!\w))?|"
        rf"{_GROUPED_NUMBER}(?:{_SPACE}*{_SCALE})?{_SPACE}*{_MONEY})(?![\p{{L}}\p{{N}}]|[.,][0-9])"
        rf"(?=(?:[^.;!?\r\n]|\.(?=[0-9])){{0,60}}?\b{_COMMERCIAL_CUE})",
        "kk", "ru", "en",
    ),
    # The number of a contract after its noun (detection.v23): «Договор № 47/2026», «Контракт
    # MIX-2026-015», "Contract No. NS-2026-048", «№ 12-ШН шарт». Without a number sign the identifier
    # must carry a letter code and a dash, so a date or a year after the noun stays readable.
    _prose(
        "contract.number", "CONTRACT_NUMBER",
        rf"\b{_CONTRACT_NOUN}(?:{_S}+(?:поставки|оказания[ \t]+услуг|подряда|аренды|займа|купли-продажи|"
        rf"on[ \t]+supply|for[ \t]+services|of[ \t]+sale))?{_CONTRACT_DATE}{_S}*(?:{_CONTRACT_SIGN}{_S}*(?P<value>{_CONTRACT_ID})|"
        rf"(?P<value>(?-i:[A-ZА-ЯЁ]{{1,8}})[-/][0-9][\p{{L}}0-9/._-]{{0,24}}[\p{{L}}0-9]))(?![\p{{L}}0-9/_-]|\.[\p{{L}}0-9])|"
        rf"{_CONTRACT_SIGN}{_S}*(?P<value>{_CONTRACT_ID})(?![\p{{L}}0-9/_-]|\.[\p{{L}}0-9]){_S}+"
        r"(?:шарт|келісімшарт|келісім)\p{L}{0,6}\b",
        "kk", "ru", "en",
    ),
    _prose(
        "terms.payment.ru", "COMMERCIAL_TERMS",
        r"\b(?:оплата|плат[её]ж|поставка)\s+(?:в течение|не позднее|через)\s+"
        r"(?:[0-9]{1,4}|[а-яё]{2,16})\s+(?:(?:рабочих|банковских|календарных)\s+)?"
        r"(?:дней|дня|суток|недель|часов)\b", "ru",
    ),
    _prose(
        "terms.settlement.ru", "COMMERCIAL_TERMS",
        r"\b(?:оплата|плат[её]ж)[ \t]+(?:производится|осуществляется)[ \t]+в течение[ \t]+"
        r"(?P<value>[0-9]{1,3}(?:[ \t]*\([а-яё]{2,20}(?:[ \t]+[а-яё]{2,20})?\))?[ \t]+"
        r"(?:(?:рабочих|банковских|календарных)[ \t]+)?(?:дней|дня|день))\b", "ru",
    ),
    _prose(
        "terms.settlement.en", "COMMERCIAL_TERMS",
        r"\binvoices?[ \t]+(?:shall|must|will)[ \t]+be[ \t]+paid[ \t]+within[ \t]+"
        r"(?P<value>(?:[0-9]{1,3}|[a-z-]{3,20}[ \t]*\([0-9]{1,3}\))[ \t]+"
        r"(?:(?:business|calendar|working)[ \t]+)?days?)\b", "en",
    ),
    _prose(
        "terms.settlement.kk", "COMMERCIAL_TERMS",
        r"\bтөлем[ \t]+(?P<value>[0-9]{1,3}[ \t]+(?:(?:жұмыс|күнтізбелік|банктік)[ \t]+)?күн(?:і|нің)?)"
        r"[ \t]+ішінде[ \t]+(?:жүргізіледі|жасалады|төленеді)\b", "kk",
    ),
    _prose(
        "terms.payment.kk", "COMMERCIAL_TERMS",
        r"\b(?:(?P<value>[0-9]{1,4}[ \t]+(?:(?:жұмыс|күнтізбелік)[ \t]+)?күн(?:нің)?[ \t]+ішінде[ \t]+(?:төлеу|жеткізу))|"
        r"(?:алдын ала төлем|аванс)[ \t]+(?:мөлшері[ \t]+)?(?P<value>[0-9]{1,3}(?:[.,][0-9]{1,2})?[ \t]*%)(?!\w)|"
        r"(?P<value>[0-9]{1,3}(?:[.,][0-9]{1,2})?[ \t]*%)[ \t]+(?:мөлшерінде[ \t]+)?(?:аванс|алдын ала төлем)\p{L}*)", "kk",
    ),
    _prose(
        "terms.payment.en", "COMMERCIAL_TERMS",
        r"\b(?:(?P<value>net[ \t]+[0-9]{1,3}[ \t]+(?:business[ \t]+)?days|"
        r"payment[ \t]+(?:due[ \t]+)?(?:within|after)[ \t]+[0-9]{1,3}[ \t]+"
        r"(?:(?:calendar|business)[ \t]+)?days?)\b|"
        r"(?:upfront|advance)[ \t]+payment[ \t]+of[ \t]+(?P<value>[0-9]{1,3}(?:\.[0-9]{1,2})?[ \t]*%)(?!\w)|"
        r"(?P<value>[0-9]{1,3}(?:\.[0-9]{1,2})?[ \t]*%)[ \t]+(?:upfront|advance)(?:[ \t]+payment)?\b)", "en",
    ),
    _prose(
        "terms.advance.ru", "COMMERCIAL_TERMS",
        r"\b(?:(?:предоплат|аванс|авансов\p{L}{1,3}[ \t]+платеж|отсрочк)\p{L}{0,3}(?:[ \t]+платежа)?)[ \t]+"
        r"(?:(?:в[ \t]+)?(?:размере|сумме)[ \t]+|на[ \t]+|составляет[ \t]+)?"
        r"(?P<value>[0-9]{1,3}(?:[.,][0-9]{1,2})?[ \t]*(?:%|дн(?:ей|я)))(?!\w)", "ru",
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
        rf"(?:[0-9]{{1,3}}(?:[.,][0-9]{{1,2}})?[ \t]*%|{_AMOUNT})(?:[ \t]+(?:за каждый день|от суммы|күніне))?(?!\w)",
        "kk", "ru",
    ),
    _prose(
        "terms.penalty.en", "COMMERCIAL_TERMS",
        r"\b(?:(?:late fee|penalty|default interest|interest rate|liquidated damages)[ \t]+"
        r"(?:of|equal to|up to|at|in the amount of)[ \t]+"
        rf"(?:[0-9]{{1,3}}(?:\.[0-9]{{1,2}})?%|{_AMOUNT})(?:[ \t]+per[ \t]+(?:day|week|month|annum|year))?(?!\w)|"
        r"liquidated damages\b(?:[ \t]+(?:and not as a penalty|equal to [^.;\r\n]{1,40}|of [^.;\r\n]{1,40}))?)", "en",
    ),
    _prose(
        "terms.share.en", "COMMERCIAL_TERMS",
        r"(?:\b(?:royalt(?:y|ies)(?: rate)?|commission(?: rate)?|(?:revenue|profit)[- ]shar(?:e|ing)(?: rate)?|"
        r"service fee|management fee|referral fee)[ \t]+(?:of|equal to|at|at a rate of)[ \t]+"
        r"(?:[0-9]{1,3}(?:\.[0-9]{1,2})?[ \t]*(?:%|percent\b)|(?:one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|twenty-five|thirty|forty|fifty|sixty|seventy|eighty|ninety)[ \t]+percent(?:\s*\([0-9]{1,3}(?:\.[0-9]{1,2})?%\))?)(?!\w)|"
        r"(?<!\w)(?:[0-9]{1,3}(?:\.[0-9]{1,2})?[ \t]*(?:%|percent\b)|(?:one|two|three|four|five|ten|fifteen|twenty|twenty-five|thirty|forty|fifty|sixty|seventy|eighty|ninety)[ \t]+percent(?:\s*\([0-9]{1,3}(?:\.[0-9]{1,2})?%\))?)[ \t]+of[ \t]+(?:(?:all|the|such|its)[ \t]+)?"
        r"(?:net|gross|total|adjusted)?[ \t]*(?:revenue|revenues|sales|profits?|receipts?|royalties|proceeds|income|margin)\b|"
        r"\b(?:revenue|profit)[- ]sharing[ \t]+(?:arrangement|split|ratio|percentage|formula|rate|fee|payments?)\b|"
        r"\b(?:share|split)[ \t]+of[ \t]+(?:the[ \t]+)?(?:net|gross)[ \t]+(?:revenues?|profits?|sales|proceeds)\b)",
        "en",
    ),
    _prose(
        "terms.share.cyrillic", "COMMERCIAL_TERMS",
        r"\b(?:роялти|доля (?:выручки|прибыли|продаж)|комиссионное вознаграждение|"
        r"түсім үлесі|пайда үлесі)[ \t]+(?:в размере[ \t]+|составляет[ \t]+|мөлшері[ \t]+)?"
        r"[0-9]{1,3}(?:[.,][0-9]{1,2})?[ \t]*%(?!\w)", "kk", "ru",
    ),
    _prose(
        "terms.liability_cap.en", "COMMERCIAL_TERMS",
        rf"\b(?:in[ \t]+no[ \t]+event[ \t]+shall[ \t]+[^.;\r\n]{{1,50}}?liability[^.;\r\n]{{0,45}}?(?:exceed|be[ \t]+limited[ \t]+to)[ \t]+(?!{_AMOUNT})[^.;\r\n]{{3,65}}|"
        rf"(?:aggregate|total|maximum|cumulative)[ \t]+liability[^.;\r\n]{{0,55}}?(?:shall[ \t]+not|will[ \t]+not|may[ \t]+not|not[ \t]+to)[ \t]+exceed[ \t]+(?!{_AMOUNT})[^.;\r\n]{{3,65}}|"
        rf"liability[ \t]+(?:under|arising[ \t]+out[ \t]+of|of[ \t]+(?:either|each|any)[ \t]+party)[^.;\r\n]{{0,40}}?(?:(?:shall[ \t]+not|will[ \t]+not)[ \t]+exceed|(?:shall[ \t]+be|is)[ \t]+limited[ \t]+to)[ \t]+(?!{_AMOUNT})[^.;\r\n]{{3,65}}|"
        rf"cap(?:ped)?[ \t]+on[ \t]+liability(?:[ \t]+(?:of|at)[ \t]+(?!{_AMOUNT})[^.;\r\n]{{3,45}})?)",
        "en",
    ),
    _prose(
        "terms.liability_cap.cyrillic", "COMMERCIAL_TERMS",
        r"\b(?:(?:совокупная|максимальная|общая)[ \t]+ответственность[^.;\r\n]{0,40}"
        r"не[ \t]+(?:превышает|может превышать|должна превышать)[ \t]+[^.;\r\n]{3,60}|"
        r"ограничение[ \t]+ответственности[^.;\r\n]{0,30}(?:суммой|размером|пределах)[ \t]+[^.;\r\n]{3,50}|"
        r"(?:жиынтық|ең жоғары|жалпы)[ \t]+жауапкершілік[^.;\r\n]{0,40}аспауы тиіс)",
        "kk", "ru",
    ),
    _prose(
        "terms.exclusivity.en", "COMMERCIAL_TERMS",
        r"\b(?:(?:sole[ \t]+and[ \t]+)?exclusive[ \t]+(?:right|rights|license|licence|licensee|distributor|distributorship|"
        r"distribution|supplier|supply|provider|reseller|agent|agency|manufacturer|manufacturing|territory|dealing|basis|arrangement|relationship)\b|"
        r"on[ \t]+an[ \t]+exclusive[ \t]+basis\b|"
        r"sole[ \t]+(?:supplier|distributor|provider|manufacturer|source|licensee)\b|"
        r"exclusively[ \t]+(?:purchase|buy|supply|distribute|sell|market|promote|manufacture)[ \t]+[^.;\r\n]{2,40})",
        "en",
    ),
    _prose(
        "terms.exclusivity.cyrillic", "COMMERCIAL_TERMS",
        r"\b(?:исключительное[ \t]+право[ \t]+(?:продажи|поставки|дистрибуции|реализации)|"
        r"эксклюзивн(?:ый|ым|ого)[ \t]+(?:дистрибьютор(?:ом|а)?|поставщик(?:ом|а)?|партн[её]р(?:ом|а)?|агент(?:ом|а)?)|"
        r"эксклюзивн(?:ые|ых)[ \t]+прав[а]?|айрықша[ \t]+(?:құқық|жеткізуші|дистрибьютор)|"
        r"эксклюзивті[ \t]+(?:құқық|дистрибьютор|жеткізуші))\b",
        "kk", "ru",
    ),
    _prose(
        "terms.non_compete.en", "COMMERCIAL_TERMS",
        r"\b(?:non-?compet(?:e|ition)[ \t]+(?:period|term|clause|obligation|covenant|agreement|restriction|provision|undertaking)"
        r"(?:[ \t]+(?:of[ \t]+|for[ \t]+(?:a[ \t]+period[ \t]+of[ \t]+)?)"
        r"(?:[0-9]{1,3}|(?:one|two|three|four|five|six|twelve|eighteen|twenty-four)(?:[ \t]*\([0-9]{1,3}\))?)"
        r"[ \t]+(?:months?|years?|days?)\b)?|"
        r"covenant[ \t]+not[ \t]+to[ \t]+compete\b|"
        r"(?:shall|will|agrees?)[ \t]+not(?:[ \t]+to)?(?:[ \t]+directly[ \t]+or[ \t]+indirectly)?[ \t]+"
        r"(?:compete[ \t]+with|(?:engage[ \t]+in|manufacture|sell|market|distribute|develop|offer|provide)[ \t]+(?:any[ \t]+)?(?:similar[ \t]+or[ \t]+)?competing[ \t]+(?:business|activity|products?|services?))\b)",
        "en",
    ),
    _prose(
        "terms.no_solicit.en", "COMMERCIAL_TERMS",
        r"\b(?:non-?solicitation[ \t]+(?:period|term|clause|obligation|covenant|restriction|provision|agreement)"
        r"(?:[ \t]+(?:of[ \t]+|for[ \t]+(?:a[ \t]+period[ \t]+of[ \t]+)?)"
        r"(?:[0-9]{1,3}|(?:one|two|three|four|five|six|twelve|eighteen|twenty-four)(?:[ \t]*\([0-9]{1,3}\))?)"
        r"[ \t]+(?:months?|years?|days?)\b)?|"
        r"(?:shall|will|agrees?)[ \t]+not(?:[ \t]+to)?(?:[ \t]+directly[ \t]+or[ \t]+indirectly)?[ \t]+"
        r"(?:solicit|recruit|hire|induce|entice|divert)(?:[ \t]*,?[ \t]*(?:or[ \t]+)?(?:solicit|recruit|hire|induce|entice|divert)){0,2}[ \t]+"
        r"[^.;\r\n]{0,40}?\b(?:employees?|personnel|staff|officers?|contractors?|customers?|clients?)\b)",
        "en",
    ),
    _prose(
        "terms.min_commit.en", "COMMERCIAL_TERMS",
        rf"\b(?:minimum[ \t]+(?:annual|quarterly|monthly|guaranteed|aggregate)?[ \t]*"
        rf"(?:purchase|order|commitment|volume|quantity|guarantee|royalty|fee|spend|quota|target)"
        rf"(?:[ \t]+(?:obligation|requirement|quantity|volume|threshold)|[ \t]+of[ \t]+(?!{_AMOUNT})[0-9][0-9,.\s]{{0,12}}[ \t]*(?:units?|items?|licenses?|seats?|tons?|cases?|orders?|%)\b)?(?!{_S}+(?:is|of|at)[ \t]+{_AMOUNT})|"
        rf"(?:agrees?[ \t]+to[ \t]+|shall[ \t]+)(?:purchase|order|buy)[ \t]+(?:at[ \t]+least|not[ \t]+less[ \t]+than|no[ \t]+less[ \t]+than|a[ \t]+minimum[ \t]+of)[ \t]+"
        rf"[0-9$€£][^.;\r\n]{{1,40}})",
        "en",
    ),
    _prose(
        "terms.min_commit.cyrillic", "COMMERCIAL_TERMS",
        r"\b(?:минимальн(?:ый|ого|ому)[ \t]+(?:годов(?:ой|ого)[ \t]+|квартальн(?:ый|ого)[ \t]+|ежемесячн(?:ый|ого)[ \t]+)?"
        r"(?:объ[её]м[а]?[ \t]+(?:закупок|заказов|поставок|продаж)|размер[а]?[ \t]+заказа|гарантированный[ \t]+плат[её]ж)|"
        r"ең[ \t]+төменгі[ \t]+(?:жылдық[ \t]+|тоқсандық[ \t]+|айлық[ \t]+)?(?:сатып[ \t]+алу[ \t]+көлемі|тапсырыс[ \t]+көлемі|міндеттеме))\b",
        "kk", "ru",
    ),
    _prose(
        "terms.price_restrict.en", "COMMERCIAL_TERMS",
        r"\b(?:most[- ]favored[- ](?:nation|customer|pricing|client|buyer|licensee|treatment)|"
        r"MFN[ \t]+(?:pricing|clause|provision)|"
        r"most[ \t]+favorable[ \t]+(?:price|pricing|terms|rates)|"
        r"(?:price[ \t]+(?:cap|floor|ceiling|restriction|protection)|minimum[ \t]+resale[ \t]+price|lowest[ \t]+(?:price|rate)[ \t]+offered)|"
        r"(?:shall|will)[ \t]+not[ \t]+(?:increase|raise)[ \t]+(?:its[ \t]+)?(?:prices?|rates?|fees?)[ \t]+"
        r"(?:by[ \t]+)?more[ \t]+than[ \t]+[0-9]{1,3}(?:\.[0-9]{1,2})?%)",
        "en",
    ),
    _prose(
        "terms.price_restrict.cyrillic", "COMMERCIAL_TERMS",
        r"\b(?:режим[а]?[ \t]+наибольшего[ \t]+благоприятствования|"
        r"наиболее[ \t]+благоприятн(?:ые|ых)[ \t]+(?:цен[аы]?|услови[яй])|"
        r"не[ \t]+повышать[ \t]+цены[ \t]+более[ \t]+чем[ \t]+на[ \t]+[0-9]{1,3}(?:[.,][0-9]{1,2})?%|"
        r"ең[ \t]+қолайлы[ \t]+баға[ \t]+шарттары)\b",
        "kk", "ru",
    ),
    _prose(
        "terms.restrictive.cyrillic", "COMMERCIAL_TERMS",
        r"\b(?:условие эксклюзивности|запрет на конкуренцию|обязательство о неконкуренции|"
        r"запрет на переманивание|обязательство о непереманивании|"
        r"бәсекелестікке тыйым|бәсекелеспеу туралы міндеттеме)"
        r"(?:[ \t]+(?:на[ \t]+|сроком[ \t]+)?[0-9]{1,3}[ \t]+(?:месяц(?:а|ев)?|лет|год(?:а)?|жыл|ай))?\b",
        "kk", "ru",
    ),
)

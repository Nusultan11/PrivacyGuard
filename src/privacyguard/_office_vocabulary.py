"""Closed vocabularies of Office markup: values that Office itself writes and that carry no document text.

A markup attribute is structural only when its schema type is closed (a number, a flag, an identifier,
an enumeration token, a colour, a language tag) or when it names a script, a font or a built-in style
from the lists below. Every other attribute value stays a scanned text value, so a name typed into a
custom style or an unknown font is still found.
"""

import re


# Identifiers, numbers and flags that Office writes into markup (GUIDs, revision ids, sizes). Integers
# keep at most ten digits (32-bit identifiers and EMU sizes), so a twelve-digit IIN or a card number in an
# attribute is still scanned as text.
CLOSED = re.compile(
    r"\{[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}\}"
    r"|[+-]?[0-9]{1,10}(?:\.[0-9]{1,20})?|true|false"
)
# Schema enumerations (ST_* types) are ASCII words that start with a small letter: ctr, sng, both,
# minorHAnsi, bg1, accent1, windowText, doNotCompress.
_ENUM_ATTRIBUTES = frozenset("""
    val type cmpd cap algn anchor wrap dir orient pos prst sz spc rtl vert horz b i u strike
    baseline kern eaLnBrk latinLnBrk hangingPunct fontStyle fontWeight patternType
    asciiTheme hAnsiTheme eastAsiaTheme cstheme themeColor themeFill themeFont style
    alignment horizontal vertical border lineRule relativeFrom fmt charSet pitchFamily
""".split())
_TOKEN = re.compile(r"[a-z][A-Za-z0-9]{0,31}")
# Colours, flags, panose, signatures and revision ids: hexadecimal with at least one letter.
_HEX = re.compile(r"(?=[0-9A-Fa-f]*[A-Fa-f])[0-9A-Fa-f]{2,64}")
_LANGUAGE = re.compile(r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,8}){0,3}|x-none")
# Theme font slots (+mn-lt) and percentages or measurements with a unit (50%, 12pt, 1.5in).
_THEME_FONT = re.compile(r"\+m[nj]-(?:lt|ea|cs)")
_MEASURE = re.compile(r"[+-]?[0-9]{1,10}(?:\.[0-9]{1,10})?(?:%|pt|in|cm|mm|pc|pi|emu)")
_SCHEMA = re.compile(
    r"https?://schemas\.(?:microsoft\.com|openxmlformats\.org)(?:/[A-Za-z0-9._-]{1,64}){0,12}/?"
    r"|urn:schemas-microsoft-com(?::[A-Za-z0-9._-]{1,64}){1,6}"
)
# Separators and placeholders without letters or digits (",", ";", "--", "."), and space-separated
# namespace prefixes (mc:Ignorable="w14 w15").
_PUNCTUATION = re.compile(r"[^\w\s]{1,8}")
_PREFIXES = re.compile(r"[a-z][a-z0-9]{0,15}(?: [a-z][a-z0-9]{0,15}){0,31}")
_PANOSE = re.compile(r"[0-9A-Fa-f]{20}")
# Excel table and pivot style names.
_TABLE_STYLE = re.compile(r"(?:TableStyle|PivotStyle|SlicerStyle|TimeSlicerStyle)(?:Light|Medium|Dark)[0-9]{1,2}")
# Word numbering placeholders and field-free list labels: "%1.", "%1.%2.", "", "-".
_LEVEL_TEXT = re.compile(r"[%0-9.)(\-–•▪●·o§·*>·–—:\s]{0,16}")

# ISO 15924 script codes, with the Office-specific "Viet" and "Uigh" written by Office themes.
SCRIPTS = frozenset("""
    Adlm Afak Aghb Ahom Arab Aran Armi Armn Avst Bali Bamu Bass Batk Beng Bhks Blis Bopo Brah Brai Bugi
    Buhd Cakm Cans Cari Cham Cher Chis Chrs Cirt Copt Cpmn Cprt Cyrl Cyrs Deva Diak Dogr Dsrt Dupl Egyd
    Egyh Egyp Elba Elym Ethi Gara Geok Geor Glag Gong Gonm Goth Gran Grek Gujr Gukh Guru Hanb Hang Hani
    Hano Hans Hant Hatr Hebr Hira Hluw Hmng Hmnp Hrkt Hung Inds Ital Jamo Java Jpan Jurc Kali Kana Kawi
    Khar Khmr Khoj Kitl Kits Knda Kore Kpel Krai Kthi Lana Laoo Latf Latg Latn Leke Lepc Limb Lina Linb
    Lisu Loma Lyci Lydi Mahj Maka Mand Mani Marc Maya Medf Mend Merc Mero Mlym Modi Mong Moon Mroo Mtei
    Mult Mymr Nagm Nand Narb Nbat Newa Nkdb Nkgb Nkoo Nshu Ogam Olck Onao Orkh Orya Osge Osma Ougr Palm
    Pauc Pcun Pelm Perm Phag Phli Phlp Phlv Phnx Piqd Plrd Prti Psin Ranj Rjng Rohg Roro Runr Samr Sara
    Sarb Saur Sgnw Shaw Shrd Shui Sidd Sidt Sind Sinh Sogd Sogo Sora Soyo Sund Sunu Sylo Syrc Syre Syrj
    Syrn Tagb Takr Tale Talu Taml Tang Tavt Tayo Telu Teng Tfng Tglg Thaa Thai Tibt Tirh Tnsa Todr Tols
    Toto Tutg Ugar Vaii Visp Vith Wara Wcho Wole Xpeo Xsux Yezi Yiii Zanb Zinh Zmth Zsye Zsym Zxxx Zyyy
    Zzzz Viet Uigh
""".split())

# Fonts installed with Windows 10/11 and Microsoft Office, the per-script fonts of the Office themes,
# and common Cyrillic and open fonts. A font outside this list is scanned like any text.
FONTS = frozenset(name.strip() for name in """
    Agency FB|Aharoni|Aldhabi|Algerian|Andalus|Angsana New|AngsanaUPC|Aparajita|Aptos|Aptos Black|
    Aptos Display|Aptos ExtraBold|Aptos Light|Aptos Mono|Aptos Narrow|Aptos SemiBold|Aptos Serif|
    Arabic Typesetting|Arial|Arial Black|Arial Narrow|Arial Nova|Arial Rounded MT Bold|Arial Unicode MS|
    Bahnschrift|Baskerville Old Face|Batang|BatangChe|Bauhaus 93|Bell MT|Berlin Sans FB|Bernard MT Condensed|
    Blackadder ITC|Bodoni MT|Book Antiqua|Bookman Old Style|Bookshelf Symbol 7|Bradley Hand ITC|
    Britannic Bold|Broadway|Browallia New|BrowalliaUPC|Brush Script MT|Calibri|Calibri Light|Californian FB|
    Calisto MT|Cambria|Cambria Math|Candara|Candara Light|Cascadia Code|Cascadia Mono|Castellar|Centaur|
    Century|Century Gothic|Century Schoolbook|Chiller|Colonna MT|Comic Sans MS|Consolas|Constantia|
    Cooper Black|Copperplate Gothic Bold|Copperplate Gothic Light|Corbel|Corbel Light|Cordia New|CordiaUPC|
    Courier|Courier New|Curlz MT|DaunPenh|David|DengXian|DengXian Light|DFKai-SB|DilleniaUPC|DokChampa|
    Dotum|DotumChe|Dubai|Dubai Light|Dubai Medium|Ebrima|Edwardian Script ITC|Elephant|Engravers MT|
    Eras Bold ITC|Eras Demi ITC|Eras Light ITC|Eras Medium ITC|Estrangelo Edessa|EucrosiaUPC|Euphemia|
    FangSong|Felix Titling|Footlight MT Light|Forte|Franklin Gothic Book|Franklin Gothic Demi|
    Franklin Gothic Heavy|Franklin Gothic Medium|FrankRuehl|FreesiaUPC|Freestyle Script|French Script MT|
    Gabriola|Gadugi|Garamond|Gautami|Georgia|Gigi|Gill Sans MT|Gisha|Gloucester MT Extra Condensed|
    Goudy Old Style|Goudy Stout|Gulim|GulimChe|Gungsuh|GungsuhChe|Haettenschweiler|Harlow Solid Italic|
    Harrington|High Tower Text|Holo MDL2 Assets|Impact|Imprint MT Shadow|Informal Roman|Ink Free|
    IrisUPC|Iskoola Pota|JasmineUPC|Javanese Text|Jokerman|Juice ITC|KaiTi|Kalinga|Kartika|Khmer UI|
    KodchiangUPC|Kokila|Kristen ITC|Kunstler Script|Lao UI|Latha|Leelawadee|Leelawadee UI|
    Leelawadee UI Semilight|Levenim MT|LilyUPC|Lucida Bright|Lucida Calligraphy|Lucida Console|Lucida Fax|
    Lucida Handwriting|Lucida Sans|Lucida Sans Typewriter|Lucida Sans Unicode|Magneto|Maiandra GD|
    Malgun Gothic|Malgun Gothic Semilight|Mangal|Marlett|Matura MT Script Capitals|Meiryo|Meiryo UI|
    Microsoft Himalaya|Microsoft JhengHei|Microsoft JhengHei Light|Microsoft JhengHei UI|
    Microsoft JhengHei UI Light|Microsoft New Tai Lue|Microsoft PhagsPa|Microsoft Sans Serif|
    Microsoft Tai Le|Microsoft Uighur|Microsoft YaHei|Microsoft YaHei Light|Microsoft YaHei UI|
    Microsoft YaHei UI Light|Microsoft Yi Baiti|MingLiU|MingLiU-ExtB|MingLiU_HKSCS|MingLiU_HKSCS-ExtB|
    Miriam|Miriam Fixed|Mistral|Modern|Modern No. 20|Mongolian Baiti|Monotype Corsiva|MoolBoran|MS Gothic|
    MS Mincho|MS Outlook|MS PGothic|MS PMincho|MS Reference Sans Serif|MS Reference Specialty|MS Sans Serif|
    MS Serif|MS UI Gothic|MT Extra|MV Boli|Myanmar Text|Narkisim|Niagara Engraved|Niagara Solid|
    Nirmala Text|Nirmala Text Semilight|Nirmala UI|Nirmala UI Semilight|NSimSun|Nyala|OCR A Extended|
    Old English Text MT|Onyx|Palace Script MT|Palatino Linotype|Papyrus|Parchment|Perpetua|
    Perpetua Titling MT|Phagspa|Plantagenet Cherokee|Playbill|PMingLiU|PMingLiU-ExtB|Poor Richard|Pristina|
    Raavi|Rage Italic|Ravie|Rockwell|Rockwell Condensed|Rockwell Extra Bold|Rod|Roman|Sakkal Majalla|
    Sans Serif Collection|Script|Script MT Bold|Segoe Fluent Icons|Segoe MDL2 Assets|Segoe Print|
    Segoe Script|Segoe UI|Segoe UI Black|Segoe UI Emoji|Segoe UI Historic|Segoe UI Light|Segoe UI Semibold|
    Segoe UI Semilight|Segoe UI Symbol|Segoe UI Variable|Shonar Bangla|Showcard Gothic|Shruti|SimHei|
    Simplified Arabic|Simplified Arabic Fixed|SimSun|SimSun-ExtB|SimSun-ExtG|Sitka Text|Small Fonts|
    Snap ITC|Stencil|Sylfaen|Symbol|Tahoma|Tempus Sans ITC|Times New Roman|Traditional Arabic|
    Trebuchet MS|Tunga|Tw Cen MT|Tw Cen MT Condensed|Urdu Typesetting|Utsaah|Vani|Verdana|Vijaya|
    Viner Hand ITC|Vivaldi|Vladimir Script|Vrinda|Webdings|Wide Latin|Wingdings|Wingdings 2|Wingdings 3|
    Yu Gothic|Yu Gothic Light|Yu Gothic Medium|Yu Gothic UI|Yu Gothic UI Light|Yu Gothic UI Semibold|
    Yu Gothic UI Semilight|Yu Mincho|
    PT Sans|PT Sans Caption|PT Sans Narrow|PT Serif|PT Serif Caption|PT Mono|PT Astra Sans|PT Astra Serif|
    Liberation Sans|Liberation Serif|Liberation Mono|Liberation Sans Narrow|DejaVu Sans|DejaVu Serif|
    DejaVu Sans Mono|Noto Sans|Noto Serif|Noto Sans Mono|Open Sans|Roboto|Roboto Condensed|Roboto Mono|
    Roboto Slab|Lato|Montserrat|Source Sans Pro|Source Serif Pro|Fira Sans|Inter|Helvetica|Helvetica Neue|
    Carlito|Caladea|Arimo|Tinos|Cousine|Times|Kz Times New Roman|Times New Roman KZ|Arial KZ|KZ Arial|
    Kz Arial|Times/Kazakh|Arial/Kazakh|
    宋体|新細明體|細明體|游ゴシック|游ゴシック Light|游明朝|等线|等线 Light|맑은 고딕|ＭＳ ゴシック|ＭＳ 明朝|
    ＭＳ Ｐゴシック|ＭＳ Ｐ明朝|メイリオ|黑体|微软雅黑|楷体|仿宋|굴림|돋움|바탕|궁서
""".split("|") if name.strip())
_FONTS = frozenset(name.casefold() for name in FONTS)

# Built-in Word style names as Word writes them (English names in the file), and Russian names that
# Word writes for the linked character styles of a Russian user interface.
_BUILTIN_STYLE = re.compile(
    r"(?:Normal|Normal \(Web\)|Normal Indent|Normal Table|No List|No Spacing|Default Paragraph Font|"
    r"Table Normal|Table Grid(?: [1-8])?|Table Theme|Table Professional|Table Elegant|Table Contemporary|"
    r"Table (?:Simple|Classic|Colorful|Columns|List|Subtle|3D effects|Web) [1-8]|"
    r"[Hh]eading [1-9]|Title|Subtitle|Quote|Intense Quote|Emphasis|Strong|Subtle Emphasis|"
    r"Intense Emphasis|Subtle Reference|Intense Reference|Book Title|Bibliography|TOC Heading|"
    r"toc [1-9]|index [1-9]|index heading|caption|table of figures|table of authorities|toa heading|"
    r"footnote (?:text|reference)|endnote (?:text|reference)|annotation (?:text|reference|subject)|"
    r"header|footer|Header|Footer|page number|line number|macro|Macro Text|envelope (?:address|return)|"
    r"Balloon Text|Document Map|Plain Text|Body Text(?: [23])?|Body Text First Indent(?: 2)?|"
    r"Body Text Indent(?: [23])?|Block Text|Closing|Signature|E-mail Signature|Salutation|Date|"
    r"Note Heading|Message Header|List(?: [2-5])?|List (?:Bullet|Number|Continue)(?: [2-5])?|"
    r"List Paragraph|Outline List [1-3]|Hyperlink|FollowedHyperlink|Placeholder Text|Revision|"
    r"HTML (?:Acronym|Address|Bottom of Form|Cite|Code|Definition|Keyboard|Preformatted|Sample|"
    r"Top of Form|Typewriter|Variable)|Hashtag|Mention|Smart Hyperlink|Smart Link|Unresolved Mention|"
    r"(?:Light|Medium|Dark|Colorful) (?:Shading|List|Grid)(?: [1-3])?(?: Accent [1-6])?|"
    r"Medium (?:Shading|List|Grid) [1-3](?: Accent [1-6])?|"
    r"(?:Grid|List) Table (?:1 Light|2|3|4|5 Dark|6 Colorful|7 Colorful)(?: Accent [1-6])?|"
    r"Grid Table Light|Plain Table [1-5]|"
    r"Обычный|Обычная таблица|Нет списка|Сетка таблицы|Абзац списка|Без интервала|Заголовок(?: [1-9])?|"
    r"Подзаголовок|Название|Верхний колонтитул|Нижний колонтитул|Текст сноски|Знак сноски|"
    r"Текст концевой сноски|Знак концевой сноски|Текст примечания|Знак примечания|Тема примечания|"
    r"Текст выноски|Гиперссылка|Просмотренная гиперссылка|Основной текст(?: [23])?|Номер страницы|"
    r"Обычный \(веб\)|Цитата|Выделенная цитата|Строгий|Выделение|Название книги|Заголовок оглавления|"
    r"Оглавление [1-9]|Обычный кесте|Тізім жоқ|Кесте торы|Тізім абзацы)"
    r"(?: Char| Знак| Таңба)?",
    re.IGNORECASE,
)
_STYLE_ID = re.compile(
    r"(?:[A-Z][A-Za-z]{1,40}(?:[1-9])?(?:-Accent[1-6])?(?:Char)?|TOC[1-9]|TOCHeading|HTML[A-Za-z]{2,20})"
)
_STYLE_IDS = frozenset(re.sub(r"[ ()\-]", "", name) for name in (
    "Normal", "NormalWeb", "NormalIndent", "TableNormal", "NoList", "NoSpacing", "DefaultParagraphFont",
    "TOCHeading", *(f"TOC{level}" for level in range(1, 10)),
))
_THEMES = frozenset({
    "Office", "Office Theme", "Office 2013 - 2022 Theme", "Office 2007 - 2010", "Office 2013 - 2022",
    "Тема Office", "Стандартная", "Office тақырыбы", "Стандартты",
})
# Excel built-in cell styles, as Excel writes them for a Russian, Kazakh or English interface.
_CELL_STYLES = frozenset({"Normal", "Обычный", "Қалыпты", "Hyperlink", "Гиперссылка", "Comma", "Currency",
                          "Percent", "Финансовый", "Денежный", "Процентный"})

# Bibliography styles shipped with Word (customXml sources part).
_BIBLIOGRAPHY = re.compile(
    r"/?(?:APA|MLA|Chicago|GB7714|GostName|GostTitle|GOST - Name Sort|GOST - Title Sort|IEEE|ISO690|"
    r"ISO690Nmerical|ISO 690 - First Element and Date|ISO 690 - Numerical Reference|SIST02|Turabian|"
    r"HarvardAnglia2008|Harvard - Anglia|APASixthEditionOfficeOnline|MLASeventhEditionOfficeOnline|"
    r"ChicagoFifteenthEditionOfficeOnline)(?:\.XSL)?",
    re.IGNORECASE,
)
FONT_ATTRIBUTES = frozenset({"typeface", "ascii", "hAnsi", "eastAsia", "cs"})
# (element, attribute) pairs whose value is a font name.
_FONT_FIELDS = frozenset({("font", "name"), ("altName", "val"), ("name", "val"), ("rFont", "val"),
                          ("mathFont", "val"), ("latin", "typeface"), ("ea", "typeface"), ("cs", "typeface"),
                          ("sym", "typeface"), ("buFont", "typeface"), ("font", "typeface")})
_STYLE_FIELDS = frozenset({("name", "val"), ("aliases", "val"), ("lsdException", "name")})
_STYLE_REFERENCES = frozenset({"style", "basedOn", "next", "link", "pStyle", "rStyle", "tblStyle",
                               "numStyleLink", "styleLink"})


def _local(name: str) -> str:
    return name.rsplit("}", 1)[-1]


def builtin_style(value: str) -> bool:
    return _BUILTIN_STYLE.fullmatch(value) is not None


def structural(element: str, attribute: str, value: str) -> bool:
    """Whether a markup attribute value is closed by its schema type and carries no document text."""
    tag, name = _local(element), _local(attribute)
    if name in ("Ignorable", "Requires") and _PREFIXES.fullmatch(value):
        return True
    if name in ("uri", "schema") and _SCHEMA.fullmatch(value):
        return True
    if tag in ("tableStyleInfo", "tableStyles") and _TABLE_STYLE.fullmatch(value):
        return True
    if name in FONT_ATTRIBUTES and _THEME_FONT.fullmatch(value):
        return True
    if name in ("lang", "altLang") or tag in ("lang", "themeFontLang"):
        return bool(_LANGUAGE.fullmatch(value))
    if (name in ("name", "author", "initials", "userId", "providerId", "styleId", "script",
                 "descr", "title", "tooltip", "alias", "typeface", "ascii", "hAnsi", "eastAsia", "cs")
            or tag in ("tblCaption", "tblDescription", "tooltip", "alias", "lvlText")
            or (tag, name) in _FONT_FIELDS or (tag, name) in _STYLE_FIELDS
            or tag in _STYLE_REFERENCES and name == "val"):
        pass  # Only the field-specific closed lists below apply to free text.
    elif (CLOSED.fullmatch(value) or _HEX.fullmatch(value) or _MEASURE.fullmatch(value)
          or _PUNCTUATION.fullmatch(value) or (name in _ENUM_ATTRIBUTES and _TOKEN.fullmatch(value))):
        return True
    if (name.startswith("panose") or tag.startswith("panose")) and _PANOSE.fullmatch(value):
        return True
    if name == "script":
        return value in SCRIPTS
    if name in FONT_ATTRIBUTES or (tag, name) in _FONT_FIELDS:
        if value.casefold() in _FONTS:
            return True
    if (tag, name) in _STYLE_FIELDS and builtin_style(value):
        return True
    if (tag == "style" and name == "styleId") or (tag in _STYLE_REFERENCES and name == "val"):
        if value in _STYLE_IDS or (_STYLE_ID.fullmatch(value) and builtin_style(_spaced(value))):
            return True
    if tag in ("theme", "fontScheme", "clrScheme", "fmtScheme") and name == "name":
        return value in _THEMES
    if tag == "Sources" and name in ("StyleName", "SelectedStyle", "Version"):
        return _BIBLIOGRAPHY.fullmatch(value) is not None
    if tag == "cellStyle" and name == "name":
        return value in _CELL_STYLES
    if tag in ("lvlText", "lvlPicBulletId") and name == "val":
        return _LEVEL_TEXT.fullmatch(value) is not None
    return False


def _spaced(identifier: str) -> str:
    """Word's style id is the built-in name without blanks: Heading1Char → Heading 1 Char."""
    text = identifier.replace("-Accent", " Accent ")
    text = re.sub(r"(?<=[a-z])(?=[A-Z0-9])|(?<=[0-9])(?=[A-Z])", " ", text)
    return text

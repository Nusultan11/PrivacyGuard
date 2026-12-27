"""Regression tests for the defects of the 1.19.0 installed-product QA (PG-QA-01 … PG-QA-21).

Synthetic documents only. The markup copies the structures that Microsoft Word, Excel, PowerPoint,
python-docx, openpyxl and ReportLab write (styles, settings, numbering, themes, notes, comments,
printer settings, legacy note drawings, pagination artifacts); the text values are fictional.
"""

import io
import json
import time
import zipfile
from pathlib import Path

import pymupdf
import pytest

from conftest import (
    A, R, S, W, call, elements_by_path, local, make_package, make_pptx, marker, relationships, unmarked, values,
)
from privacyguard import _office_vocabulary as vocabulary
from privacyguard.detection import Detector
from privacyguard.document_ir import Issue
from privacyguard.protection import ProtectionError
from privacyguard.segments import Segment


W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
W15 = "http://schemas.microsoft.com/office/word/2012/wordml"
MATH = "http://schemas.openxmlformats.org/officeDocument/2006/math"
VML_O = "urn:schemas-microsoft-com:office:office"
VML_V = "urn:schemas-microsoft-com:vml"
MS_REL = "http://schemas.microsoft.com/office/2011/relationships/"
_OFFICE_SCRIPTS = (("Jpan", "Yu Gothic"), ("Beng", "Vrinda"), ("Cher", "Plantagenet Cherokee"),
                   ("Khmr", "DaunPenh"), ("Uigh", "Microsoft Uighur"), ("Hans", "等线"))


def theme(prefix="a"):
    fonts = "".join(f'<{prefix}:font script="{script}" typeface="{face}"/>' for script, face in _OFFICE_SCRIPTS)
    return (f'<{prefix}:theme xmlns:{prefix}="{A}" name="Тема Office"><{prefix}:themeElements>'
            f'<{prefix}:clrScheme name="Office"><{prefix}:dk1><{prefix}:sysClr val="windowText" lastClr="000000"/>'
            f'</{prefix}:dk1></{prefix}:clrScheme><{prefix}:fontScheme name="Office"><{prefix}:majorFont>'
            f'<{prefix}:latin typeface="Calibri Light" panose="020F0302020204030204"/><{prefix}:ea typeface=""/>'
            f'<{prefix}:cs typeface=""/>{fonts}</{prefix}:majorFont><{prefix}:minorFont>'
            f'<{prefix}:latin typeface="Calibri"/></{prefix}:minorFont></{prefix}:fontScheme>'
            f'<{prefix}:fmtScheme name="Office"><{prefix}:lnStyleLst><{prefix}:ln w="6350" cap="flat" cmpd="sng" '
            f'algn="ctr"><{prefix}:solidFill><{prefix}:schemeClr val="phClr"/></{prefix}:solidFill>'
            f'<{prefix}:prstDash val="solid"/></{prefix}:ln></{prefix}:lnStyleLst></{prefix}:fmtScheme>'
            f'</{prefix}:themeElements></{prefix}:theme>')


def word_document(body, *, styles_extra="", settings=True, notes=True, link=None):
    """A package with the parts Microsoft Word writes for one ordinary document."""
    doc = (f'<w:document xmlns:w="{W}" xmlns:r="{R}" xmlns:w14="{W14}" xmlns:mc="http://schemas.openxmlformats.org/'
           f'markup-compatibility/2006" mc:Ignorable="w14"><w:body>{body}<w:sectPr w:rsidR="00EA3B89">'
           '<w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" w:right="850" w:bottom="1134" w:left="1701" '
           'w:header="708" w:footer="708" w:gutter="0"/><w:cols w:space="708"/><w:docGrid w:linePitch="360"/>'
           '</w:sectPr></w:body></w:document>')
    styles = (f'<w:styles xmlns:w="{W}" xmlns:w14="{W14}"><w:docDefaults><w:rPrDefault><w:rPr>'
              '<w:rFonts w:asciiTheme="minorHAnsi" w:eastAsiaTheme="minorHAnsi" w:hAnsiTheme="minorHAnsi" '
              'w:cstheme="minorBidi"/><w:sz w:val="22"/><w:lang w:val="ru-RU" w:eastAsia="en-US" w:bidi="ar-SA"/>'
              '</w:rPr></w:rPrDefault></w:docDefaults><w:latentStyles w:defLockedState="0" w:defUIPriority="99" '
              'w:count="376"><w:lsdException w:name="Normal" w:uiPriority="0" w:qFormat="1"/><w:lsdException '
              'w:name="heading 1" w:uiPriority="9" w:qFormat="1"/><w:lsdException w:name="Grid Table 4 Accent 5" '
              'w:uiPriority="49"/><w:lsdException w:name="Smart Hyperlink" w:semiHidden="1"/></w:latentStyles>'
              '<w:style w:type="paragraph" w:default="1" w:styleId="a"><w:name w:val="Normal"/><w:qFormat/></w:style>'
              '<w:style w:type="character" w:customStyle="1" w:styleId="a4"><w:name w:val="Верхний колонтитул Знак"/>'
              '<w:basedOn w:val="a0"/><w:link w:val="a3"/><w:uiPriority w:val="99"/></w:style>'
              '<w:style w:type="table" w:styleId="TableGrid"><w:name w:val="Table Grid"/><w:basedOn w:val="TableNormal"/>'
              '<w:tblPr><w:tblStyleRowBandSize w:val="1"/><w:tblStyleColBandSize w:val="1"/><w:tblBorders>'
              '<w:top w:val="single" w:sz="4" w:space="0" w:color="auto"/></w:tblBorders></w:tblPr></w:style>'
              f'{styles_extra}</w:styles>')
    settings_xml = (f'<w:settings xmlns:w="{W}" xmlns:m="{MATH}" xmlns:o="{VML_O}" xmlns:v="{VML_V}" '
                    f'xmlns:w14="{W14}" xmlns:w15="{W15}"><w:zoom w:percent="100"/><w:proofState w:spelling="clean"/>'
                    '<w:defaultTabStop w:val="708"/><w:characterSpacingControl w:val="doNotCompress"/>'
                    '<w:footnotePr><w:footnote w:id="-1"/><w:footnote w:id="0"/></w:footnotePr><w:compat>'
                    '<w:useFELayout/><w:compatSetting w:name="compatibilityMode" '
                    'w:uri="http://schemas.microsoft.com/office/word" w:val="15"/></w:compat><w:rsids>'
                    '<w:rsidRoot w:val="00EA3B89"/></w:rsids><m:mathPr><m:mathFont m:val="Cambria Math"/>'
                    '<m:brkBin m:val="before"/><m:brkBinSub m:val="--"/><m:defJc m:val="centerGroup"/></m:mathPr>'
                    '<w:themeFontLang w:val="ru-RU"/><w:shapeDefaults><o:shapedefaults v:ext="edit" spidmax="1026"/>'
                    '<o:shapelayout v:ext="edit"><o:idmap v:ext="edit" data="1"/></o:shapelayout></w:shapeDefaults>'
                    '<w:decimalSymbol w:val=","/><w:listSeparator w:val=";"/><w14:docId w14:val="28F875A0"/>'
                    '<w15:docId w15:val="{FD7DBB3D-9998-4D19-AC74-01AAFE1D9B53}"/></w:settings>')
    fonts = (f'<w:fonts xmlns:w="{W}"><w:font w:name="Times New Roman"><w:panose1 w:val="02020603050405020304"/>'
             '<w:charset w:val="CC"/><w:family w:val="roman"/><w:pitch w:val="variable"/><w:sig w:usb0="E0002EFF" '
             'w:usb1="C000785B" w:usb2="00000009" w:usb3="00000000" w:csb0="000001FF" w:csb1="00000000"/>'
             '</w:font></w:fonts>')
    numbering = (f'<w:numbering xmlns:w="{W}"><w:abstractNum w:abstractNumId="0"><w:nsid w:val="1A2B3C4D"/>'
                 '<w:multiLevelType w:val="hybridMultilevel"/><w:lvl w:ilvl="0"><w:start w:val="1"/>'
                 '<w:numFmt w:val="decimal"/><w:lvlText w:val="%1."/><w:lvlJc w:val="left"/></w:lvl></w:abstractNum>'
                 '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>')
    parts = {"word/document.xml": doc, "word/styles.xml": styles, "word/fontTable.xml": fonts,
             "word/numbering.xml": numbering, "word/theme/theme1.xml": theme()}
    types = {"word/document.xml": "wordprocessingml.document.main+xml", "word/styles.xml": "wordprocessingml.styles+xml",
             "word/fontTable.xml": "wordprocessingml.fontTable+xml", "word/numbering.xml": "wordprocessingml.numbering+xml",
             "word/theme/theme1.xml": "theme+xml"}
    rels = [("rId1", "styles", "styles.xml", ""), ("rId2", "fontTable", "fontTable.xml", ""),
            ("rId3", "numbering", "numbering.xml", ""), ("rId4", "theme", "theme/theme1.xml", "")]
    if settings:
        parts["word/settings.xml"] = settings_xml
        types["word/settings.xml"] = "wordprocessingml.settings+xml"
        rels.append(("rId5", "settings", "settings.xml", ""))
    if notes:
        parts["word/footnotes.xml"] = (
            f'<w:footnotes xmlns:w="{W}"><w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p>'
            '</w:footnote><w:footnote w:type="continuationSeparator" w:id="0"><w:p><w:r><w:continuationSeparator/>'
            '</w:r></w:p></w:footnote><w:footnote w:id="1"><w:p><w:r><w:footnoteRef/></w:r><w:r>'
            '<w:t xml:space="preserve"> Тел. для сверки +7 701 555 01 19</w:t></w:r></w:p></w:footnote></w:footnotes>')
        parts["word/comments.xml"] = (
            f'<w:comments xmlns:w="{W}"><w:comment w:id="0" w:author="Fictional Reviewer" w:date="2026-12-14T10:00:00Z" '
            'w:initials="FR"><w:p><w:r><w:annotationRef/></w:r><w:r><w:t>Проверить почту aigerim@example.kz</w:t>'
            '</w:r></w:p></w:comment></w:comments>')
        parts["word/people.xml"] = (
            f'<w15:people xmlns:w15="{W15}"><w15:person w15:author="Fictional Reviewer"><w15:presenceInfo '
            'w15:providerId="None" w15:userId="Fictional Reviewer"/></w15:person></w15:people>')
        types.update({"word/footnotes.xml": "wordprocessingml.footnotes+xml",
                      "word/comments.xml": "wordprocessingml.comments+xml",
                      "word/people.xml": "wordprocessingml.people+xml"})
        rels += [("rId6", "footnotes", "footnotes.xml", ""), ("rId7", "comments", "comments.xml", ""),
                 ("rId8", MS_REL + "people", "people.xml", "")]
    if link:
        rels.append(("rId9", "hyperlink", link, ' TargetMode="External"'))
    parts["word/_rels/document.xml.rels"] = relationships(*rels)
    return make_package(parts, types, "word/document.xml")


def same_but_cleared_authors(restored: dict, original: dict) -> bool:
    """Restoration brings back every value; author fields cleared on protection stay empty."""
    cleared = {path for path, text in restored.items() if text == "" and original.get(path)}
    return restored.keys() <= original.keys() and all(
        restored[path] == original[path] for path in restored if path not in cleared) and len(cleared) <= 8


def paragraph(text):
    return f'<w:p><w:r><w:t xml:space="preserve">{text}</w:t></w:r></w:p>'


def scanned(ir):
    return {element.segment.text for element in ir.elements}


# PG-QA-01 · structural Office values are not document text ---------------------------------------

@pytest.mark.parametrize(("element", "attribute", "value"), [
    ("font", "script", "Beng"), ("font", "typeface", "Vrinda"), ("font", "typeface", "Plantagenet Cherokee"),
    ("latin", "typeface", "+mn-lt"), ("ln", "cmpd", "sng"), ("schemeClr", "val", "bg1"),
    ("lang", "val", "ru-RU"), ("color", "val", "4472C4"), ("panose1", "val", "02020603050405020304"),
    ("lsdException", "name", "Grid Table 4 Accent 5"), ("name", "val", "Верхний колонтитул Знак"),
    ("pStyle", "val", "Heading1"), ("theme", "name", "Тема Office"), ("compatSetting", "uri",
                                                                       "http://schemas.microsoft.com/office/word"),
    ("lvlText", "val", "%1."), ("cellStyle", "name", "Обычный"), ("tableStyleInfo", "name", "TableStyleMedium2"),
])
def test_closed_office_values_are_structural(element, attribute, value):
    assert vocabulary.structural(element, attribute, value)


@pytest.mark.parametrize(("element", "attribute", "value"), [
    ("font", "typeface", "Айгерим Сапарова"), ("name", "val", "Стиль Ерлана Жаксыбекова"),
    ("pStyle", "val", "Saparova"), ("font", "script", "John"), ("anchor", "val", "850101300015"),
    ("name", "val", "john smith"), ("font", "name", "johnSmith"), ("theme", "name", "abcdef"),
    ("tblCaption", "val", "1234567890"), ("custom", "note", "john smith"),
    ("tooltip", "val", "aigerim@example.kz"), ("theme", "name", "Тема ТОО «Алтын Жол»"),
])
def test_text_in_office_markup_is_still_scanned(element, attribute, value):
    # A name typed as a font, a style or a theme, and a twelve-digit number, stay scanned values.
    assert not vocabulary.structural(element, attribute, value)


def test_word_theme_styles_and_settings_are_complete_and_not_findings():
    ir = local(word_document(paragraph("Менеджер: Айгерим Сапарова")), "docx")
    assert ir.complete, ir.coverage.unsupported
    texts = scanned(ir)
    for structural in ("Beng", "Vrinda", "Plantagenet Cherokee", "Microsoft Uighur", "sng", "Calibri Light",
                       "Grid Table 4 Accent 5", "Тема Office", "Cambria Math", "Times New Roman", "%1."):
        assert structural not in texts
    # The comment's author and date, the person's account and the footnote text are read.
    assert {"Fictional Reviewer", "2026-12-14T10:00:00Z", " Тел. для сверки +7 701 555 01 19"} <= texts


def test_custom_style_and_unknown_font_with_a_name_are_found_and_written(workspace):
    custom = ('<w:style w:type="paragraph" w:customStyle="1" w:styleId="Erlan"><w:name w:val="Ерлан Жаксыбеков"/>'
              '<w:rPr><w:rFonts w:ascii="Айгерим Сапарова Sans"/></w:rPr></w:style>')
    blob = word_document(paragraph("Ответственный: Ерлан Жаксыбеков"), styles_extra=custom)
    ir = local(blob, "docx")
    assert {"Ерлан Жаксыбеков", "Айгерим Сапарова Sans"} <= scanned(ir)
    session = workspace.analyze("letter.docx", blob)
    assert session.complete
    output = workspace.protect(session.session_id)
    assert output.name.endswith(".docx")
    with zipfile.ZipFile(io.BytesIO(output.content)) as archive:
        styles = archive.read("word/styles.xml").decode()
    assert "Жаксыбеков" not in styles and "[ИМЯ-" in styles
    restored = workspace.restore(output.name, output.content).content
    assert same_but_cleared_authors(values(workspace, restored, "letter.docx"), values(workspace, blob, "letter.docx"))


# PG-QA-03, PG-QA-21 · ordinary Word documents are complete and keep their format ---------------

def test_word_document_with_notes_comments_and_markers_is_protected_and_restored(workspace):
    body = ('<w:p w14:paraId="5462827D" w14:textId="77777777"><w:proofErr w:type="spellStart"/><w:bookmarkStart '
            'w:id="0" w:name="_GoBack"/><w:commentRangeStart w:id="0"/><w:r><w:lastRenderedPageBreak/>'
            '<w:t xml:space="preserve">Договор подписала Айгерим Сапарова</w:t></w:r><w:commentRangeEnd w:id="0"/>'
            '<w:r><w:commentReference w:id="0"/></w:r><w:r><w:footnoteReference w:id="1"/></w:r>'
            '<w:bookmarkEnd w:id="0"/><w:proofErr w:type="spellEnd"/></w:p>'
            '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> PAGE </w:instrText>'
            '</w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>1</w:t></w:r><w:r>'
            '<w:fldChar w:fldCharType="end"/></w:r></w:p>')
    blob = word_document(body)
    session = workspace.analyze("contract.docx", blob)
    assert session.complete and not session.issues
    output = workspace.protect(session.session_id)
    assert output.name.endswith(".docx") and output.record_id
    with zipfile.ZipFile(io.BytesIO(output.content)) as archive:
        joined = "".join(archive.read(name).decode("utf-8") for name in archive.namelist())
    for secret in ("Айгерим Сапарова", "+7 701 555 01 19", "aigerim@example.kz", "Fictional Reviewer"):
        assert secret not in joined
    assert "<w:proofErr" in joined and "<w:footnoteRef/>" in joined and "<w:commentReference" in joined
    restored = values(workspace, workspace.restore(output.name, output.content).content, "contract.docx")
    assert same_but_cleared_authors(restored, values(workspace, blob, "contract.docx"))


def test_word_spelling_marks_no_longer_break_the_worker_contract():
    # 1.19.0 wrote the inventory kind "word_marker", which decode_ir refused (RESPONSE_INVALID).
    ir = local(word_document('<w:p><w:proofErr w:type="spellStart"/><w:r><w:t>Тест</w:t></w:r>'
                             '<w:proofErr w:type="spellEnd"/></w:p>', settings=False, notes=False), "docx")
    assert ir.complete and "Тест" in scanned(ir)


def test_word_hyperlink_text_and_address_are_protected_together(workspace):
    body = ('<w:p><w:r><w:t xml:space="preserve">Пишите: </w:t></w:r><w:hyperlink r:id="rId9" w:history="1">'
            '<w:r><w:rPr><w:rStyle w:val="Hyperlink"/></w:rPr><w:t>erlan.zh@altynzhol.kz</w:t></w:r></w:hyperlink></w:p>')
    blob = word_document(body, notes=False, link="mailto:erlan.zh@altynzhol.kz")
    session = workspace.analyze("letter.docx", blob)
    assert session.complete
    output = workspace.protect(session.session_id)
    with zipfile.ZipFile(io.BytesIO(output.content)) as archive:
        joined = "".join(archive.read(name).decode("utf-8") for name in archive.namelist())
    assert "erlan.zh@altynzhol.kz" not in joined and 'Target="mailto:[ПОЧТА-1' in joined
    restored = workspace.restore(output.name, output.content).content
    assert same_but_cleared_authors(values(workspace, restored, "letter.docx"), values(workspace, blob, "letter.docx"))


def test_external_relationships_other_than_word_links_stay_partial():
    blob = word_document(paragraph("Текст"), notes=False, link=None)
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        parts = {name: archive.read(name) for name in archive.namelist()}
    parts["word/_rels/document.xml.rels"] = parts["word/_rels/document.xml.rels"].replace(
        b"</Relationships>", f'<Relationship Id="rId20" Type="{R}/image" Target="https://example.test/p.png" '
                             f'TargetMode="External"/></Relationships>'.encode())
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for name, data in parts.items():
            archive.writestr(name, data)
    ir = local(stream.getvalue(), "docx")
    assert {issue for _, issue in ir.coverage.unsupported} == {Issue.OFFICE_EXTERNAL_RELATIONSHIP}


# PG-QA-02 · a deck saved by PowerPoint is protected without keeping font names --------------------

def test_powerpoint_fonts_and_scripts_need_no_review(workspace):
    fonts = "".join(f'<a:font script="{script}" typeface="{face}"/>' for script, face in _OFFICE_SCRIPTS)
    slide = (f'<p:sp><p:nvSpPr><p:cNvPr id="9" name="Text 9"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr><p:spPr/><p:txBody>'
             f'<a:bodyPr/><a:lstStyle><a:lvl1pPr><a:defRPr><a:latin typeface="+mn-lt"/><a:cs typeface="Vrinda"/>'
             f'</a:defRPr></a:lvl1pPr></a:lstStyle><a:p><a:r><a:rPr lang="ru-RU"><a:latin typeface="Calibri"/>'
             f'<a:ea typeface="Microsoft Uighur"/></a:rPr><a:t>Plan</a:t></a:r></a:p></p:txBody></p:sp>')
    blob = make_pptx(slide=slide)
    session = workspace.analyze("deck.pptx", blob)
    assert session.complete
    found = {item.value for item in session.items.values()}
    assert not found & {"Vrinda", "Microsoft Uighur", "Calibri", "Beng"}
    assert workspace.protect(session.session_id).name.endswith(".pptx")
    assert fonts  # the same names inside a theme are covered by test_closed_office_values_are_structural


# PG-QA-04, PG-QA-11 · Excel notes, printer settings and formulas without stored results -----------

def excel_with_note_and_printer():
    main, sheet = "xl/workbook.xml", "xl/worksheets/sheet1.xml"
    vml = ('<xml xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office" '
           'xmlns:x="urn:schemas-microsoft-com:office:excel"><o:shapelayout v:ext="edit"><o:idmap v:ext="edit" '
           'data="1"/></o:shapelayout><v:shapetype id="_x0000_t202" coordsize="21600,21600" o:spt="202" '
           'path="m,l,21600r21600,l21600,xe"><v:stroke joinstyle="miter"/></v:shapetype><v:shape id="_x0000_s1025" '
           'type="#_x0000_t202" style="position:absolute;margin-left:57pt;visibility:hidden" fillcolor="infoBackground [80]">'
           '<v:textbox style="mso-direction-alt:auto"><div style="text-align:left"></div></v:textbox>'
           '<x:ClientData ObjectType="Note"><x:MoveWithCells/><x:Anchor>0, 76, 0, 11, 1, 6, 4, 15</x:Anchor>'
           '<x:AutoFill>False</x:AutoFill><x:Row>1</x:Row><x:Column>0</x:Column></x:ClientData></v:shape></xml>')
    parts = {
        main: f'<workbook xmlns="{S}" xmlns:r="{R}"><sheets><sheet name="Сотрудники" sheetId="1" r:id="rId1"/></sheets>'
              '</workbook>',
        "xl/_rels/workbook.xml.rels": relationships(("rId1", "worksheet", "worksheets/sheet1.xml", "")),
        sheet: f'<worksheet xmlns="{S}" xmlns:r="{R}"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>ФИО</t></is>'
               '</c><c r="B1"><v>1000</v></c></row><row r="2"><c r="A2" t="inlineStr"><is><t>Айгерим Сапарова</t></is>'
               '</c><c r="B2"><f>SUM(B1:B1)</f><v></v></c></row></sheetData><pageMargins left="0.7" right="0.7" '
               'top="0.75" bottom="0.75" header="0.3" footer="0.3"/><pageSetup paperSize="9" orientation="portrait" '
               'r:id="rId1"/><headerFooter><oddHeader>&amp;CКадры · Ерлан Жаксыбеков</oddHeader></headerFooter>'
               '<legacyDrawing r:id="rId2"/></worksheet>',
        "xl/worksheets/_rels/sheet1.xml.rels": relationships(
            ("rId1", "printerSettings", "../printerSettings/printerSettings1.bin", ""),
            ("rId2", "vmlDrawing", "../drawings/vmlDrawing1.vml", ""),
            ("rId3", "comments", "../comments1.xml", "")),
        "xl/printerSettings/printerSettings1.bin": "\\\\SRV-ACC\\HP LaserJet 3rd floor",
        "xl/drawings/vmlDrawing1.vml": vml,
        "xl/comments1.xml": f'<comments xmlns="{S}"><authors><author>Fictional Author</author></authors><commentList>'
                            '<comment ref="A2" authorId="0"><text><t>Телефон +7 701 555 01 19</t></text></comment>'
                            '</commentList></comments>',
    }
    types = {main: "spreadsheetml.sheet.main+xml", sheet: "spreadsheetml.worksheet+xml",
             "xl/printerSettings/printerSettings1.bin": "spreadsheetml.printerSettings",
             "xl/drawings/vmlDrawing1.vml": "vmlDrawing", "xl/comments1.xml": "spreadsheetml.comments+xml"}
    return make_package(parts, types, main)


def test_excel_note_drawing_and_printer_settings_keep_the_original_format(workspace):
    blob = excel_with_note_and_printer()
    session = workspace.analyze("staff.xlsx", blob)
    assert session.complete and not session.issues
    output = workspace.protect(session.session_id)
    assert output.name.endswith(".xlsx")
    with zipfile.ZipFile(io.BytesIO(output.content)) as archive:
        names = set(archive.namelist())
        sheet = archive.read("xl/worksheets/sheet1.xml").decode()
        joined = "".join(archive.read(name).decode("utf-8", "replace") for name in names)
    # Printer data is never released; the page setup keeps its values without the reference.
    assert "xl/printerSettings/printerSettings1.bin" not in names and "SRV-ACC" not in joined
    assert '<pageSetup paperSize="9" orientation="portrait"/>' in sheet and "xl/drawings/vmlDrawing1.vml" in names
    for secret in ("Айгерим Сапарова", "Ерлан Жаксыбеков", "+7 701 555 01 19", "Fictional Author"):
        assert secret not in joined
    restored = values(workspace, workspace.restore(output.name, output.content).content, "staff.xlsx")
    assert "Айгерим Сапарова" in restored.values() and "Телефон +7 701 555 01 19" in restored.values()


def test_formula_without_stored_result_is_verified():
    ir = local(excel_with_note_and_printer(), "xlsx")
    formula = elements_by_path(ir)[("workbook", "sheet.1", "row.2", "cell.2")]
    assert formula.segment.text == "SUM(B1:B1)" and not ir.coverage.unsupported


# PG-QA-05 · digitally generated PDFs -------------------------------------------------------------

def test_word_pagination_artifacts_and_reportlab_objects_are_complete(workspace):
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((72, 80), "Contact: contact@example.test")
        page.draw_rect(pymupdf.Rect(60, 90, 300, 91), color=(0, 0, 0), fill=(0, 0, 0))
        document.set_metadata({"author": "Fictional Author"})
        document.xref_set_key(page.xref, "Trans", "<< >>")
        content = page.get_contents()[0]
        stream = document.xref_stream(content)
        document.update_stream(content, b"/Artifact <</Attached [/Top]/Type/Pagination/Subtype/Header>> BDC\n"
                               + stream + b"\nEMC")
        info = document.xref_get_key(-1, "Info")[1]
        document.xref_set_key(int(info.split()[0]), "Trapped", "/False")
        blob = document.tobytes()
    session = workspace.analyze("letter.pdf", blob)
    assert session.complete, session.issues
    output = workspace.protect(session.session_id)
    assert output.name.endswith(".pdf")
    text = "".join(pymupdf.open(stream=output.content)[0].get_text().split())
    assert "contact@example.test" not in text and b"Fictional Author" not in output.content


def test_pdf_text_alternatives_in_marked_content_stay_unsupported():
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((72, 80), "Text")
        content = page.get_contents()[0]
        document.update_stream(content, b"/Span <</ActualText (Hidden value)>> BDC\n"
                               + document.xref_stream(content) + b"\nEMC")
        blob = document.tobytes()
    ir = local(blob, "pdf")
    assert Issue.PDF_FEATURE_UNSUPPORTED in {issue for _, issue in ir.coverage.unsupported}


# PG-QA-06 · labels never resolve against another record ------------------------------------------

def test_labels_of_another_document_are_refused(workspace):
    first = workspace.protect(workspace.analyze_text("Ответственный: Айгерим Сапарова, тел. +7 701 555 01 19").session_id)
    second = workspace.protect(workspace.analyze_text("Ответственный: Мария Ковалёва, тел. +7 702 555 02 29").session_id)
    text = first.content.decode()
    assert len(marker(text)) == 17
    assert marker(text) != marker(second.content.decode())
    with pytest.raises(ProtectionError) as refused:
        workspace.restore_text(text, second.record_id)
    assert refused.value.code == "RESTORE_RECORD_MISMATCH"
    # Without a choice, the labels' marker names their record.
    restored, count = workspace.restore_text(text)
    assert "Айгерим Сапарова" in restored and "Мария" not in restored and count == 2
    # A file edited after protection is still matched by its labels, never by a wrong record.
    edited = (text + "\nДобавлено после защиты.").encode()
    assert workspace.restore("Текст (защищено).txt", edited).record_id == first.record_id
    with pytest.raises(ProtectionError) as wrong:
        workspace.restore("Текст (защищено).txt", edited, record_id=second.record_id)
    assert wrong.value.code == "RESTORE_RECORD_MISMATCH"


def test_unmarked_labels_restore_only_after_confirmation(workspace):
    output = workspace.protect(workspace.analyze_text("Звоните +7 701 555 01 19").session_id)
    plain = unmarked(output.content.decode())
    with pytest.raises(ProtectionError) as unverified:
        workspace.restore_text(plain, output.record_id)
    assert unverified.value.code == "RESTORE_RECORD_UNVERIFIED"
    with pytest.raises(ProtectionError) as required:
        workspace.restore_text(plain)
    assert required.value.code == "RESTORE_RECORD_REQUIRED"
    restored, count = workspace.restore_text(plain, output.record_id, confirmed=True)
    assert restored == "Звоните +7 701 555 01 19" and count == 1


def test_forged_and_foreign_labels_are_not_reported_as_restored(workspace):
    output = workspace.protect(workspace.analyze_text("Почта aigerim@example.kz").session_id)
    mark = marker(output.content.decode())
    with pytest.raises(ProtectionError) as forged:
        workspace.restore_text(f"[ИМЯ-7{mark}] и [ПОЧТА-9{mark}]", output.record_id)
    assert forged.value.code == "RESTORE_RECORD_MISMATCH"
    mixed, count = workspace.restore_text(f"[ПОЧТА-1{mark}] и [ИМЯ-1#ffff]", output.record_id)
    assert mixed == "aigerim@example.kz и [ИМЯ-1#ffff]" and count == 1


def test_window_restore_text_reports_labels_left_and_binds_records(server, workspace):
    base, state = server
    output = workspace.protect(workspace.analyze_text("Почта aigerim@example.kz").session_id)
    text = output.content.decode() + " [ИМЯ-4#0000]"
    status, _, body = call(base, "POST", "/api/restore-text", json.dumps({"text": text}).encode(), state.token)
    answer = json.loads(body)
    assert status == 200 and answer["count"] == 1 and answer["left"] == 1
    status, _, body = call(base, "POST", "/api/restore-text",
                           json.dumps({"text": unmarked(text), "record": output.record_id}).encode(), state.token)
    assert status == 400 and json.loads(body)["error"]["code"] == "RESTORE_RECORD_UNVERIFIED"
    status, _, body = call(base, "POST", "/api/restore-text", json.dumps(
        {"text": unmarked(text), "record": output.record_id, "confirm": True}).encode(), state.token)
    assert status == 200 and json.loads(body)["count"] == 1
    status, _, body = call(base, "POST", "/api/restore-text", json.dumps(
        {"text": text, "confirm": "yes"}).encode(), state.token)
    assert status == 400


# PG-QA-07, PG-QA-08, PG-QA-09, PG-QA-10 · deterministic recognition ------------------------------

@pytest.fixture(scope="module")
def detector():
    return Detector()


def findings(detector, text):
    return [(finding.entity_type, text[finding.start:finding.end])
            for finding in detector.detect(Segment("qa", text))]


@pytest.mark.parametrize(("text", "expected"), [
    ("Общая стоимость поставки составляет 12 450 000 KZT.", ("COMMERCIAL_AMOUNT", "12 450 000 KZT")),
    ("Brightwater Consulting Ltd will invoice $12,500 by 31 December 2026.", ("COMMERCIAL_AMOUNT", "$12,500")),
    ("Damages claimed: $1,250,000.", ("COMMERCIAL_AMOUNT", "$1,250,000")),
    ("Шарт құны 3 000 000 теңге.", ("COMMERCIAL_AMOUNT", "3 000 000 теңге")),
    ("Consulting Ltd — $12,500", ("COMMERCIAL_AMOUNT", "$12,500")),
    ("12 450 000 KZT", ("COMMERCIAL_AMOUNT", "12 450 000 KZT")),
    ("Телефон Соколова +44 20 7946 0958", ("PERSON", "Соколова")),
    ("ИИН Армана 850305400010", ("PERSON", "Армана")),
    ("Оплата до 31.12.2026 500 000 KZT.", ("COMMERCIAL_AMOUNT", "500 000 KZT")),
    ("Ms. Carter may be reached at (302) 555-0147.", ("PHONE_NUMBER", "(302) 555-0147")),
    ("Телефон: +7 7О1 234 56 78", ("PHONE_NUMBER", "+7 7О1 234 56 78")),
    ("Служебная пометка: ИИН директора 850305400010", ("KZ_IIN", "850305400010")),
])
def test_qa_values_are_found(detector, text, expected):
    assert expected in findings(detector, text)


@pytest.mark.parametrize("text", [
    "Купили 5 кг яблок за 1500 тенге в магазине.",
    "Оплата до 31.12.2026 500 000 KZT.",  # the date is not part of the sum
    "Отчёт о работе отдела за IV квартал 2026 года",
    "Шрифт Times New Roman, кегль 12.",
    "Москва (495) 123-4567",  # not a valid North American number
    "Счёт KZ86125KZT5004100100",  # a currency code inside an IBAN is not a sum
])
def test_qa_negative_controls(detector, text):
    found = findings(detector, text)
    assert ("COMMERCIAL_AMOUNT", "31.12.2026 500 000 KZT") not in found
    assert all(entity not in {"ADDRESS", "ORGANIZATION"} or "квартал" not in value for entity, value in found)
    if "яблок" in text or "Times" in text or "квартал" in text:
        assert found == []
    if "(495)" in text:
        assert not any(entity == "PHONE_NUMBER" for entity, _ in found)
    if "IBAN" in text or "KZ86" in text:
        assert [entity for entity, _ in found] == ["IBAN_CODE"]


@pytest.mark.parametrize(("text", "expected", "absent"), [
    ("Поставщик: ТОО «Алтын Жол Сервис», БИН 150440000122, г. Алматы.",
     {("ORGANIZATION", "ТОО «Алтын Жол Сервис»"), ("KZ_BIN", "150440000122")}, "БИН 150440000122, г. Алматы"),
    ("Plaintiff Northwind, represented by Emily R. Carter of Carter & Hale LLP, alleges",
     {("PERSON", "Emily R. Carter"), ("ORGANIZATION", "Carter & Hale LLP")}, "Emily R. Carter of"),
    ("John Smith of Smith & Jones LLP appeared.", {("ORGANIZATION", "Smith & Jones LLP")}, "John Smith of"),
    ("Петров Сергей, ИИН 800101300076", {("KZ_IIN", "800101300076")}, "Петров Сергей, ИИН"),
])
def test_boundaries_and_categories(detector, text, expected, absent):
    found = findings(detector, text)
    assert expected <= set(found)
    assert not any(absent in value for _, value in found)


def test_identifier_words_and_currency_codes_are_never_names(detector):
    for text in ("ИИН", "Сотрудник СНИЛС не предоставил", "Оклад 1 500 000 KZT", "Шрифт Times New Roman"):
        assert not [item for item in findings(detector, text) if item[0] in {"PERSON", "ORGANIZATION"}]


def test_bank_field_heading_is_not_an_institution(detector):
    assert ("PERSON", "Офис") not in findings(detector, "Телефон Офис 123")
    result = findings(detector, "Банк Поставщика: Банк Евразия")
    assert ("ORGANIZATION", "Банк Поставщика") not in result
    assert ("ORGANIZATION", "Банк Евразия") in result


def test_table_headers_and_totals_are_not_names(workspace):
    blob = "Фамилия Имя;ИИН;Сотрудник\r\nАйгерим Сапарова;850305400010;Итого\r\nИтого;;\r\n".encode()
    session = workspace.analyze("staff.csv", blob)
    values_found = {(item.entity_type, item.value) for item in session.items.values()}
    assert ("PERSON", "Айгерим Сапарова") in values_found
    assert not {value for _, value in values_found} & {"Фамилия Имя", "ИИН", "Итого"}


# PG-QA-13, PG-QA-18 · batch report and skipped files ---------------------------------------------

def test_batch_lists_skipped_files_and_writes_a_readable_report(server, workspace):
    base, state = server
    state.settings["language"] = "ru"  # The default follows the Windows display language of the host.
    batch = json.loads(call(base, "POST", "/api/batch", json.dumps({"mode": "protect"}).encode(), state.token)[2])
    call(base, "POST", f"/api/batch/{batch['id']}/files", "Почта =aigerim@example.kz\n".encode(), state.token,
         {"X-File-Name": "note.txt", "X-Relative-Path": "folder/note.txt"})
    status, _, body = call(base, "POST", f"/api/batch/{batch['id']}/skipped", b"", state.token,
                           {"X-File-Name": "photo.png", "X-Relative-Path": "folder/photo.png", "X-Skip-Reason": "type"})
    assert status == 200
    items = {item["name"]: item for item in json.loads(body)["items"]}
    assert items["photo.png"]["status"] == "rejected" and items["photo.png"]["error"]["code"] == "IMAGE_UNSUPPORTED"
    assert call(base, "POST", f"/api/batch/{batch['id']}/skipped", b"", state.token,
                {"X-File-Name": "x.png", "X-Skip-Reason": "other"})[0] == 400
    call(base, "POST", f"/api/batch/{batch['id']}/start", b"", state.token)
    for _ in range(600):  # A slow host needs more than 400 immediate polls (hosted runner, 1.22.1).
        view = json.loads(call(base, "GET", f"/api/batch/{batch['id']}", token=state.token)[2])
        if view["state"] != "running":
            break
        time.sleep(0.05)
    assert view["state"] != "running"
    exported = json.loads(call(base, "POST", f"/api/batch/{batch['id']}/export", b"", state.token)[2])
    status, _, content = call(base, "GET", f"/api/downloads/{exported['download']}", token=state.token)
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        report = archive.read("PrivacyGuard-отчёт.csv").decode("utf-8-sig")
    rows = report.splitlines()
    assert all(part not in report for part in ("folder", "note.txt", "photo.png", "aigerim@example.kz"))
    assert any(row.startswith("PG-002;Не поддерживается;") for row in rows)
    note = next(row for row in rows if row.startswith("PG-001;Защищён;PG-001.txt;"))
    assert ";да;да;" in note and "почта: 1" in note and "EMAIL_ADDRESS" not in note
    assert ";'" not in report.replace(";'=", "")  # Only a cell starting like a formula is escaped.


# PG-QA-14, PG-QA-15, PG-QA-16 · plain texts in every language ------------------------------------

def test_errors_and_self_check_come_in_every_language(server):
    base, state = server
    status, _, body = call(base, "POST", "/api/restore-text", json.dumps({"text": "[ИМЯ-1]"}).encode(), state.token)
    error = json.loads(body)["error"]
    assert set(error["languages"]) == {"ru", "kk", "en"}
    assert error["languages"]["en"]["title"] == "Choose the document the labels came from"
    from privacyguard.doctor import localized_checks

    checks = localized_checks([{"name": "Политика организации", "ok": True, "detail": ("policy_builtin",), "fix": ""}])
    assert checks["en"][0] == {"name": "Organization policy", "ok": True, "fix": "",
                               "detail": "PrivacyGuard standard protection: no organization policy is set"}
    assert "built-in" not in json.dumps(checks, ensure_ascii=False)


def test_messages_name_the_actual_reason():
    from privacyguard.document_ir import MAX_ITEMS
    from privacyguard.messages import describe_issue, explain

    assert "без возврата" in explain("RESTORE_NOT_FOUND", "ru").detail
    assert "повреждён" in explain("FORMAT_INVALID", "ru").title
    assert f"{MAX_ITEMS:,}" in explain("RESOURCE_LIMIT", "en").detail
    assert all(f"{MAX_ITEMS:,}".replace(",", " ") in explain("RESOURCE_LIMIT", language).detail for language in ("ru", "kk"))
    assert "Excel" not in explain("OUTPUT_UNSUPPORTED", "en").detail.split(":")[0]
    assert "проверить" in describe_issue("FORMULA_UNVERIFIED", "ru")
    for code in ("RESTORE_RECORD_MISMATCH", "RESTORE_RECORD_UNVERIFIED", "RESTORE_RECORD_REQUIRED"):
        assert all(explain(code, language).title for language in ("ru", "kk", "en"))


# PG-QA-17 · uninstalling one copy keeps the isolated environment of another ----------------------

def test_uninstall_keeps_the_shared_isolated_environment_while_another_copy_exists():
    root = Path(__file__).parents[1] / "installer"
    uninstall = (root / "uninstall.ps1").read_text(encoding="utf-8-sig")
    lifecycle = (root / "lifecycle.ps1").read_text(encoding="utf-8-sig")
    guard = uninstall.index("if (-not (Test-OtherRuntime $InstallDir))")
    assert guard < uninstall.index("DeleteAppContainerProfile")
    assert "function Test-OtherRuntime" in lifecycle and "GetFolderPath('LocalApplicationData')" in lifecycle

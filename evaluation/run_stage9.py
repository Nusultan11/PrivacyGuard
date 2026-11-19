"""Exact-span acceptance over a frozen multilingual corpus and real parser IPC."""

import argparse
import csv
import json
import platform
import re
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from importlib.metadata import version
from io import StringIO
from math import sqrt
from pathlib import Path
from xml.sax.saxutils import escape

import pymupdf

from privacyguard.detection import DetectionError, Detector
from privacyguard.document_ir import DocumentFormat, IngestionError
from privacyguard.ingestion import ParserSandbox, ingest_document
from privacyguard.segments import Segment

from run_stage8 import R, S, W, package, relationships


CORPUS = Path(__file__).with_name("stage9-corpus.tsv")
CORPUS_SHA256 = "956abb1d60dc6a4a0ba4ed4c1e3f85db14e00e480f418f5749c645066c683ee1"
LANGUAGES = ("kk", "ru", "en", "mixed")
FORMAL = {"EMAIL_ADDRESS", "PHONE_NUMBER", "IBAN_CODE", "KZ_IIN", "KZ_BIN", "DOCUMENT_NUMBER"}
SPAN = re.compile(r"\[\[([A-Z_]+)\|([^\[\]]+)\]\]")
PDF_PRODUCER = "PrivacyGuard acceptance fixture"


@dataclass(frozen=True)
class Case:
    id: str
    text: str
    gold: tuple[tuple[str, int, int], ...]


def corpus() -> dict[str, list[Case]]:
    data = CORPUS.read_bytes()
    # Git checkouts can normalize line endings. The manifest hashes UTF-8 with LF.
    data = data.replace(b"\r\n", b"\n")
    if sha256(data).hexdigest() != CORPUS_SHA256:
        raise ValueError("Frozen corpus checksum differs")
    cases = {language: [] for language in LANGUAGES}
    for line in data.decode("utf-8").splitlines():
        if line.startswith("#"):
            continue
        ident, language, marked = line.split("\t")
        text, gold, cursor = "", [], 0
        for match in SPAN.finditer(marked):
            text += marked[cursor:match.start()]
            category, value = match.groups()
            gold.append((category, len(text), len(text) + len(value)))
            text += value
            cursor = match.end()
        text += marked[cursor:]
        cases[language].append(Case(ident, text, tuple(gold)))
    return cases


def render(kind, cases, font):
    if kind is DocumentFormat.PDF:
        with pymupdf.open() as pdf:
            pdf.set_metadata({"producer": PDF_PRODUCER})
            for case in cases:
                page = pdf.new_page(width=800)
                page.insert_text((48, 72), case.text, fontsize=10, fontname="fixture", fontfile=str(font))
            # Author a ToUnicode map for the actual code points in this fixture.
            # PyMuPDF otherwise maps shared glyphs to an arbitrary spelling,
            # including space/NBSP and ASCII semicolon/Greek question mark.
            face = pymupdf.Font(fontfile=str(font))
            characters = sorted({character for case in cases for character in case.text})
            glyphs = [face.has_glyph(ord(character)) for character in characters]
            if 0 in glyphs or len(set(glyphs)) != len(characters) or len(glyphs) > 100:
                raise ValueError("PDF fixture requires unique glyphs for its code points")
            lines = "\n".join(f"<{glyph:04X}> <{character.encode('utf-16-be').hex().upper()}>"
                              for glyph, character in zip(glyphs, characters, strict=True))
            font_xref = pdf[0].get_fonts()[0][0]
            cmap_xref = int(pdf.xref_get_key(font_xref, "ToUnicode")[1].split()[0])
            cmap = (
                "/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n"
                "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
                "/CMapName /FixtureUnicode def\n/CMapType 2 def\n"
                "1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n"
                f"{len(glyphs)} beginbfchar\n{lines}\nendbfchar\n"
                "endcmap\nCMapName currentdict /CMap defineresource pop\nend\nend\n"
            )
            pdf.update_stream(cmap_xref, cmap.encode("ascii"))
            return pdf.tobytes(no_new_id=True, deflate=True)
    if kind is DocumentFormat.CSV:
        stream = StringIO()
        writer = csv.writer(stream, quoting=csv.QUOTE_ALL, lineterminator="\n")
        writer.writerows((case.text,) for case in cases)
        return stream.getvalue().encode("utf-8")
    if kind is DocumentFormat.DOCX:
        name = "word/document.xml"
        paragraphs = "".join(f"<w:p><w:r><w:t>{escape(case.text)}</w:t></w:r></w:p>" for case in cases)
        return package({name: f'<w:document xmlns:w="{W}"><w:body>{paragraphs}</w:body></w:document>'},
                       {name: "wordprocessingml.document.main+xml"}, name)
    name, sheet = "xl/workbook.xml", "xl/worksheets/sheet1.xml"
    rows = "".join(f'<row r="{i}"><c r="A{i}" t="inlineStr"><is><t>{escape(case.text)}</t></is></c></row>'
                   for i, case in enumerate(cases, 1))
    return package({
        name: f'<workbook xmlns="{S}" xmlns:r="{R}"><sheets>'
              '<sheet name="Fixture" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": relationships(("rId1", "worksheet", "worksheets/sheet1.xml", "")),
        sheet: f'<worksheet xmlns="{S}"><sheetData>{rows}</sheetData></worksheet>',
    }, {name: "spreadsheetml.sheet.main+xml", sheet: "spreadsheetml.worksheet+xml"}, name)


def expected_origin(kind, index):
    return {
        DocumentFormat.PDF: (f"page.{index}", "block.1"),
        DocumentFormat.CSV: ("table", f"row.{index}", "cell.1"),
        DocumentFormat.DOCX: ("part.4", "body", f"item.{index}", "paragraph"),
        DocumentFormat.XLSX: ("workbook", "sheet.1", f"row.{index}", "cell.1"),
    }[kind]


def expected_metadata(kind, case_count):
    if kind is DocumentFormat.PDF:
        return {
            ("object.1", "producer"): f"MuPDF {pymupdf.mupdf_version}",
            ("object.3", "metadata.1"): PDF_PRODUCER,
        }
    if kind is DocumentFormat.CSV:
        return {}
    parts = ["[Content_Types].xml", "_rels/.rels", "docProps/core.xml"]
    metadata = {("part.3", "metadata.2"): "Fictional author"}
    if kind is DocumentFormat.DOCX:
        parts.append("word/document.xml")
    else:
        sheet = ("workbook", "sheet.1")
        parts.extend(("xl/workbook.xml", "xl/_rels/workbook.xml.rels", "xl/worksheets/sheet1.xml"))
        metadata.update({
            (*sheet, "name"): "Fixture",
            (*sheet, "part_name"): "xl/worksheets/sheet1.xml",
            (*sheet, "visibility"): "visible",
        })
        metadata.update({(*sheet, f"row.{i}", "visibility"): "visible" for i in range(1, case_count + 1)})
    metadata.update({(f"part.{index}", "part_name"): name for index, name in enumerate(parts, 1)})
    return metadata


def scan(detector, segment, language):
    return {(item.entity_type, item.start, item.end) for item in detector.detect(segment, language=language)}


def evaluate_document(kind, language, cases, detector, sandbox, font):
    blob = render(kind, cases, font)
    outcomes, failures = Counter(), Counter()
    extracted, extras = 0, 0
    options = {"encoding": "utf-8", "delimiter": ","} if kind is DocumentFormat.CSV else {}
    try:
        document = ingest_document(blob, kind, sandbox=sandbox, **options)
    except IngestionError as error:
        issues, elements = [str(error.code)], {}
    else:
        issues = sorted({str(issue) for _, issue in document.coverage.unsupported})
        if not document.complete and not issues:
            issues = ["COVERAGE_INCOMPLETE"]
        elements = {item.locator.path: item.segment for item in document.elements}
    for index, case in enumerate(cases, 1):
        segment = elements.pop(expected_origin(kind, index), None)
        expected, predicted = set(case.gold), set()
        if segment is None:
            failures["SEGMENT_MISSING"] += 1
        elif segment.text != case.text:
            failures["TEXT_MISMATCH"] += 1
        else:
            extracted += 1
            try:
                predicted = scan(detector, segment, language)
            except DetectionError as error:
                failures[error.code] += 1
        for name, items in (("tp", expected & predicted), ("fp", predicted - expected), ("fn", expected - predicted)):
            outcomes.update((category, name) for category, _, _ in items)
    metadata = expected_metadata(kind, len(cases))
    for path, segment in elements.items():
        expected = metadata.pop(path, None)
        if expected is None:
            extras += 1
        elif expected != segment.text:
            failures["METADATA_MISMATCH"] += 1
        try:
            outcomes.update((category, "fp") for category, _, _ in scan(detector, segment, language))
        except DetectionError as error:
            failures[error.code] += 1
    if metadata:
        failures["METADATA_MISSING"] += len(metadata)
    return outcomes, {
        "format": kind, "language": language, "bytes": len(blob), "sha256": sha256(blob).hexdigest(),
        "segments": len(cases), "exact_text_and_path": extracted, "extra_segments": extras,
        "negative_segments": sum(not case.gold for case in cases), "issues": issues, "failures": failures,
    }


def wilson(hits, total):
    if not total:
        return None
    z = 1.95996398454
    share = hits / total
    denominator = 1 + z * z / total
    center = (share + z * z / (2 * total)) / denominator
    half = z * sqrt(share * (1 - share) / total + z * z / (4 * total * total)) / denominator
    return [max(0, center - half), min(1, center + half)]


def metrics(counts, categories):
    tp, fp, fn = (sum(counts[category, key] for category in categories) for key in ("tp", "fp", "fn"))
    return {
        "tp": tp, "fp": fp, "fn": fn, "support": tp + fn,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
        "f1": 2 * tp / (2 * tp + fp + fn) if tp + fp + fn else None,
        "precision_wilson_95": wilson(tp, tp + fp), "recall_wilson_95": wilson(tp, tp + fn),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parser-image", required=True)
    parser.add_argument("--pdf-font", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cases = corpus()
    detector, sandbox = Detector(), ParserSandbox(args.parser_image)
    documents, results, text_control = [], {}, {}
    categories = {category for group in cases.values() for case in group for category, _, _ in case.gold}
    for language, group in cases.items():
        text_control[language] = Counter()
        for case in group:
            expected = set(case.gold)
            predicted = scan(detector, Segment(case.id, case.text), language)
            for name, items in (("tp", expected & predicted), ("fp", predicted - expected),
                                ("fn", expected - predicted)):
                text_control[language].update((category, name) for category, _, _ in items)
        for kind in DocumentFormat:
            counts, document = evaluate_document(kind, language, group, detector, sandbox, args.pdf_font)
            results[kind, language] = counts
            documents.append(document)
    # Identical semantic cases across formats are correlated. Report every
    # format and use one copy per case for the text-control Wilson intervals.
    scores = {}
    for kind in ("text_control", *DocumentFormat):
        by_language = text_control if kind == "text_control" else {
            language: results[kind, language] for language in LANGUAGES
        }
        scores[kind] = {}
        for language, counts in (*by_language.items(), ("all", sum(by_language.values(), Counter()))):
            labels = sorted(categories | {key[0] for key in counts})
            breakdown = {label: metrics(counts, [label]) for label in labels}
            macro = {}
            for key in ("precision", "recall", "f1"):
                defined = [item[key] for item in breakdown.values() if item[key] is not None]
                macro[key] = sum(defined) / len(defined) if defined else None
            scores[kind][language] = {
                "micro": metrics(counts, labels), "macro": macro,
                "formal": metrics(counts, FORMAL), "categories": breakdown,
            }
    report = {
        "corpus_sha256": CORPUS_SHA256, "pdf_font_sha256": sha256(args.pdf_font.read_bytes()).hexdigest(),
        "parser_image": args.parser_image, "python": platform.python_version(), "platform": platform.platform(),
        "dependencies": {name: version(name) for name in ("presidio-analyzer", "PyMuPDF", "regex", "phonenumbers")},
        "cases_by_language": {language: len(group) for language, group in cases.items()},
        "documents": documents, "scores": scores,
    }
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return int(any(item["failures"] or item["issues"] or item["extra_segments"] for item in documents))


if __name__ == "__main__":
    raise SystemExit(main())

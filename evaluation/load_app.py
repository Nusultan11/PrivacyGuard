"""Application load measurement (synthetic fixtures: time and resources only, never quality evidence).

Runs Workspace.analyze -> preview (first page) -> protect(reversible) -> restore on one generated
document in the configured isolated worker and prints one JSON line.

    $env:PRIVACYGUARD_RUNTIME = "<install dir>\\runtime"
    .\\.venv\\Scripts\\python.exe evaluation\\load_app.py [--rows 28000] [--kazakh | --prose] [--jobs N]

Default fixture: a CSV of 28,000 rows x 4 columns. `--kazakh` writes the surnames with a Kazakh
letter, so the name model reads every name cell. `--prose` writes a TXT of mixed-length paragraphs
(1-20 sentences, Kazakh, Russian, English and mixed, every tenth paragraph repeated), so the model
reads long and short segments together. `--xlsx` writes the same rows as an Excel workbook (shared
strings; `--formulas` adds two formula cells per row with stored results), `--pptx` writes N slides
(title, body, table, notes), `--pdf` writes N pages with a ruled table (protected irreversibly, not
restored). `--jobs N` analyzes N copies at once, as the window's two
job threads do, and checks decision parity before reporting the first copy's round trip.
`--candidate DIR` replaces the packaged name model by an ONNX model directory
(`evaluation/onnx_ner.py`) or a spaCy pipeline directory for this process only (QR-07
criterion 4); `--sync` turns the ONNX background prefetch off.
"""

import argparse
import hashlib
import json
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

_KK = (
    "Кеше Астана қаласында өткен жиналысқа {a} қатысты.",
    "{a} «{o}» компаниясының директоры болып тағайындалды.",
    "Келісімшарт бойынша төлем мерзімі отыз күн деп белгіленді.",
    "Бұл құжатты {a} мен {b} бірлесіп дайындады.",
    "Есеп айына бір рет бухгалтерияға тапсырылады.",
    "Жоба туралы толық ақпаратты {o} өкілдері береді.",
)
_RU = (
    "Договор подписал генеральный директор {a}.",
    "Отчёт направлен в адрес {o} для согласования.",
    "Срок оплаты составляет тридцать календарных дней.",
)
_EN = (
    "The agreement was reviewed by {a} on behalf of {o}.",
    "Payment is due within thirty days of the invoice date.",
)
_NAMES = ("Ерлан Сапаров", "Әсел Нұрланқызы", "Дәурен Қасымов", "Гүлнар Төлегенова", "Иван Петров")
_ORGS = ("Алатау Құрылыс", "Жетісу Логистика", "Нұр Сервис", "Береке Агро")


def _memory() -> dict:
    try:
        import psutil
    except ImportError:
        return {"rss_mb": None}
    info = psutil.Process().memory_info()
    result = {"rss_mb": round(info.rss / 2**20)}
    if hasattr(info, "peak_wset"):
        result["peak_rss_mib"] = round(info.peak_wset / 2**20)
    return result


class _Done:
    """A finished result in the shape `OnnxNerModel.artifacts` reads (for `--sync`)."""

    def __init__(self, value) -> None:
        self._value = value

    def result(self):
        return self._value

    def cancel(self) -> bool:
        return False


def _cpu_seconds() -> float:
    import os

    times = os.times()
    return round(times.user + times.system, 1)


def _csv(rows: int, kazakh: bool) -> tuple[str, bytes, dict]:
    surname = "Сейітова" if kazakh else "Тестов"
    lines = ["ФИО,Телефон,Почта,Сумма"] + [
        f"Клиент{i} {surname},+7 701 {i % 1000:03d} {i % 100:02d} 19,user{i}@example.kz,{1000 + i} KZT"
        for i in range(rows)
    ]
    blob = ("\n".join(lines) + "\n").encode("utf-8")
    return "load.csv", blob, {"cells": (rows + 1) * 4}


def _package(parts: dict[str, str], types: dict[str, str], main: str) -> bytes:
    import io
    import zipfile

    package = "http://schemas.openxmlformats.org/package/2006/relationships"
    office = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    overrides = "".join(f'<Override PartName="/{name}" ContentType="application/vnd.openxmlformats-officedocument.'
                        f'{kind}"/>' for name, kind in types.items())
    parts = {
        "[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        f'<Default Extension="xml" ContentType="application/xml"/>{overrides}</Types>',
        "_rels/.rels": f'<Relationships xmlns="{package}"><Relationship Id="rId1" '
        f'Type="{office}/officeDocument" Target="{main}"/></Relationships>',
        **parts,
    }
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, body in parts.items():
            # Stable fixture bytes across versions and processes (QR-11).
            archive.writestr(zipfile.ZipInfo(name), body, compress_type=zipfile.ZIP_DEFLATED)
    return stream.getvalue()


def _rels(*entries: tuple[str, str, str]) -> str:
    office = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    body = "".join(f'<Relationship Id="{ident}" Type="{office}/{role}" Target="{target}"/>'
                   for ident, role, target in entries)
    return f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{body}</Relationships>'


def _xlsx(rows: int, formulas: bool) -> tuple[str, bytes, dict]:
    from xml.sax.saxutils import escape

    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    strings = ["ФИО", "Телефон", "Почта", "Сумма"]
    cells = ['<row r="1">' + "".join(f'<c r="{c}1" t="s"><v>{i}</v></c>' for i, c in enumerate("ABCD")) + "</row>"]
    for i in range(rows):
        r = i + 2
        values = (f"Клиент{i} Тестов", f"+7 701 {i % 1000:03d} {i % 100:02d} 19", f"user{i}@example.kz")
        row = [f'<c r="{c}{r}" t="s"><v>{len(strings) + k}</v></c>' for k, c in enumerate("ABC")]
        strings += values
        row.append(f'<c r="D{r}"><v>{1000 + i}</v></c>')
        if formulas:
            row.append(f'<c r="E{r}" t="str"><f>CONCATENATE("Клиент: ",A{r})</f><v>Клиент: {values[0]}</v></c>')
            row.append(f'<c r="F{r}"><f>D{r}*2</f><v>{2 * (1000 + i)}</v></c>')
        cells.append(f'<row r="{r}">{"".join(row)}</row>')
    main = "xl/workbook.xml"
    parts = {
        main: f'<workbook {ns} xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
              '<sheets><sheet name="Клиенты" sheetId="1" r:id="rId1"/></sheets><calcPr calcId="191029"/></workbook>',
        "xl/_rels/workbook.xml.rels": _rels(("rId1", "worksheet", "worksheets/sheet1.xml"),
                                            ("rId2", "sharedStrings", "sharedStrings.xml")),
        "xl/sharedStrings.xml": f'<sst {ns}>' + "".join(f"<si><t>{escape(text)}</t></si>" for text in strings) + "</sst>",
        "xl/worksheets/sheet1.xml": f'<worksheet {ns}><sheetData>{"".join(cells)}</sheetData></worksheet>',
    }
    blob = _package(parts, {main: "spreadsheetml.sheet.main+xml",
                            "xl/worksheets/sheet1.xml": "spreadsheetml.worksheet+xml",
                            "xl/sharedStrings.xml": "spreadsheetml.sharedStrings+xml"}, main)
    return "load.xlsx", blob, {"rows": rows, "formulas": 2 * rows if formulas else 0}


def _pptx(slides: int) -> tuple[str, bytes, dict]:
    ns = ('xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
          'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
          'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')

    def tree(*paragraphs: str, table: str = "") -> str:
        body = "".join(f'<a:p><a:r><a:rPr lang="ru-RU"/><a:t>{text}</a:t></a:r></a:p>' for text in paragraphs)
        shape = ('<p:sp><p:nvSpPr><p:cNvPr id="2" name="Text"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr><p:spPr/>'
                 f'<p:txBody><a:bodyPr/>{body}</p:txBody></p:sp>') if paragraphs else ""
        return ('<p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
                f'<p:grpSpPr/>{shape}{table}</p:spTree></p:cSld>')

    main = "ppt/presentation.xml"
    parts = {
        "ppt/slideMasters/slideMaster1.xml": f'<p:sldMaster {ns}>{tree()}<p:sldLayoutIdLst><p:sldLayoutId '
                                             'id="2147483649" r:id="rId1"/></p:sldLayoutIdLst></p:sldMaster>',
        "ppt/slideMasters/_rels/slideMaster1.xml.rels": _rels(("rId1", "slideLayout", "../slideLayouts/slideLayout1.xml")),
        "ppt/slideLayouts/slideLayout1.xml": f'<p:sldLayout {ns}>{tree()}</p:sldLayout>',
        "ppt/slideLayouts/_rels/slideLayout1.xml.rels": _rels(("rId1", "slideMaster", "../slideMasters/slideMaster1.xml")),
    }
    types = {main: "presentationml.presentation.main+xml",
             "ppt/slideMasters/slideMaster1.xml": "presentationml.slideMaster+xml",
             "ppt/slideLayouts/slideLayout1.xml": "presentationml.slideLayout+xml"}
    for i in range(1, slides + 1):
        cell = (f'<a:tc><a:txBody><a:bodyPr/><a:p><a:r><a:t>{{}}</a:t></a:r></a:p></a:txBody><a:tcPr/></a:tc>')
        table = ('<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="3" name="Table"/><p:cNvGraphicFramePr/><p:nvPr/>'
                 '</p:nvGraphicFramePr><p:xfrm/><a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/'
                 'drawingml/2006/table"><a:tbl><a:tblGrid><a:gridCol w="1"/><a:gridCol w="1"/></a:tblGrid>'
                 + "".join(f'<a:tr h="1">{cell.format(f"Клиент{i}-{k} Тестов")}{cell.format(f"user{i}-{k}@example.kz")}'
                           '</a:tr>' for k in range(5))
                 + '</a:tbl></a:graphicData></a:graphic></p:graphicFrame>')
        parts[f"ppt/slides/slide{i}.xml"] = (f'<p:sld {ns}>' + tree(f"Отчёт {i}", f"Телефон: +7 701 {i % 1000:03d} 01 19",
                                                                    table=table) + "</p:sld>")
        parts[f"ppt/slides/_rels/slide{i}.xml.rels"] = _rels(("rId1", "slideLayout", "../slideLayouts/slideLayout1.xml"),
                                                             ("rId2", "notesSlide", f"../notesSlides/notesSlide{i}.xml"))
        parts[f"ppt/notesSlides/notesSlide{i}.xml"] = f'<p:notes {ns}>' + tree(f"Заметка: user{i}@example.kz") + "</p:notes>"
        parts[f"ppt/notesSlides/_rels/notesSlide{i}.xml.rels"] = _rels(("rId1", "slide", f"../slides/slide{i}.xml"))
        types[f"ppt/slides/slide{i}.xml"] = "presentationml.slide+xml"
        types[f"ppt/notesSlides/notesSlide{i}.xml"] = "presentationml.notesSlide+xml"
    parts[main] = (f'<p:presentation {ns}><p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/>'
                   '</p:sldMasterIdLst><p:sldIdLst>' + "".join(f'<p:sldId id="{255 + i}" r:id="rId{i + 1}"/>'
                                                              for i in range(1, slides + 1))
                   + '</p:sldIdLst><p:sldSz cx="9144000" cy="6858000"/></p:presentation>')
    parts["ppt/_rels/presentation.xml.rels"] = _rels(("rId1", "slideMaster", "slideMasters/slideMaster1.xml"), *(
        (f"rId{i + 1}", "slide", f"slides/slide{i}.xml") for i in range(1, slides + 1)))
    return "load.pptx", _package(parts, types, main), {"slides": slides}


def _pdf(pages: int) -> tuple[str, bytes, dict]:
    import pymupdf

    with pymupdf.open() as document:
        for i in range(pages):
            page = document.new_page()
            for row in range(20):
                top = 60 + row * 30
                page.draw_rect(pymupdf.Rect(50, top, 550, top + 30), color=(0, 0, 0),
                               fill=(0.9, 0.9, 1) if row % 2 else None)
                page.draw_line((250, top), (250, top + 30))
                page.insert_text((56, top + 20), f"Client{i}-{row} Testov")
                page.insert_text((256, top + 20), f"user{i}-{row}@example.kz +7 701 {row:03d} 01 19")
        return "load.pdf", document.tobytes(), {"pages": pages}


def _prose(paragraphs: int) -> tuple[str, bytes, dict]:
    """Paragraph i has 1-20 sentences; 3 of 5 paragraphs are Kazakh, 1 mixed, 1 Russian or English."""
    lines = []
    for i in range(paragraphs):
        if i % 10 == 9:
            lines.append(lines[i // 2])  # repeated value: the model reads it once per document part
            continue
        pool = (_KK, _KK, _KK, _KK + _RU + _EN, _RU if i % 2 else _EN)[i % 5]
        sentences = []
        for k in range(1 + (i * 37) % 20):
            n = i * 31 + k
            sentences.append(pool[n % len(pool)].format(a=f"{_NAMES[n % 5]}{i % 97 or ''}",
                                                        b=_NAMES[(n + 2) % 5], o=_ORGS[n % 4]))
        lines.append(" ".join(sentences))
    text = "\n".join(lines) + "\n"
    return "load.txt", text.encode("utf-8"), {"paragraphs": paragraphs, "characters": len(text)}


def main() -> int:
    startup = time.perf_counter()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rows", type=int, default=28_000, help="CSV rows, or paragraphs with --prose")
    fixture = parser.add_mutually_exclusive_group()
    fixture.add_argument("--kazakh", action="store_true", help="Kazakh surnames: the name model reads every name cell")
    fixture.add_argument("--prose", action="store_true", help="mixed-length multilingual paragraphs (TXT)")
    fixture.add_argument("--xlsx", action="store_true", help="the CSV rows as an Excel workbook")
    fixture.add_argument("--pptx", action="store_true", help="N slides with text, a table and notes")
    fixture.add_argument("--pdf", action="store_true", help="N pages with a ruled table (irreversible)")
    parser.add_argument("--formulas", action="store_true", help="with --xlsx: two formula cells per row")
    parser.add_argument("--jobs", type=int, default=1, help="documents analyzed at the same time")
    parser.add_argument("--candidate", type=Path, default=None, help="ONNX model or spaCy pipeline directory")
    parser.add_argument("--scope", default="kazakh", help="candidate scope")
    parser.add_argument("--labels", default='{"PERSON": "PERSON", "ORGANIZATION": "ORGANIZATION"}')
    parser.add_argument("--threads", type=int, default=None, help="candidate intra-op threads")
    parser.add_argument("--sync", action="store_true", help="candidate without background prefetch")
    parser.add_argument("--threshold", type=json.loads, default=None,
                        help="candidate confidence threshold: a number or a JSON object per category")
    parser.add_argument("--replace-kazakh", action="store_true",
                        help="the candidate reads Kazakh text in place of the shipped Kazakh spaCy models, beside the "
                             "shipped non-Kazakh name model (real_data.py --ner-replace-kazakh)")
    parser.add_argument("--beside-packaged", action="store_true",
                        help="compose the candidate beside all shipped packaged models (real_data.py --ner-beside-packaged)")
    parser.add_argument("--replace-organization", action="store_true",
                        help="a non-Kazakh ORGANIZATION-only candidate in place of the shipped multilingual organization "
                             "model (real_data.py --ner-replace-organization)")
    parser.add_argument("--replace-kazakh-organization", action="store_true",
                        help="replace only the packaged Kazakh ORGANIZATION ONNX model")
    parser.add_argument("--add-kazakh-person", metavar="SHA256",
                        help="add a digest-pinned Kazakh PERSON encoder beside the packaged trilingual one")
    args = parser.parse_args()
    if args.add_kazakh_person and (not args.beside_packaged or args.candidate is None or
                                   not (args.candidate / "model.onnx").is_file()):
        parser.error("--add-kazakh-person needs --beside-packaged and an ONNX candidate")
    if sum((args.beside_packaged, args.replace_kazakh, args.replace_organization,
            args.replace_kazakh_organization)) > 1:
        parser.error("model composition options are mutually exclusive")

    from privacyguard import detection, detection_ner
    from privacyguard.app.launch import find_sandbox
    from privacyguard.protection import Workspace

    import onnx_ner  # evaluation/, beside this script
    from onnx_ner import OnnxNerModel

    if args.replace_kazakh_organization and (
            args.candidate is None or not (args.candidate / "model.onnx").is_file()
            or args.scope != detection_ner.MODEL_SCOPE
            or json.loads(args.labels) != detection_ner.MODEL_LABELS
            or args.threshold != detection_ner.MODEL_THRESHOLD["ORGANIZATION"]):
        parser.error("--replace-kazakh-organization requires a Kazakh ORGANIZATION ONNX model at the shipped threshold")

    started = time.perf_counter()
    if args.candidate is not None and not (args.candidate / "model.onnx").is_file():
        model = detection_ner.NerModel(args.candidate, detection_ner.model_digest(args.candidate),
                                       labels=json.loads(args.labels), scope=args.scope)
        detection.packaged_model = lambda: model
    elif args.candidate is not None:
        options = {} if args.threads is None else {"threads": args.threads}
        digest = args.add_kazakh_person or detection_ner.model_digest(args.candidate)
        model = OnnxNerModel(args.candidate, digest, labels=json.loads(args.labels),
                             scope=args.scope, threshold=args.threshold, **options)
        if args.add_kazakh_person:
            model = onnx_ner.add_kazakh_person_model(model)
        elif args.beside_packaged:
            from real_data import beside_packaged_models

            model = beside_packaged_models(model)
        elif args.replace_kazakh:
            from real_data import replace_kazakh

            model = replace_kazakh(model)
        elif args.replace_organization:
            from real_data import replace_organization

            model = replace_organization(model)
        elif args.replace_kazakh_organization:
            person, organization = detection_ner.packaged_model()
            model = person, detection_ner.RoutedNerModel("ORGANIZATION", (model, organization._models[1]))
        detection.packaged_model = lambda: model
    else:
        model = detection_ner.packaged_model()  # the shipped models (names, organizations)
    load_seconds = round(time.perf_counter() - started, 2)
    startup_seconds = round(time.perf_counter() - startup, 3)
    models = model if type(model) is tuple else (model,)
    if args.sync and isinstance(model, OnnxNerModel):  # one predict per document part, no background thread
        def prefetch(texts, model=model):
            model.release()
            pending = [text for text in dict.fromkeys(texts) if model.applies_to(text)]
            if pending:
                results = model.predict(pending)
                model._local.steps = {text: (_Done(results), i) for i, text in enumerate(pending)}
        model.prefetch = prefetch
    ner = {"sha256": "+".join(item.sha256 for item in models), "scope": models[0].scope,
           "candidate": args.candidate is not None, "replace_kazakh": args.replace_kazakh,
           "beside_packaged": args.beside_packaged, "replace_organization": args.replace_organization,
           "replace_kazakh_organization": args.replace_kazakh_organization,
           "threshold": args.threshold, "model_load_seconds": load_seconds}
    if isinstance(model, OnnxNerModel):
        ner.update(sync=args.sync, threads=args.threads or onnx_ner.THREADS)

    if args.prose:
        name, blob, shape = _prose(args.rows)
    elif args.xlsx:
        name, blob, shape = _xlsx(args.rows, args.formulas)
    elif args.pptx:
        name, blob, shape = _pptx(args.rows)
    elif args.pdf:
        name, blob, shape = _pdf(args.rows)
    else:
        name, blob, shape = _csv(args.rows, args.kazakh)
    fixture_name = name.rsplit(".", 1)[1] if not args.prose else "prose"
    sandbox, label = find_sandbox()
    # The scratch Vault and history are removed afterwards; nothing of the run stays on disk.
    with tempfile.TemporaryDirectory(prefix="pg-load-", ignore_cleanup_errors=True) as home:
        workspace = Workspace(Path(home), sandbox)
        result: dict = {"sandbox": label, "fixture": fixture_name, **shape, "bytes": len(blob),
                        "fixture_sha256": hashlib.sha256(blob).hexdigest(), "startup_seconds": startup_seconds,
                        "kazakh": args.kazakh, "jobs": args.jobs, "ner": ner}

        def timed(key, work):
            start = time.perf_counter()
            value = work()
            result[key] = round(time.perf_counter() - start, 2)
            return value

        if args.jobs == 1:
            session = timed("analyze_seconds", lambda: workspace.analyze(name, blob))
        else:
            with ThreadPoolExecutor(max_workers=args.jobs) as pool:
                sessions = timed("analyze_seconds", lambda: list(pool.map(
                    lambda _: workspace.analyze(name, blob), range(args.jobs))))
            session = sessions[0]
            result["same_items"] = len({len(item.items) for item in sessions}) == 1
        result["items"] = len(session.items)
        page = timed("preview_page_seconds", lambda: workspace.preview(session.session_id))
        result["preview_json_kb"] = round(len(json.dumps(page, ensure_ascii=False).encode()) / 1024)
        result["complete"] = session.complete
        output = timed("protect_seconds", lambda: workspace.protect(session.session_id, reversible=not args.pdf))
        if args.pdf:
            result["restored_equal"] = None  # PDF protection is irreversible.
        else:
            restored = timed("restore_seconds", lambda: workspace.restore(output.name, output.content))
            # Office copies differ in bytes (stored formula results, inline strings); compare values.
            result["restored_equal"] = (restored.content == blob if name.endswith((".csv", ".txt")) else
                                        _values(workspace, restored.content, name) == _values(workspace, blob, name, True))
        result.update(_memory())
        result["process_cpu_seconds"] = _cpu_seconds()
        result["decisions_sha256"] = _decisions(session)
        if args.jobs > 1:
            result["same_decisions"] = all(item.complete == session.complete and
                                           _decisions(item) == result["decisions_sha256"] for item in sessions[1:])
        print(json.dumps(result, ensure_ascii=False))
        del workspace
    return int(result["restored_equal"] is False or not result.get("same_items", True)
               or not result.get("same_decisions", True))


def _decisions(session) -> str:
    """Identity of ordered decisions, without random session IDs or original values."""
    digest = hashlib.sha256()
    for path, decision in session.analysis.decisions:
        digest.update(repr((path, decision.action, decision.spans)).encode("utf-8"))
    return digest.hexdigest()


def _values(workspace, blob: bytes, name: str, source: bool = False) -> dict:
    """Readable values without stored formula results (removed by protection) or part names."""
    from privacyguard.ingestion import ingest_document
    from privacyguard.protection import detect_format

    document = ingest_document(blob, detect_format(name, blob), sandbox=workspace._sandbox)
    return {element.locator.path: element.segment.text for element in document.elements
            if element.locator.path[-1] not in ("formula_cache", "part_name")}


if __name__ == "__main__":
    raise SystemExit(main())

"""E4 only. Use a fresh private NTFS lab and the installed runtime, never user data."""

import argparse
import hashlib
import io
import json
import os
import platform
import subprocess
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import psutil
import pymupdf

import real_data

_SUPPORTED = (".txt", ".csv", ".docx", ".xlsx", ".pptx", ".pdf")
_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_P = "http://schemas.openxmlformats.org/package/2006/relationships"
_T = "http://schemas.openxmlformats.org/package/2006/content-types"
_MEDIA = "application/vnd.openxmlformats-officedocument."
_PML = "http://schemas.openxmlformats.org/presentationml/2006/main"
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"


def _rels(*entries):
    body = "".join(
        f'<Relationship Id="{ident}" Type="{role if role.startswith("http") else _R + "/" + role}" Target="{target}"/>'
        for ident, role, target in entries
    )
    return f'<Relationships xmlns="{_P}">{body}</Relationships>'


def _package(parts, types, main):
    core = "docProps/core.xml"
    types = {**types, core: "application/vnd.openxmlformats-package.core-properties+xml"}
    overrides = "".join(
        f'<Override PartName="/{name}" ContentType="{mime if mime.startswith(("application/", "image/")) else _MEDIA + mime}"/>'
        for name, mime in types.items()
    )
    ct = (
        f'<Types xmlns="{_T}">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        f'<Default Extension="xml" ContentType="application/xml"/>{overrides}</Types>'
    )
    data = {
        "[Content_Types].xml": ct,
        "_rels/.rels": _rels(("rId1", "officeDocument", main), ("rId2", f"{_P}/metadata/core-properties", core)),
        core: (
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:creator>Fixture Author</dc:creator></cp:coreProperties>'
        ),
        **parts,
    }
    buf = io.BytesIO()
    with ZipFile(buf, "w", ZIP_DEFLATED) as zf:
        for name, body in data.items():
            zf.writestr(name, body)
    return buf.getvalue()


def _make_docx(i):
    main = "word/document.xml"
    phrase = ("Договор подписал Иван Петров.", "Кездесуге Ерлан Сапаров қатысты.",
              "The agreement was reviewed by John Smith.")[i % 3]
    body = (
        f'<w:document xmlns:w="{_W}" xmlns:r="{_R}"><w:body>'
        f'<w:p><w:r><w:t>Ref {i} user{i}@example.org</w:t></w:r></w:p>'
        f'<w:p><w:r><w:t>{phrase}</w:t></w:r></w:p>'
        '</w:body></w:document>'
    )
    return _package({main: body}, {main: "wordprocessingml.document.main+xml"}, main)


def _make_xlsx(i):
    main = "xl/workbook.xml"
    sheet = "xl/worksheets/sheet1.xml"
    parts = {
        main: (
            f'<workbook xmlns="{_S}" xmlns:r="{_R}"><sheets>'
            '<sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>'
        ),
        "xl/_rels/workbook.xml.rels": _rels(("rId1", "worksheet", "worksheets/sheet1.xml")),
        sheet: (
            f'<worksheet xmlns="{_S}"><sheetData>'
            f'<row r="1"><c r="A1" t="inlineStr"><is><t>Ref {i}</t></is></c>'
            f'<c r="B1" t="inlineStr"><is><t>user{i}@example.kz</t></is></c></row>'
            '<row r="2"><c r="A2" t="inlineStr"><is><t>Әсел Сапарова</t></is></c>'
            f'<c r="B2"><v>{1000 + i}</v></c></row>'
            '</sheetData></worksheet>'
        ),
    }
    return _package(parts, {main: "spreadsheetml.sheet.main+xml", sheet: "spreadsheetml.worksheet+xml"}, main)


def _make_pptx(i):
    ns = f'xmlns:p="{_PML}" xmlns:a="{_A}" xmlns:r="{_R}"'
    main = "ppt/presentation.xml"
    slide = "ppt/slides/slide1.xml"
    layout = "ppt/slideLayouts/slideLayout1.xml"
    master = "ppt/slideMasters/slideMaster1.xml"
    parts = {
        main: (
            f'<p:presentation {ns}><p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
            '<p:sldIdLst><p:sldId id="256" r:id="rId2"/></p:sldIdLst>'
            '<p:sldSz cx="9144000" cy="6858000"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>'
        ),
        "ppt/_rels/presentation.xml.rels": _rels(
            ("rId1", "slideMaster", "slideMasters/slideMaster1.xml"),
            ("rId2", "slide", "slides/slide1.xml"),
        ),
        master: (
            f'<p:sldMaster {ns}><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/>'
            '</p:nvGrpSpPr><p:grpSpPr/></p:spTree></p:cSld><p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" '
            'accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" '
            'accent6="accent6" hlink="hlink" folHlink="folHlink"/>'
            '<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst></p:sldMaster>'
        ),
        "ppt/slideMasters/_rels/slideMaster1.xml.rels": _rels(("rId1", "slideLayout", "../slideLayouts/slideLayout1.xml")),
        layout: (
            f'<p:sldLayout {ns} type="blank"><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/>'
            '<p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/></p:spTree></p:cSld></p:sldLayout>'
        ),
        "ppt/slideLayouts/_rels/slideLayout1.xml.rels": _rels(("rId1", "slideMaster", "../slideMasters/slideMaster1.xml")),
        slide: (
            f'<p:sld {ns}><p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/>'
            '</p:nvGrpSpPr><p:grpSpPr/><p:sp><p:nvSpPr><p:cNvPr id="2" name="Box"/><p:cNvSpPr txBox="1"/><p:nvPr/>'
            '</p:nvSpPr><p:spPr/><p:txBody><a:bodyPr/><a:lstStyle/>'
            f'<a:p><a:r><a:t>Ref {i} user{i}@example.org John Smith</a:t></a:r></a:p>'
            '</p:txBody></p:sp></p:spTree></p:cSld></p:sld>'
        ),
        "ppt/slides/_rels/slide1.xml.rels": _rels(("rId1", "slideLayout", "../slideLayouts/slideLayout1.xml")),
    }
    return _package(
        parts,
        {
            main: "presentationml.presentation.main+xml",
            slide: "presentationml.slide+xml",
            layout: "presentationml.slideLayout+xml",
            master: "presentationml.slideMaster+xml",
        },
        main,
    )


def _make_pdf(i):
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 80), f"Ref {i} user{i}@example.org")
        page.insert_text((72, 110), "Agreement reviewed by John Smith.")
        return doc.tobytes()


def format_for(i, profile):
    if profile == "txt-csv":
        return ".csv" if i % 5 == 0 else ".txt"
    slot = i % 100
    if slot < 60:
        return ".txt"
    if slot < 80:
        return ".csv"
    if slot < 87:
        return ".docx"
    if slot < 92:
        return ".xlsx"
    if slot < 96:
        return ".pptx"
    return ".pdf"


def _fixture_bytes(i, suffix):
    if suffix == ".csv":
        rows = 1 + i % 17
        text = "Name,Contact,Amount\n" + "".join(
            f"Әсел Сапарова,user{i}-{j}@example.kz,{1000 + j} KZT\n" for j in range(rows))
        return text.encode(), 3 * (rows + 1)
    if suffix == ".txt":
        phrase = ("Договор подписал Иван Петров.", "Кездесуге Ерлан Сапаров қатысты.",
                  "The agreement was reviewed by John Smith.")[i % 3]
        text = f"Ref {i} user{i}@example.org\n" + (phrase + "\n") * (1 + i % 13)
        return text.encode(), 0
    if suffix == ".docx":
        return _make_docx(i), 0
    if suffix == ".xlsx":
        return _make_xlsx(i), 4
    if suffix == ".pptx":
        return _make_pptx(i), 0
    return _make_pdf(i), 0


def fixtures(root, count, profile="all-formats"):
    digests = set()
    inventory = hashlib.sha256()
    cells = 0
    formats = Counter()
    for i in range(0, count, 1000):
        (root / f"{i // 1000:03}").mkdir()
    for i in range(count):
        folder = root / f"{i // 1000:03}"
        suffix = format_for(i, profile)
        blob, item_cells = _fixture_bytes(i, suffix)
        digest = hashlib.sha256(blob).digest()
        if digest in digests:
            raise ValueError("duplicate fixture")
        digests.add(digest)
        inventory.update(digest)
        cells += item_cells
        formats[suffix] += 1
        (folder / f"{i:06}{suffix}").write_bytes(blob)
    return inventory.hexdigest(), cells, dict(sorted(formats.items()))


def inventory_of(root):
    """The digest that `fixtures` returned, from the files on disk."""
    inventory = hashlib.sha256()
    with ThreadPoolExecutor(8) as pool:
        paths = sorted(p for p in root.rglob("*") if p.is_file())
        for digest in pool.map(lambda p: hashlib.sha256(p.read_bytes()).digest(), paths):
            inventory.update(digest)
    return inventory.hexdigest()


def size(root):
    return sum(p.stat().st_size for p in root.rglob("*") if p.is_file())


def storage_breakdown(lab):
    data_dir = lab / "profile" / "PrivacyGuard" / "data"
    breakdown = {"output_bytes": size(lab / "output"), "data_bytes": 0, "audit_bytes": 0,
                 "history_bytes": 0, "journal_bytes": 0, "vault_bytes": 0}
    if not data_dir.exists():
        return breakdown
    for path in data_dir.rglob("*"):
        if not path.is_file():
            continue
        sz = path.stat().st_size
        breakdown["data_bytes"] += sz
        name = path.name.lower()
        if name == "audit.db":
            breakdown["audit_bytes"] += sz
        elif name == "history.db":
            breakdown["history_bytes"] += sz
        elif "vault" in path.parts:
            breakdown["vault_bytes"] += sz
        elif name.endswith(".db"):
            breakdown["journal_bytes"] += sz
    return breakdown


class Sampler(threading.Thread):
    """Peak memory, handles, CPU utilization, and active worker count of the command."""

    def __init__(self, pid):
        super().__init__(daemon=True)
        self.process = psutil.Process(pid)
        self.parent = self.tree = self.workers = self.handles = 0
        self.cpu_samples = []
        self.parent_cpu_seconds = 0.0
        self.done = threading.Event()

    def run(self):
        psutil.cpu_percent(interval=None)
        while not self.done.wait(0.5):
            try:
                own = self.process.memory_info()
                times = self.process.cpu_times()
                self.parent_cpu_seconds = times.user + times.system
                self.handles = max(self.handles, self.process.num_handles())
                children = self.process.children(recursive=True)
            except psutil.Error:
                return
            total = own.rss
            for child in children:
                try:
                    total += child.memory_info().rss
                except psutil.Error:
                    pass
            self.parent, self.tree = max(self.parent, own.peak_wset), max(self.tree, total)
            self.workers = max(self.workers, len(children))
            self.cpu_samples.append(psutil.cpu_percent(interval=None))


def orphans(parent):
    """Workers that outlive a finished command, also one that it was creating when it was killed."""
    for _ in range(20):
        left = [p.pid for p in psutil.process_iter(["ppid"]) if p.info["ppid"] == parent]
        if not left:
            break
        time.sleep(0.5)
    return len(left)


def run(runtime, lab, count, stop, workers=None):
    """Run the installed command; kill it after `stop` reported files (0: let it finish)."""
    command = [runtime / "python.exe", "-I", "-m", "privacyguard.app.bulk", lab / "input",
               "--save-to", lab / "output", "--language", "en"]
    if workers is not None:
        command += ["--workers", str(workers)]
    env = dict(os.environ, LOCALAPPDATA=str(lab / "profile"), PRIVACYGUARD_RUNTIME=str(runtime))
    counts, codes, progress = Counter(), Counter(), []
    first = None
    started = time.monotonic()
    with subprocess.Popen(command, env=env, stdout=subprocess.PIPE, text=True, errors="replace") as child:
        sampler = Sampler(child.pid)
        sampler.start()
        try:
            for line in child.stdout:
                parts = line.split()
                if len(parts) != 2 or "/" not in parts[0]:
                    if parts and parts[0].isdigit() and len(parts) > 2:
                        codes[" ".join(parts[1:])] += 1
                    continue
                counts[parts[1]] += 1
                done = counts.total()
                first = first or time.monotonic() - started
                if done % max(100, count // 20) == 0:
                    progress.append([done, round(time.monotonic() - started, 1)])
                    print(done, dict(counts), progress[-1][1], sampler.parent, sampler.tree, flush=True)
                if done == stop:
                    child.kill()
                    break
        finally:
            if child.poll() is None and stop:
                child.kill()
            sampler.done.set()
    wall = time.monotonic() - started
    left = orphans(child.pid)
    avg_cpu = round(sum(sampler.cpu_samples) / len(sampler.cpu_samples), 1) if sampler.cpu_samples else 0.0
    return dict(stop=stop, counts=dict(counts), messages=dict(codes), exit=child.returncode, seconds=wall,
                first_file_seconds=first, parent_peak_bytes=sampler.parent, tree_peak_bytes=sampler.tree,
                parent_handles_peak=sampler.handles, parent_cpu_seconds=round(sampler.parent_cpu_seconds, 2),
                host_cpu_percent_avg=avg_cpu, workers_peak=sampler.workers, workers_left=left,
                saved_per_second=counts["Saved"] / wall if wall else 0.0,
                progress=progress, logical_bytes=size(lab), storage=storage_breakdown(lab), **saved(lab))


def saved(lab):
    suffixes = Counter(p.suffix for p in (lab / "output").iterdir())
    by_format = {ext: suffixes[ext] for ext in _SUPPORTED if suffixes[ext]}
    return dict(outputs=sum(by_format.values()), outputs_by_format=by_format, partial=suffixes[".partial"])


def _check_one(args):
    lab, i, suffix = args
    path = lab / "output" / f"{i + 1:06}{suffix}"
    if not path.is_file():
        return 1
    if suffix in (".txt", ".csv"):
        text = path.read_text(encoding="utf-8")
        lines = text.splitlines()
        right = len(lines) == 2 + i % 17 if suffix == ".csv" else text.startswith(f"Ref {i} ") and len(lines) == 2 + i % 13
        return int(not right or f"user{i}" in text)
    if suffix in (".docx", ".xlsx", ".pptx"):
        try:
            with ZipFile(path, "r") as zf:
                all_xml = "\n".join(zf.read(name).decode("utf-8", errors="strict")
                                    for name in zf.namelist() if name.endswith(".xml"))
        except Exception:
            return 1
        return int(f"Ref {i}" not in all_xml or f"user{i}" in all_xml or "Fixture Author" in all_xml)
    if suffix == ".pdf":
        try:
            with pymupdf.open(path) as doc:
                text = "\n".join(page.get_text("text") for page in doc)
                meta = doc.metadata or {}
        except Exception:
            return 1
        return int(f"Ref {i}" not in text or f"user{i}" in text or "John Smith" in text or bool(meta.get("author")))
    return 1


def mismatches(lab, count, profile="all-formats"):
    """Copies that are absent, belong to another source, or still hold a sensitive fixture value."""
    items = [(lab, i, format_for(i, profile)) for i in range(count)]
    with ThreadPoolExecutor(8) as pool:
        return sum(pool.map(_check_one, items))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("lab", type=Path)
    parser.add_argument("--count", type=int, default=100000)
    parser.add_argument("--profile", choices=("all-formats", "txt-csv"), default="all-formats")
    parser.add_argument("--workers", type=int, default=None)
    parser.add_argument("--stops", default="8", help="Kill the command after these many reported files, run by run")
    parser.add_argument("--repeats", type=int, default=3, help="Most repeats of the command after the last kill")
    parser.add_argument("--note", default="", help="State of the host, for the receipt")
    parser.add_argument("--receipt", type=Path)
    parser.add_argument("--resume", action="store_true",
                        help="Continue a lab whose harness was itself ended, for example by a power loss")
    args = parser.parse_args()
    if args.resume and not args.receipt:
        parser.error("--resume needs --receipt")
    stops = [int(stop) for stop in args.stops.split(",") if stop]
    runtime = Path(os.environ["PRIVACYGUARD_RUNTIME"])
    lab = args.lab.resolve()
    if args.resume:
        receipt = json.loads(args.receipt.read_text(encoding="utf-8"))
        profile = receipt.get("profile", args.profile)
        if receipt["documents"] != args.count or inventory_of(lab / "input") != receipt["sha256"]:
            raise SystemExit("another lab")
        receipt["runs"].append(dict(interrupted=args.note, **saved(lab)))
        receipt["command"] += f"; --resume --stops {args.stops}"
    else:
        profile = args.profile
        lab.mkdir()
        if os.name == "nt":
            for options in (["/reset"], ["/grant:r", os.environ["USERNAME"] + ":(OI)(CI)F"], ["/inheritance:r"]):
                subprocess.run(["icacls", str(lab), *options], check=True, capture_output=True)
        (lab / "input").mkdir()
        (lab / "output").mkdir()
        (lab / "profile").mkdir()
        digest, cells, formats = fixtures(lab / "input", args.count, profile=profile)
        dataset = "bulk-all-formats-v1" if profile == "all-formats" else "bulk-mixed-v1"
        receipt = dict(dataset=dataset, profile=profile, formats=formats, sha256=digest, documents=args.count,
                       cells=cells, host=platform.processor(), logical_processors=os.cpu_count(),
                       memory_bytes=psutil.virtual_memory().total, note=args.note,
                       platform=platform.platform(), isolation="AppContainer",
                       python=subprocess.check_output([runtime / "python.exe", "-V"], text=True).strip(),
                       version=real_data.__version__, policy=real_data.POLICY_VERSION, git=real_data.git_state(),
                       rule_inventory_sha256=real_data.rule_inventory(), input_bytes=size(lab / "input"),
                       command=f"python evaluation/load_bulk.py PRIVATE_LAB --profile {profile} --count {args.count} --stops {args.stops}",
                       method=f"E4 synthetic {profile} ({', '.join(formats)}). Kill the process at each stop, recover, "
                              "recheck. Memory, handles and CPU sampled every 0.5 s: peak working set of the command, "
                              "summed working sets with its workers.",
                       runs=[])

    def save():
        text = json.dumps(receipt, indent=2)
        if args.receipt:
            args.receipt.write_text(text + "\n", encoding="utf-8")
        return text

    # A document that failed on a busy computer stays in the receipt and is retried as an operator would do.
    for stop in (*stops, *[0] * (args.repeats + 1)):
        result = run(runtime, lab, args.count, stop, workers=args.workers)
        receipt["runs"].append(result)
        save()
        if result["workers_left"] or (not stop and bool(result["exit"]) != bool(result["counts"].get("Failed"))):
            print(save(), flush=True)
            raise SystemExit(1)
        if not stop and result["counts"] == {"Rechecked": args.count}:
            break
    *_, recovery, repeat = receipt["runs"]
    receipt["mismatches"] = mismatches(lab, args.count, profile=profile)
    print(save(), flush=True)
    if (receipt["mismatches"] or recovery["outputs"] != args.count or recovery["partial"]
            or recovery["exit"] or set(recovery["counts"]) - {"Saved", "Rechecked"}
            or sum(recovery["counts"].values()) != args.count
            or repeat["counts"] != {"Rechecked": args.count}):
        raise SystemExit(1)


if __name__ == "__main__":
    main()

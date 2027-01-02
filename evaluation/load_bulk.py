"""E4 only. Use a fresh private NTFS lab and the installed runtime, never user data."""

import argparse
import ctypes
import hashlib
import io
import json
import os
import platform
import re
import sqlite3
import statistics
import subprocess
import sys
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


def _make_docx(i, extra=None):
    main = "word/document.xml"
    phrase = ("Договор подписал Иван Петров.", "Кездесуге Ерлан Сапаров қатысты.",
              "The agreement was reviewed by John Smith.")[i % 3]
    body = (
        f'<w:document xmlns:w="{_W}" xmlns:r="{_R}"><w:body>'
        f'<w:p><w:r><w:t>Ref {i} user{i}@example.org</w:t></w:r></w:p>'
        f'<w:p><w:r><w:t>{phrase}</w:t></w:r></w:p>'
        '</w:body></w:document>'
    )
    types = {main: "wordprocessingml.document.main+xml", **dict.fromkeys(extra or (), "application/octet-stream")}
    return _package({main: body, **(extra or {})}, types, main)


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


def _make_pdf(i, *, curve=False, locked=False):
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 80), f"Ref {i} user{i}@example.org")
        page.insert_text((72, 110), "Agreement reviewed by John Smith.")
        if curve:
            page.draw_circle((200, 300), 40)
        if locked:
            return doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="user")
        return doc.tobytes()


# `outcomes` is `all-formats` with a known share of documents that must not get an ordinary copy:
# i % 1000 -> what the command has to report. Every other document is saved in its own format.
_SPECIAL = {150: "duplicate", 250: "binary", 351: "empty", 480: "damaged", 587: "damaged", 681: "partial",
            796: "locked", 896: "partial"}
_REASONS = {"binary": "ENCODING_INVALID", "empty": "INPUT_INVALID", "damaged": "FORMAT_INVALID",
            "locked": "PDF_ENCRYPTED"}


def outcome_for(i, profile):
    return _SPECIAL.get(i % 1000, "saved") if profile == "outcomes" else "saved"


def _special_bytes(i, outcome):
    """A damaged, locked, empty, partly readable or repeated document in the place of an ordinary one."""
    suffix = format_for(i, "outcomes")
    if outcome == "duplicate":
        return _fixture_bytes(i - 1, suffix)[0]
    if outcome == "binary":
        return b"\x89PNG\r\n\x1a\n" + str(i).encode()
    if outcome == "empty":
        return b""
    if outcome == "damaged":
        return _fixture_bytes(i, suffix)[0][:300] + str(i).encode()
    if outcome == "locked":
        return _make_pdf(i, locked=True)
    return _make_docx(i, {"word/unknown.bin": "x"}) if suffix == ".docx" else _make_pdf(i, curve=True)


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
        outcome = outcome_for(i, profile)
        blob, item_cells = _fixture_bytes(i, suffix) if outcome == "saved" else (_special_bytes(i, outcome), 0)
        digest = hashlib.sha256(blob).digest()
        if digest in digests and outcome not in ("duplicate", "empty"):
            raise ValueError("duplicate fixture")
        digests.add(digest)
        inventory.update(digest)
        cells += item_cells
        formats[suffix] += 1
        (folder / f"{i:06}{suffix}").write_bytes(blob)
        if profile == "outcomes" and i % 1000 == 0:  # Left out by the command and counted in its first lines.
            (folder / "picture.png").write_bytes(b"\x89PNG")
            (folder / "~$lock.docx").write_bytes(b"lock")
    return inventory.hexdigest(), cells, dict(sorted(formats.items()))


def inventory_of(root):
    """The digest that `fixtures` returned, from the files on disk."""
    inventory = hashlib.sha256()
    with ThreadPoolExecutor(8) as pool:
        paths = sorted(p for p in root.rglob("*") if p.is_file() and p.stem.isdecimal())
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
    """Resource use of the command and its workers: peaks at every look, and a timeline of its course."""

    def __init__(self, pid, interval=60):
        super().__init__(daemon=True)
        self.process = psutil.Process(pid)
        self.parent = self.tree = self.workers = self.handles = self.threads = 0
        self.cpu_samples = []
        self.parent_cpu_seconds = 0.0
        self.interval, self.reported, self.timeline = interval, 0, []
        self.done = threading.Event()

    def run(self):
        psutil.cpu_percent(interval=None)
        started = marked = time.monotonic()
        window = []
        while not self.done.wait(0.5):
            try:
                own = self.process.memory_info()
                times = self.process.cpu_times()
                self.parent_cpu_seconds = times.user + times.system
                handles, threads = self.process.num_handles(), self.process.num_threads()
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
            self.handles, self.threads = max(self.handles, handles), max(self.threads, threads)
            self.cpu_samples.append(psutil.cpu_percent(interval=None))
            window.append((own.private, total, handles, threads, len(children), self.cpu_samples[-1]))
            now = time.monotonic()
            if now - marked >= self.interval:
                private, tree, handles, threads, workers, cpu = zip(*window)
                self.timeline.append([round(now - started), self.reported, round(statistics.median(private) / 2**20),
                                      round(max(private) / 2**20), round(max(tree) / 2**20), max(handles), max(threads),
                                      max(workers), round(statistics.mean(cpu), 1)])
                window, marked = [], now


_TIMELINE = ["seconds", "reported", "private_mib_median", "private_mib_max", "tree_mib_max", "handles_max",
             "threads_max", "workers_max", "host_cpu_percent_avg"]


def drift(timeline):
    """Change from the first to the last quarter of the steady part of one run."""
    steady = [row for row in timeline if row[1]][1:]
    quarter = len(steady) // 4
    if quarter < 2:
        return None
    first, last = steady[:quarter], steady[-quarter:]
    def middle(rows, column):
        return statistics.median(row[column] for row in rows)
    speed = [(rows[-1][1] - rows[0][1]) / (rows[-1][0] - rows[0][0]) for rows in (first, last)]
    return dict(files_per_second=[round(value, 3) for value in speed],
                private_mib=[middle(first, 2), middle(last, 2)], handles=[middle(first, 5), middle(last, 5)],
                threads=[middle(first, 6), middle(last, 6)], workers=[middle(first, 7), middle(last, 7)])


def gaps(times):
    """Seconds between two reported files. Copies are reported in order, so a slow file holds the next ones."""
    values = sorted(b - a for a, b in zip(times, times[1:]))
    if len(values) < 2:
        return None
    return {name: round(values[min(len(values) - 1, int(len(values) * share))], 3)
            for name, share in (("p50", .5), ("p95", .95), ("p99", .99), ("p999", .999), ("max", 1))}


def orphans(parent):
    """Workers that outlive a finished command, also one that it was creating when it was killed."""
    for _ in range(20):
        left = [p.pid for p in psutil.process_iter(["ppid"]) if p.info["ppid"] == parent]
        if not left:
            break
        time.sleep(0.5)
    return len(left)


_CTRL_C = """
import ctypes, sys, time
kernel = ctypes.windll.kernel32
kernel.FreeConsole()
if not kernel.AttachConsole(int(sys.argv[1])):
    raise SystemExit(2)
kernel.SetConsoleCtrlHandler(None, True)
kernel.GenerateConsoleCtrlEvent(0, 0)
time.sleep(1)
"""


def command_for(runtime, lab, workers=None):
    command = [runtime / "python.exe", "-I", "-m", "privacyguard.app.bulk", lab / "input",
               "--save-to", lab / "output", "--language", "en"]
    return command if workers is None else [*command, "--workers", str(workers)]


def run(runtime, lab, count, stop, workers=None, pause=False):
    """Run the installed command. After `stop` reported files (0: never) kill it or press Ctrl+C in its console."""
    env = dict(os.environ, LOCALAPPDATA=str(lab / "profile"), PRIVACYGUARD_RUNTIME=str(runtime))
    counts, codes, left_out, progress = Counter(), Counter(), {}, []
    outcomes, notes, times = {}, {}, []
    first = pressed = None
    hidden = {}
    if pause:  # A console of its own, without a visible window, so that Ctrl+C reaches only this command.
        ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)  # A background shell passes on that it is ignored.
        startup = subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW, wShowWindow=0)
        hidden = dict(creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=startup)
    started = time.monotonic()
    ending = ""
    with subprocess.Popen(command_for(runtime, lab, workers), env=env, stdout=subprocess.PIPE, text=True,
                          errors="replace", **hidden) as child:
        sampler = Sampler(child.pid, interval=max(5, min(300, count // 300)))
        sampler.start()
        try:
            for line in child.stdout:
                ending = line.strip()
                reported = re.fullmatch(r"(\d+)/(\d+) (\w+)", ending)
                if not reported:
                    number, _, text = ending.partition(" ")
                    if number.isdecimal() and text:
                        notes.setdefault(int(number), []).append(text)
                    elif re.search(r": \d+$", ending) and not ending.startswith("Source files read"):
                        left_out[ending.rpartition(":")[0]] = int(ending.rpartition(":")[2])
                    continue
                index, status = int(reported[1]), reported[3]
                assert index == len(outcomes) + 1 and int(reported[2]) == count, ending  # In order, none twice.
                outcomes[index] = status, notes.pop(index, [])
                codes.update(text for text in outcomes[index][1] if not text.startswith("->"))
                counts[status] += 1
                done = sampler.reported = counts.total()
                times.append(time.monotonic())
                first = first or times[0] - started
                if done % max(100, count // 20) == 0:
                    progress.append([done, round(times[-1] - started, 1)])
                    print(done, dict(counts), progress[-1][1], sampler.parent, sampler.tree, flush=True)
                if done == stop and pause:
                    pressed = time.monotonic()
                    subprocess.run([sys.executable, "-c", _CTRL_C, str(child.pid)], check=True,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
                elif done == stop:
                    child.kill()
                    break
        finally:
            if child.poll() is None and stop and not pause:
                child.kill()
            sampler.done.set()
    wall = time.monotonic() - started
    left = orphans(child.pid)
    avg_cpu = round(sum(sampler.cpu_samples) / len(sampler.cpu_samples), 1) if sampler.cpu_samples else 0.0
    result = dict(stop=stop, counts=dict(counts), messages=dict(codes), left_out=left_out, exit=child.returncode,
                  seconds=round(wall, 2), ending=ending,
                  first_file_seconds=first and round(first, 2), report_gap_seconds=gaps(times),
                  parent_peak_bytes=sampler.parent, tree_peak_bytes=sampler.tree,
                  parent_handles_peak=sampler.handles, parent_threads_peak=sampler.threads,
                  parent_cpu_seconds=round(sampler.parent_cpu_seconds, 2),
                  host_cpu_percent_avg=avg_cpu, workers_peak=sampler.workers, workers_left=left,
                  saved_per_second=counts["Saved"] / wall if wall else 0.0, progress=progress,
                  drift=drift(sampler.timeline), timeline_columns=_TIMELINE, timeline=sampler.timeline,
                  logical_bytes=size(lab), storage=storage_breakdown(lab), **saved(lab))
    if pressed:
        result["ctrl_c_to_exit_seconds"] = round(started + wall - pressed, 2)
    return result, outcomes


def saved(lab):
    suffixes = Counter(p.suffix for p in (lab / "output").iterdir())
    by_format = {ext: suffixes[ext] for ext in _SUPPORTED if suffixes[ext]}
    return dict(outputs=sum(by_format.values()), outputs_by_format=by_format, partial=suffixes[".partial"])


def _check_one(args):
    lab, i, profile = args
    suffix, outcome = format_for(i, profile), outcome_for(i, profile)
    path = lab / "output" / f"{i + 1:06}{'.txt' if outcome == 'partial' else suffix}"
    if outcome not in ("saved", "partial"):
        return int(any(path.with_suffix(ext).exists() for ext in _SUPPORTED))
    if not path.is_file():
        return 1
    if outcome == "partial":
        text = path.read_text(encoding="utf-8")
        return int(f"Ref {i}" not in text or f"user{i}" in text)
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
    try:
        with pymupdf.open(path) as doc:
            text = "\n".join(page.get_text("text") for page in doc)
            meta = doc.metadata or {}
    except Exception:
        return 1
    return int(f"Ref {i}" not in text or f"user{i}" in text or "John Smith" in text or bool(meta.get("author")))


def mismatches(lab, count, profile="all-formats"):
    """Copies that are absent, belong to another source, still hold a sensitive fixture value, or exist for a
    document that had to be refused or repeated."""
    with ThreadPoolExecutor(8) as pool:
        return sum(pool.map(_check_one, [(lab, i, profile) for i in range(count)]))


def unexpected(outcomes, count, profile):
    """Documents whose reported outcome is not the one that the profile fixes in advance."""
    from privacyguard.messages import BULK, bulk_error

    partial = BULK["en"]["partial"]
    wrong = []
    for i in range(count):
        status, notes = outcomes.get(i + 1, ("", []))
        outcome = outcome_for(i, profile)
        if outcome in _REASONS:
            right = status == "Failed" and notes == [bulk_error(_REASONS[outcome], "en")]
        elif outcome == "duplicate":
            right = status == "Duplicate" and notes == [f"-> {i}"]
        else:
            right = status in ("Saved", "Rechecked") and notes == ([partial] if outcome == "partial" else [])
        if not right:
            wrong.append(i + 1)
    return wrong


_STATE = """
import json, sys
from pathlib import Path
from privacyguard.app.launch import find_sandbox
from privacyguard.protection import ProtectionError, Workspace
home, output, names = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:]
workspace = Workspace(home, find_sandbox()[0])
refused = {}
for name in names:
    try:
        workspace.restore(name, (output / name).read_bytes())
        refused[name] = "RESTORED"
    except ProtectionError as error:
        refused[name] = error.code
print(json.dumps({"audit": workspace.audit.verify(), "restore": refused}))
"""


def reconcile(runtime, lab, count, profile, outcomes):
    """Compare what was reported with the copies, the job journal, the operations log, the history and the Vault."""
    home = lab / "profile" / "PrivacyGuard" / "data"

    def rows(path, query):
        with sqlite3.connect(path) as db:
            return db.execute(query).fetchall()

    journal, = (path for path in home.glob("*.db") if path.name not in ("audit.db", "history.db"))
    kept = [i for i in range(count) if outcome_for(i, profile) in ("saved", "partial")]
    files = sorted(path.name for path in (lab / "output").iterdir())
    expected = sorted(f"{i + 1:06}{'.txt' if outcome_for(i, profile) == 'partial' else format_for(i, profile)}"
                      for i in kept)
    sample = {}  # Copies with at least one label: the first of each format.
    for name in files:
        sample.setdefault(Path(name).suffix, name)
    env = dict(os.environ, PRIVACYGUARD_RUNTIME=str(runtime))
    state = json.loads(subprocess.run(
        [runtime / "python.exe", "-I", "-c", _STATE, str(home), str(lab / "output"), *sample.values()],
        env=env, capture_output=True, check=True).stdout)
    protected = rows(home / "audit.db", "SELECT outcome, COUNT(*) FROM entries WHERE event='protect' GROUP BY 1")
    return dict(
        expected=dict(Counter(outcome_for(i, profile) for i in range(count))),
        unexpected_outcomes=len(unexpected(outcomes, count, profile)),
        mismatches=mismatches(lab, count, profile), output_names_match=files == expected,
        receipts=rows(journal, "SELECT COUNT(*) FROM saved WHERE id>0")[0][0],
        journal_integrity=rows(journal, "PRAGMA integrity_check")[0][0],
        audit_chain=state["audit"], audit_protect=dict(protected),
        masked_markers=rows(home / "history.db", "SELECT COUNT(*) FROM masked")[0][0],
        restoration_records=rows(home / "history.db", "SELECT COUNT(*) FROM records")[0][0]
        + rows(home / "history.db", "SELECT COUNT(*) FROM pending")[0][0],
        vault_values=rows(home / "vault" / "data.db", "SELECT COUNT(*) FROM records")[0][0],
        restore_refused=dict(Counter(state["restore"].values())), copies=len(kept))


def sound(result):
    return (not result["unexpected_outcomes"] and not result["mismatches"] and result["output_names_match"]
            and result["receipts"] == result["copies"] and result["journal_integrity"] == "ok"
            and result["audit_chain"]["ok"] and result["audit_protect"]["ok"] >= result["copies"]
            and result["masked_markers"] >= result["copies"] and not result["restoration_records"]
            and not result["vault_values"] and not set(result["restore_refused"]) - {"RESTORE_IRREVERSIBLE", "RESTORE_PDF"})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("lab", type=Path)
    parser.add_argument("--count", type=int, default=100000)
    parser.add_argument("--profile", choices=("all-formats", "outcomes", "txt-csv"), default="all-formats")
    parser.add_argument("--workers", type=int, default=None)
    parser.add_argument("--stops", default="8", help="End the command after these many reported files, run by run: killed, or paused with Ctrl+C (p500)")
    parser.add_argument("--repeats", type=int, default=3, help="Most repeats of the command after the last kill")
    parser.add_argument("--note", default="", help="State of the host, for the receipt")
    parser.add_argument("--receipt", type=Path)
    parser.add_argument("--resume", action="store_true",
                        help="Continue a lab whose harness was itself ended, for example by a power loss")
    args = parser.parse_args()
    if args.resume and not args.receipt:
        parser.error("--resume needs --receipt")
    stops = [(int(stop.lstrip("p")), stop.startswith("p")) for stop in args.stops.split(",") if stop]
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
        dataset = {"all-formats": "bulk-all-formats-v1", "outcomes": "bulk-outcomes-v1", "txt-csv": "bulk-mixed-v1"}[profile]
        receipt = dict(dataset=dataset, profile=profile, formats=formats, sha256=digest, documents=args.count,
                       cells=cells, host=platform.processor(), logical_processors=os.cpu_count(),
                       memory_bytes=psutil.virtual_memory().total, note=args.note,
                       platform=platform.platform(), isolation="AppContainer",
                       python=subprocess.check_output([runtime / "python.exe", "-V"], text=True).strip(),
                       version=real_data.__version__, policy=real_data.POLICY_VERSION, git=real_data.git_state(),
                       rule_inventory_sha256=real_data.rule_inventory(), input_bytes=size(lab / "input"),
                       command=f"python evaluation/load_bulk.py PRIVATE_LAB --profile {profile} --count {args.count} --stops {args.stops}",
                       method=f"E4 synthetic {profile} ({', '.join(formats)}). End the process at each stop, recover, "
                              "recheck. Memory, handles and CPU sampled every 0.5 s: peak working set of the command, "
                              "summed working sets with its workers, private memory in the timeline. Every outcome is "
                              "compared with the one that the profile fixes in advance, then with the copies, the job "
                              "journal, the operations log, the history and the Vault.",
                       runs=[])

    def save():
        text = json.dumps(receipt, indent=2)
        if args.receipt:
            args.receipt.write_text(text + "\n", encoding="utf-8")
        return text

    # A document that failed on a busy computer stays in the receipt and is retried as an operator would do.
    for stop, pause in (*stops, *[(0, False)] * (args.repeats + 1)):
        result, outcomes = run(runtime, lab, args.count, stop, workers=args.workers, pause=pause)
        receipt["runs"].append(result)
        save()
        expected = 130 if pause else None if stop else int(bool(result["counts"].get("Failed")))
        if result["workers_left"] or expected is not None and result["exit"] != expected:
            print(save(), flush=True)
            raise SystemExit(1)
        if not stop and not result["counts"].get("Saved"):
            break
    receipt["reconciliation"] = reconcile(runtime, lab, args.count, profile, outcomes)
    print(save(), flush=True)
    if receipt["runs"][-1]["partial"] or receipt["runs"][-1]["counts"].get("Saved") or not sound(receipt["reconciliation"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()

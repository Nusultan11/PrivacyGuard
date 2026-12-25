"""E4 only. Use a fresh private NTFS lab and the installed runtime, never user data."""

import argparse
import hashlib
import json
import os
import platform
import subprocess
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psutil

import real_data


def fixtures(root, count):
    digests = set()
    inventory = hashlib.sha256()
    cells = 0
    for i in range(count):
        folder = root / f"{i // 1000:03}"
        if i % 1000 == 0:
            folder.mkdir()
        if i % 5 == 0:
            rows = 1 + i % 17
            text = "Name,Contact,Amount\n" + "".join(
                f"Әсел Сапарова,user{i}-{j}@example.kz,{1000 + j} KZT\n" for j in range(rows))
            suffix = ".csv"
            cells += 3 * (rows + 1)
        else:
            phrase = ("Договор подписал Иван Петров.", "Кездесуге Ерлан Сапаров қатысты.",
                      "The agreement was reviewed by John Smith.")[i % 3]
            text = f"Ref {i} user{i}@example.org\n" + (phrase + "\n") * (1 + i % 13)
            suffix = ".txt"
        blob = text.encode()
        digest = hashlib.sha256(blob).digest()
        if digest in digests:
            raise ValueError("duplicate fixture")
        digests.add(digest)
        inventory.update(digest)
        (folder / f"{i:06}{suffix}").write_bytes(blob)
    return inventory.hexdigest(), cells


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


class Sampler(threading.Thread):
    """Peak memory of the command, of it with its workers, and the number of workers alive at once."""

    def __init__(self, pid):
        super().__init__(daemon=True)
        self.process, self.parent, self.tree, self.workers = psutil.Process(pid), 0, 0, 0
        self.done = threading.Event()

    def run(self):
        while not self.done.wait(0.5):
            try:
                own = self.process.memory_info()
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


def orphans(parent):
    """Workers that outlive a finished command, also one that it was creating when it was killed."""
    for _ in range(20):
        left = [p.pid for p in psutil.process_iter(["ppid"]) if p.info["ppid"] == parent]
        if not left:
            break
        time.sleep(0.5)
    return len(left)


def run(runtime, lab, count, stop):
    """Run the installed command; kill it after `stop` reported files (0: let it finish)."""
    command = [runtime / "python.exe", "-I", "-m", "privacyguard.app.bulk", lab / "input",
               "--save-to", lab / "output", "--language", "en"]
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
    return dict(stop=stop, counts=counts, messages=codes, exit=child.returncode, seconds=wall, first_file_seconds=first,
                parent_peak_bytes=sampler.parent, tree_peak_bytes=sampler.tree, workers_peak=sampler.workers,
                workers_left=left, saved_per_second=counts["Saved"] / wall,
                progress=progress, logical_bytes=size(lab), **saved(lab))


def saved(lab):
    suffixes = Counter(p.suffix for p in (lab / "output").iterdir())
    return dict(outputs=suffixes[".txt"] + suffixes[".csv"], partial=suffixes[".partial"])


def mismatches(lab, count):
    """Copies that are absent, belong to another source, or still hold an address of the fixture."""
    wrong = 0
    for i in range(count):
        path = lab / "output" / f"{i + 1:06}{'.csv' if i % 5 == 0 else '.txt'}"
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        lines = text.splitlines()
        right = len(lines) == 2 + i % 17 if i % 5 == 0 else text.startswith(f"Ref {i} ") and len(lines) == 2 + i % 13
        wrong += not right or f"user{i}" in text
    return wrong


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("lab", type=Path)
    parser.add_argument("--count", type=int, default=100000)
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
        if receipt["documents"] != args.count or inventory_of(lab / "input") != receipt["sha256"]:
            raise SystemExit("another lab")
        receipt["runs"].append(dict(interrupted=args.note, **saved(lab)))
        receipt["command"] += f"; --resume --stops {args.stops}"
    else:
        lab.mkdir()
        (lab / "input").mkdir()
        (lab / "output").mkdir()
        digest, cells = fixtures(lab / "input", args.count)
        receipt = dict(dataset="bulk-mixed-v1", sha256=digest, documents=args.count, cells=cells,
                       host=platform.processor(), logical_processors=os.cpu_count(),
                       memory_bytes=psutil.virtual_memory().total, note=args.note,
                       platform=platform.platform(), isolation="AppContainer",
                       python=subprocess.check_output([runtime / "python.exe", "-V"], text=True).strip(),
                       version=real_data.__version__, policy=real_data.POLICY_VERSION, git=real_data.git_state(),
                       rule_inventory_sha256=real_data.rule_inventory(), input_bytes=size(lab / "input"),
                       command=f"python evaluation/load_bulk.py PRIVATE_LAB --count {args.count} --stops {args.stops}",
                       method="E4 synthetic TXT/CSV. Kill the process at each stop, recover, recheck. Memory sampled "
                              "every 0.5 s: peak working set of the command, summed working sets with its workers.",
                       runs=[])

    def save():
        text = json.dumps(receipt, indent=2)
        if args.receipt:
            args.receipt.write_text(text + "\n", encoding="utf-8")
        return text

    # A document that failed on a busy computer stays in the receipt and is retried as an operator would do.
    for stop in (*stops, *[0] * (args.repeats + 1)):
        result = run(runtime, lab, args.count, stop)
        receipt["runs"].append(result)
        save()
        if result["workers_left"] or (not stop and bool(result["exit"]) != bool(result["counts"].get("Failed"))):
            print(save(), flush=True)
            raise SystemExit(1)
        if not stop and result["counts"] == {"Rechecked": args.count}:
            break
    *_, recovery, repeat = receipt["runs"]
    receipt["mismatches"] = mismatches(lab, args.count)
    print(save(), flush=True)
    if (receipt["mismatches"] or recovery["outputs"] != args.count or recovery["partial"]
            or recovery["exit"] or set(recovery["counts"]) - {"Saved", "Rechecked"} or recovery["counts"].total() != args.count
            or repeat["counts"] != {"Rechecked": args.count}):
        raise SystemExit(1)


if __name__ == "__main__":
    main()

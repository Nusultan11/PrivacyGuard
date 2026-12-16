"""E4 only. Use a fresh private NTFS lab and the installed runtime, never user data."""

import argparse
import hashlib
import json
import os
import platform
import subprocess
import time
from collections import Counter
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


def size(root):
    return sum(p.stat().st_size for p in root.rglob("*") if p.is_file())


def run(runtime, lab, stop):
    command = [runtime / "python.exe", "-I", "-m", "privacyguard.app.bulk", lab / "input",
               "--save-to", lab / "output", "--language", "en"]
    env = dict(os.environ, LOCALAPPDATA=str(lab / "profile"), PRIVACYGUARD_RUNTIME=str(runtime))
    counts = Counter()
    peak = 0
    started = time.monotonic()
    with subprocess.Popen(command, env=env, stdout=subprocess.PIPE, text=True, errors="replace") as child:
        process = psutil.Process(child.pid)
        try:
            for line in child.stdout:
                parts = line.split()
                if len(parts) != 2 or "/" not in parts[0]:
                    continue
                counts[parts[1]] += 1
                try:
                    peak = max(peak, process.memory_info().peak_wset)
                except psutil.NoSuchProcess:
                    pass
                if counts.total() % 100 == 0:
                    print(counts.total(), dict(counts), round(time.monotonic() - started, 2), peak, flush=True)
                if counts.total() == stop:
                    child.kill()
                    break
        finally:
            if child.poll() is None and stop:
                child.kill()
    wall = time.monotonic() - started
    return dict(counts=counts, exit=child.returncode, seconds=wall, parent_peak_bytes=peak,
                saved_per_second=counts["Saved"] / wall, logical_bytes=size(lab),
                outputs=sum(1 for p in (lab / "output").iterdir() if p.suffix in (".txt", ".csv")))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("lab", type=Path)
    parser.add_argument("--count", type=int, default=100000)
    args = parser.parse_args()
    runtime = Path(os.environ["PRIVACYGUARD_RUNTIME"])
    lab = args.lab.resolve()
    lab.mkdir()
    (lab / "input").mkdir()
    (lab / "output").mkdir()
    digest, cells = fixtures(lab / "input", args.count)
    receipt = dict(dataset="bulk-mixed-v1", sha256=digest, documents=args.count, cells=cells,
                   host=platform.processor(), platform=platform.platform(), isolation="AppContainer",
                   python=subprocess.check_output([runtime / "python.exe", "-V"], text=True).strip(),
                   version=real_data.__version__, policy=real_data.POLICY_VERSION, git=real_data.git_state(),
                   rule_inventory_sha256=real_data.rule_inventory(), input_bytes=size(lab / "input"),
                   command=f"python evaluation/load_bulk.py PRIVATE_LAB --count {args.count}",
                   method="E4 synthetic TXT/CSV. Kill after eight items, recover, recheck. Parent peak working set.",
                   runs=[])
    for stop in (8, 0, 0):
        result = run(runtime, lab, stop)
        receipt["runs"].append(result)
        print(json.dumps(receipt), flush=True)
        if result["counts"].get("Failed") or (not stop and result["exit"]):
            raise SystemExit(1)
    first, recovery, repeat = receipt["runs"]
    if (first["counts"] != {"Saved": 8} or recovery["outputs"] != args.count
            or recovery["counts"] != {"Saved": args.count - 8, "Rechecked": 8}
            or repeat["counts"] != {"Rechecked": args.count}):
        raise SystemExit(1)


if __name__ == "__main__":
    main()

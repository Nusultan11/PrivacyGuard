"""E4 only. Window lists of the installed program under load: protection with cancellation, export and restoration.

Every file is synthetic. Use a fresh private NTFS lab and the installed runtime, never user data.
"""

import argparse
import io
import json
import os
import platform
import random
import subprocess
import threading
import time
from collections import Counter
from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import quote
from zipfile import ZipFile

import psutil

import real_data
from load_bulk import (Sampler, _TIMELINE, _fixture_bytes, _special_bytes, drift, format_for, orphans, outcome_for)

REJECTED = {"binary": "failed", "empty": "rejected", "damaged": "failed", "locked": "failed"}


class Window:
    """The requests that the page sends, with the time each one took."""

    def __init__(self, url):
        address, _, self.token = url.partition("/#")
        self.port, self.times, self.lock = int(address.rpartition(":")[2]), {}, threading.Lock()

    def call(self, method, path, body=None, *, kind=None, **headers):
        started = time.perf_counter()
        connection = HTTPConnection("127.0.0.1", self.port, timeout=60)
        try:
            data = json.dumps(body).encode() if isinstance(body, (dict, list)) else body
            connection.request(method, "/api/" + path, data, {"X-PrivacyGuard-Token": self.token, **headers})
            answer = connection.getresponse()
            content = answer.read()
        finally:
            connection.close()
        with self.lock:
            self.times.setdefault(kind or path, []).append(time.perf_counter() - started)
        if not path.startswith("downloads/"):
            content = json.loads(content)
        if answer.status >= 400:
            raise RuntimeError(content["error"]["code"])
        return content

    def job(self, method, path, body, **headers):
        ident = self.call(method, path, body, kind="start job", **headers)["job"]
        while True:
            state = self.call("GET", f"jobs/{ident}", kind="job")
            if state["state"] == "done":
                return state["result"]
            if state["state"] == "failed":
                raise RuntimeError(state["error"]["code"])
            time.sleep(0.1)


def percentiles(values):
    values = sorted(values)
    return {"count": len(values), **{name: round(1000 * values[min(len(values) - 1, int(len(values) * share))], 1)
                                     for name, share in (("p50_ms", .5), ("p95_ms", .95), ("max_ms", 1))}}


def content(blob, suffix):
    """What restoration has to give back: bytes of text formats, the XML text of Office formats."""
    if suffix in (".txt", ".csv"):
        return blob
    with ZipFile(io.BytesIO(blob)) as archive:
        return {name: archive.read(name) for name in archive.namelist()
                if name.endswith(".xml") and not name.startswith("docProps/") and name != "[Content_Types].xml"}


def one_list(window, sampler, offset, files, cancel_at):
    """Add, start, cancel once, retry, export and restore. Returns counts and every difference found."""
    wrong = []
    batch = window.call("POST", "batch", {"mode": "protect", "reversible": True})["id"]
    chosen = [offset + i for i in range(files)]
    sources = {}
    for i in chosen:
        suffix, outcome = format_for(i, "outcomes"), outcome_for(i, "outcomes")
        blob = _fixture_bytes(i, suffix)[0] if outcome == "saved" else _special_bytes(i, outcome)
        item = window.call("POST", f"batch/{batch}/files", blob, kind="add file",
                           **{"X-File-Name": quote(f"{i:06}{suffix}")})
        sources[item["id"]] = i, suffix, outcome, blob
    started = time.monotonic()
    window.call("POST", f"batch/{batch}/start", kind="start")
    cancelled = None
    previous = 0
    while True:
        view = window.call("GET", f"batch/{batch}", kind="list view")
        if view["finished"] < previous and not cancelled:
            wrong.append("progress went back")
        previous = view["finished"]
        sampler.reported = offset + view["finished"]
        if cancel_at and cancelled is None and view["finished"] >= cancel_at:
            pressed = time.monotonic()
            window.call("POST", f"batch/{batch}/cancel", kind="cancel")
            while (view := window.call("GET", f"batch/{batch}", kind="list view"))["state"] == "running":
                time.sleep(0.05)
            cancelled = dict(seconds_to_stop=round(time.monotonic() - pressed, 2), counts=view["counts"])
            if view["state"] != "cancelled" or view["counts"].get("queued") or view["counts"].get("running"):
                wrong.append("cancelled list is not at rest")
            window.call("POST", f"batch/{batch}/retry", kind="start")
        elif view["state"] != "running":
            break
        # The person keeps using the window: settings, history and the operations log stay available.
        for path in random.choices(("settings", "history", "audit", "status"), k=1):
            window.call("GET", path)
        time.sleep(0.35)
    protected = time.monotonic() - started
    for item in view["items"]:
        i, suffix, outcome, _ = sources[item["id"]]
        expected = {"saved": "done", "partial": "text", "duplicate": "duplicate"}.get(outcome) or REJECTED[outcome]
        if item["status"] != expected:
            wrong.append(f"{i}: {item['status']} instead of {expected}")
    kept = window.call("POST", f"batch/{batch}/export", kind="export")
    archive = ZipFile(io.BytesIO(window.call("GET", f"downloads/{kept['download']}", kind="download")))
    names = {Path(name).stem: name for name in archive.namelist()}
    records = {record["id"]: record for record in window.call("GET", "history")["records"]}
    started, restored, refused = time.monotonic(), 0, Counter()
    for item in view["items"]:
        i, suffix, outcome, blob = sources[item["id"]]
        if not item["download"]:
            if item["reference"] in names:
                wrong.append(f"{i}: copy without a result")
            continue
        name = names[item["reference"]]
        copy = archive.read(name)
        record = item["summary"]["record"]
        if f"user{i}".encode() in copy or (record is None) != (outcome == "partial" or suffix == ".pdf"):
            wrong.append(f"{i}: value left or wrong restoration right")
        if record is not None and record not in records:
            wrong.append(f"{i}: no history record")
        try:
            result = window.job("POST", "restore", copy, **{"X-File-Name": quote(name)})
        except RuntimeError as error:
            refused[str(error)] += 1
            if record is not None:
                wrong.append(f"{i}: {error}")
            continue
        back = window.call("GET", f"downloads/{result['download']}", kind="download")
        restored += 1
        if record is None or content(back, suffix) != content(blob, suffix):
            wrong.append(f"{i}: restored copy differs")
    window.call("DELETE", f"batch/{batch}", kind="close list")
    return dict(files=files, outcomes=view["counts"], cancelled=cancelled, protect_seconds=round(protected, 1),
                files_per_second=round(files / protected, 2), restored_equal=restored, restore_refused=dict(refused),
                restore_seconds=round(time.monotonic() - started, 1), differences=wrong)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("lab", type=Path)
    parser.add_argument("--files", type=int, default=300)
    parser.add_argument("--lists", type=int, default=1)
    parser.add_argument("--note", default="", help="State of the host, for the receipt")
    parser.add_argument("--receipt", type=Path)
    args = parser.parse_args()
    runtime, home = Path(os.environ["PRIVACYGUARD_RUNTIME"]), args.lab.resolve() / "home"
    home.mkdir(parents=True)
    command = [runtime / "python.exe", "-I", "-m", "privacyguard.app", "--no-window", "--home", home]
    receipt = dict(dataset="bulk-outcomes-v1", files_per_list=args.files, lists=args.lists, host=platform.processor(),
                   logical_processors=os.cpu_count(), memory_bytes=psutil.virtual_memory().total, note=args.note,
                   platform=platform.platform(), isolation="AppContainer",
                   python=subprocess.check_output([runtime / "python.exe", "-V"], text=True).strip(),
                   version=real_data.__version__, policy=real_data.POLICY_VERSION, git=real_data.git_state(),
                   rule_inventory_sha256=real_data.rule_inventory(),
                   command=f"python evaluation/load_window.py PRIVATE_LAB --files {args.files} --lists {args.lists}",
                   method="E4 synthetic. The installed window server, requests as the page sends them. Each list is "
                          "cancelled at a third, retried, exported as ZIP, and every copy is restored and compared.",
                   runs=[])
    starts = []
    for number in range(args.lists + 1):  # The last start only measures opening with everything that was kept.
        began = time.monotonic()
        with subprocess.Popen(command, stdout=subprocess.PIPE, text=True,
                              env=dict(os.environ, PRIVACYGUARD_RUNTIME=str(runtime))) as child:
            window = Window(child.stdout.readline().strip())
            starts.append(round(time.monotonic() - began, 2))
            sampler = Sampler(child.pid, interval=10)
            sampler.start()
            try:
                if number < args.lists:
                    result = one_list(window, sampler, number * args.files, args.files, args.files // 3)
                else:
                    result = dict(history_records=len(window.call("GET", "history")["records"]),
                                  audit=window.call("GET", "audit/verify"))
            finally:
                sampler.done.set()
                child.kill()  # Also the end of a process that is not allowed to finish anything.
        result.update(start_seconds=starts[-1], workers_left=orphans(child.pid), parent_peak_bytes=sampler.parent,
                      tree_peak_bytes=sampler.tree, handles_peak=sampler.handles, threads_peak=sampler.threads,
                      workers_peak=sampler.workers, requests={key: percentiles(value) for key, value in window.times.items()},
                      drift=drift(sampler.timeline), timeline_columns=_TIMELINE, timeline=sampler.timeline)
        receipt["runs"].append(result)
        if args.receipt:
            args.receipt.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({key: value for key, value in result.items() if key != "timeline"}, indent=1), flush=True)
    if any(run.get("differences") or run["workers_left"] for run in receipt["runs"]) or not result["audit"]["ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

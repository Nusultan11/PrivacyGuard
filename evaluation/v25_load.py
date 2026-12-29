"""E4 only. Alternate fresh processes on the installed multilingual prose fixture."""
import argparse
import ctypes
import json
import statistics
import subprocess
import sys
import tempfile
import time
from contextlib import nullcontext
from pathlib import Path

import file_privacy as fp


def one(runtime, arm):
    import load_app
    import v25_bridge
    from privacyguard import protection, detection_ner
    from e2e_doc_quality import _build_sandbox
    name, blob, size = load_app._prose(40)
    sandbox = _build_sandbox(runtime)
    start = time.perf_counter()
    detection_ner.packaged_model()
    loaded = time.perf_counter() - start
    with tempfile.TemporaryDirectory() as tmp, (v25_bridge.hook() if arm == "bridge" else nullcontext()):
        workspace = protection.Workspace(Path(tmp) / "vault", sandbox=sandbox)
        start = time.perf_counter()
        session = workspace.analyze(name, blob)
        elapsed = time.perf_counter() - start
        fp.check(session.document.complete and fp.spans(session.analysis)[0], "INVALID_FIXTURE")
        workspace.close(session.session_id)
    counters = (ctypes.c_size_t * 10)()
    fp.check(ctypes.sizeof(ctypes.c_size_t) == 8 and ctypes.windll.psapi.GetProcessMemoryInfo(
        ctypes.c_void_p(-1), ctypes.byref(counters), ctypes.sizeof(counters)), "RSS")
    return dict(load=loaded, analyze=elapsed, chars_per_second=size["characters"]/elapsed,
                peak_mb=counters[1]/1e6, fixture=fp.hashlib.sha256(blob).hexdigest())


def run(runtime, output):
    import annotation
    rows = {"base": [], "bridge": []}
    build = fp.build(runtime)
    for arm in ["base", "bridge"] * 3:
        data = subprocess.check_output([sys.executable, __file__, str(runtime), str(output), "--arm", arm])
        rows[arm].append(json.loads(data))
    fp.check(build == fp.build(runtime), "BUILD_CHANGED")
    medians = {arm: {k: statistics.median(r[k] for r in runs) for k in runs[0] if k != "fixture"}
               for arm, runs in rows.items()}
    print(medians)
    annotation.publish_local(output, annotation.encode(dict(
        build=build, rows=rows, medians=medians, model_growth_bytes=0,
        method="E4 AppContainer load_app._prose(40), fresh hosts AB AB AB, Workspace.analyze, host peak",
        command="python evaluation/v25_load.py RUNTIME PRIVATE_OUTPUT", qualification="NOT_EVALUATED")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("runtime", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--arm", choices=["base", "bridge"])
    args = parser.parse_args()
    from confirmation import install
    install(args.runtime)
    if args.arm:
        print(json.dumps(one(args.runtime, args.arm)))
    else:
        run(args.runtime, args.output)

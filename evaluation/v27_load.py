"""V27 installed prose screen. Include the CRF load and digest check."""
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import patch

import v25_load
import v26
import v27_eval as ev


def one(runtime, folder, arm):
    if arm == "base":
        return v25_load.one(runtime, arm)
    start = time.perf_counter()
    model = ev.load(folder, "joint")
    elapsed = time.perf_counter()-start
    calls = 0

    def propose(lines, arm, unused):
        nonlocal calls
        for text, _ in lines:
            calls += 1
            yield ev.predict(model, text)

    with patch.object(v26, "propose", propose), v26.hook("short"):
        row = v25_load.one(runtime, arm)
    ev.check(calls, "INACTIVE")
    row["load"] += elapsed
    return row


def run(runtime, folder):
    import annotation
    build = ev.fp.build(runtime)
    rows = {"base": [], "learned": []}
    for arm in list(rows)*3:
        data = subprocess.check_output([sys.executable, __file__, str(runtime), str(folder), arm])
        rows[arm].append(json.loads(data))
        print(arm, rows[arm][-1]["analyze"], flush=True)
    ev.check(len({r["fixture"] for runs in rows.values() for r in runs}) == 1, "FIXTURE")
    ev.check(build == ev.fp.build(runtime), "BUILD")
    medians = {arm: {k: statistics.median(r[k] for r in runs) for k in runs[0] if k != "fixture"}
               for arm, runs in rows.items()}
    annotation.publish_local(folder/"load.json", annotation.encode(dict(
        build=build, rows=rows, medians=medians, weights=ev.sha((folder/"joint.crf").read_bytes()),
        method="E4 AppContainer load_app._prose(40), AB AB AB fresh hosts, host working set",
        command="python evaluation/v27_load.py R P", qualification="NOT_EVALUATED")))


if __name__ == "__main__":
    from confirmation import install
    runtime, folder = map(Path, sys.argv[1:3])
    install(runtime)
    if len(sys.argv) == 4:
        print(json.dumps(one(runtime, folder, sys.argv[3])))
    else:
        run(runtime, folder)

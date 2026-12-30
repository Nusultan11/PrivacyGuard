"""Alternate fresh installed V20 and single-encoder V28 hosts without loading both."""
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import patch

import v25_load
import v28_runtime as rt
import file_privacy as fp


def one(root, runtime, arm):
    if arm == "base":
        return v25_load.one(runtime, arm)
    from privacyguard import detection, detection_ner
    start = time.perf_counter()
    model = rt.adapter(root)
    elapsed = time.perf_counter()-start
    with patch.object(detection_ner, "packaged_model", return_value=(model,)), \
            patch.object(detection, "packaged_model", return_value=(model,)) as used:
        row = v25_load.one(runtime, arm)
        fp.check(used.called and detection_ner._PACKAGED is None, "WRONG_ROUTE")
    row["load"] += elapsed
    return row


def run(root, runtime):
    rows = {"base": [], "candidate": []}
    build = fp.build(runtime)
    for arm in list(rows)*3:
        row = json.loads(subprocess.check_output([sys.executable, __file__, str(root), str(runtime), arm]))
        rows[arm].append(row)
        print(arm, row["analyze"], flush=True)
    fp.check(len({r["fixture"] for runs in rows.values() for r in runs}) == 1, "FIXTURE")
    fp.check(build == fp.build(runtime), "BUILD")
    medians = {k: {m: statistics.median(r[m] for r in runs) for m in runs[0] if m != "fixture"}
               for k, runs in rows.items()}
    (root/"load.json").write_text(json.dumps(dict(build=build, rows=rows, medians=medians,
        weights=rt.PINS["int8"], method="E4 AppContainer load_app._prose(40), alternating fresh hosts",
        command="python evaluation/v28_load.py P R", qualification="NOT_EVALUATED")))


if __name__ == "__main__":
    from confirmation import install
    root, runtime = map(Path, sys.argv[1:3])
    install(runtime)
    if len(sys.argv) > 3:
        print(json.dumps(one(root, runtime, sys.argv[3])))
    else:
        run(root, runtime)

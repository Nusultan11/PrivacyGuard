"""E4 installed cost on one exposed KK TXT with multiple repairs. No quality claim."""
import json
import statistics
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import v26_load
from v25 import fp, panel, check


def one(runtime, arm):
    import load_app
    row, values, _ = next(r for r in panel(16) if r[0]["language"] == "kk" and r[0]["ordinal"] == 5)
    text = "\n".join(values)
    size = dict(characters=len(text), paragraphs=len(values))
    with patch.object(load_app, "_prose", return_value=("document.txt", text.encode(), size)):
        result = v26_load.one(runtime, arm)
    result.pop("fixture")
    return dict(result, **size)


def run(runtime, output):
    import annotation
    build = fp.build(runtime)
    arms = ["base", "bridge", "multi"]
    rows = {arm: [] for arm in arms}
    for i in range(3):
        for arm in arms[i:]+arms[:i]:
            raw = subprocess.check_output([sys.executable, __file__, str(runtime), str(output), arm])
            rows[arm].append(json.loads(raw))
            print(i, arm, rows[arm][-1]["secondary_lines"], flush=True)
    check(build == fp.build(runtime), "BUILD")
    medians = {a: {k: statistics.median(r[k] for r in runs) for k in runs[0]} for a, runs in rows.items()}
    key = fp.DIAGNOSTICS[1]
    registry = json.loads((fp.ROOT / "evaluation/datasets.json").read_bytes())
    source = next(d["sha256"] for d in registry["datasets"] if d["id"] == key)
    annotation.publish_local(output, annotation.encode(dict(
        build=build, rows=rows, medians=medians, sources={key: source}, ordinal=5,
        script=fp.hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        method="E4 installed AppContainer TXT, selected active R2 case, rotated fresh hosts, host peak",
        command="python evaluation/org_active_load.py RUNTIME PRIVATE_OUTPUT", qualification="NOT_EVALUATED")))


if __name__ == "__main__":
    from confirmation import install
    runtime = Path(sys.argv[1])
    install(runtime)
    if len(sys.argv) == 4:
        print(json.dumps(one(runtime, sys.argv[3])))
    else:
        run(runtime, Path(sys.argv[2]))

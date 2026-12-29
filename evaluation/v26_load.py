"""Fresh installed hosts, identical load_app prose, serial interleaved rotations."""
import json
import statistics
import subprocess
import sys
import time
from collections import Counter
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

import file_privacy as fp
import v25_load
import v26
import v26_multi


def one(runtime, arm):
    from privacyguard.detection_ner import OnnxNerModel
    predict = OnnxNerModel.predict
    stats = Counter(secondary_calls=0, secondary_lines=0, secondary_chars=0, secondary_seconds=0.)
    unique = set()

    def profile(model, texts, **kw):
        secondary = bool(texts) and not model.applies_to(texts[0])
        start = time.perf_counter()
        output = predict(model, texts, **kw)
        elapsed = time.perf_counter()-start
        if secondary:
            stats["secondary_calls"] += 1
            stats["secondary_lines"] += len(texts)
            stats["secondary_chars"] += sum(map(len, texts))
            stats["secondary_seconds"] += elapsed
            unique.update(texts)
        return output

    ctx = v26.hook(arm) if arm in v26.ARMS else nullcontext()
    if arm == "multi":
        ctx = v26_multi.hook()
    with ctx, patch.object(OnnxNerModel, "predict", profile):
        result = v25_load.one(runtime, arm)
    return dict(result, **stats, secondary_unique=len(unique))


def run(runtime, output):
    import annotation
    build = fp.build(runtime)
    arms = ["base", "bridge", "joint", "late", "multi"]
    rows = {arm: [] for arm in arms}
    for i in range(3):
        for arm in arms[i:]+arms[:i]:
            raw = subprocess.check_output([sys.executable, __file__, str(runtime), str(output), arm])
            rows[arm].append(json.loads(raw))
            print(i, arm, round(rows[arm][-1]["analyze"], 3), flush=True)
    fp.check(len({r["fixture"] for runs in rows.values() for r in runs}) == 1, "FIXTURE")
    fp.check(build == fp.build(runtime), "BUILD")
    medians = {arm: {k: statistics.median(r[k] for r in runs) for k in runs[0] if k != "fixture"}
               for arm, runs in rows.items()}
    annotation.publish_local(output, annotation.encode(dict(
        build=build, rows=rows, medians=medians, model_growth_bytes=0,
        method="E4 AppContainer load_app._prose(40), rotated fresh processes, host working set",
        command="python evaluation/v26_load.py RUNTIME PRIVATE_OUTPUT", qualification="NOT_EVALUATED")))


if __name__ == "__main__":
    from confirmation import install
    runtime = Path(sys.argv[1])
    install(runtime)
    if len(sys.argv) == 4:
        print(json.dumps(one(runtime, sys.argv[3])))
    else:
        run(runtime, Path(sys.argv[2]))

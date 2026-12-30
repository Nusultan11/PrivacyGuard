"""Installed substitution for the V28 continuation. Pair with verified first-stage shards."""
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import v28 as v
import v28_runtime as rt
import file_privacy as fp


def measure(root, runtime):
    import annotation
    from privacyguard import protection, detection
    from privacyguard.segments import Segment
    from e2e_doc_quality import _build_sandbox
    from v25 import panel
    from v28_dev import finish
    build = fp.build(runtime)
    parent = v.read(root/"file-00.json")["build"]
    for key in ("policy", "models", "package", "runtime", "rule_inventory_sha256"):
        v.require(build[key] == parent[key], "BUILD")
    folder = root/"follow"
    model = rt.adapter(folder)
    v.verify()
    rows, _ = v.select(False)
    detector = detection.Detector(ner_model=model)
    predictions = []
    for start in range(0, len(rows), 256):
        segments = [Segment(str(i), r["text"]) for i, r in enumerate(rows[start:start+256])]
        detector.prefetch(segments)
        try:
            for s in segments:
                predictions.append([(f.start, f.end, f.entity_type) for f in detector.detect(s)])
        finally:
            detector.release()
    finish(folder, rows, {"candidate": predictions}, "installed.json")
    sandbox = _build_sandbox(runtime)
    with tempfile.TemporaryDirectory() as tmp, patch.object(detection, "packaged_model", return_value=(model,)) as used:
        workspace = protection.Workspace(Path(tmp)/"vault", sandbox=sandbox)
        for n, (row, values, gold) in enumerate(panel(18)):
            path = folder/f"file-{n:02}.json"
            v.require(row == v.read(root/path.name)["row"], "PAIR")
            if path.exists():
                item = v.read(path)
                v.require(item["row"] == row and item["build"] == build and
                          item["weights"] == model.sha256 and item["driver"] == v.pv.file_sha256(Path(__file__)),
                          "RESUME")
                continue
            used.reset_mock()
            result = fp.measure(workspace, sandbox, "document.txt", "\n".join(values).encode(),
                                values, gold, set(v.LABELS[:2]))
            v.require(used.called and result["status"] == "MEASURED", "ROUTE_OR_RESULT")
            annotation.publish_local(path, annotation.encode(dict(
                row=row, result=result, build=build, weights=model.sha256, driver=v.pv.file_sha256(Path(__file__)))))
            print(n, result["counts"]["ALL"]["full"], flush=True)


def report(root):
    from v28_report import compare
    folder = root/"follow"
    old = root.parent/".pg-v27-20261230"
    history, extension = [], []
    build = v.read(folder/"file-00.json")["build"]
    for i in range(54):
        path = f"file-{i:02}.json"
        item, first = v.read(folder/path), v.read(root/path)
        v.require(item["row"] == first["row"] and item["build"] == build and item["weights"] == rt.PINS["int8"]
                  and item["driver"] == v.pv.file_sha256(Path(__file__)), "PAIR")
        row = dict(item["row"], frozen=first["results"]["candidate"], candidate=item["result"])
        for arm in ("base", "multi", "learned"):
            row[arm] = (v.read(old/f"{arm}-{len(history):02}.json")["result"] if i % 18 < 16
                        else first["results"][arm])
            v.require(row[arm]["counts"]["ALL"]["gold"] == row["candidate"]["counts"]["ALL"]["gold"], "GOLD")
        (history if i % 18 < 16 else extension).append(row)
    info = dict(paired_sha256=fp.digest(history+extension), build=build, weights=rt.PINS["int8"], panels={})
    for key, rows in (("history", history), ("extension", extension)):
        data = info["panels"][key] = {}
        for arm in ("base", "multi", "learned", "frozen"):
            data[arm] = {k: c for k, c in compare(rows, arm).items() if k.startswith("all/") or
                         (arm == "base" and not k.startswith("domain/"))}
        data["restore"] = dict(Counter(r["candidate"]["restore"] for r in rows))
    (folder/"results.json").write_text(json.dumps(info, sort_keys=True))


if __name__ == "__main__":
    root, runtime = map(Path, sys.argv[1:])
    from confirmation import install
    install(runtime)
    rt.PINS["int8"] = "5879ba8c6dadc42dd28f89eb6a610ddec49fa77b1080bd9a58c2db47b168c5c0"
    measure(root, runtime)
    report(root)

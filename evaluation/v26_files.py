"""Installed automatic TXT pairs. Persist only private counts, never surfaces."""
import sys
import tempfile
from collections import Counter
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from v25 import panel, fp, check, ORG, trace
import v25_bridge


def run(runtime, folder, arms):
    import annotation
    from privacyguard import protection
    from e2e_doc_quality import _build_sandbox
    build = fp.build(runtime)
    import json
    historical = json.loads((fp.ROOT / "docs/quality/ml/v25-20261229/results.json").read_bytes())
    for key in ("package", "policy", "models", "rule_inventory_sha256"):
        check(build[key] == historical["build"][key], "BUILD")
    sandbox = _build_sandbox(runtime)
    score = fp.score
    with tempfile.TemporaryDirectory() as tmp:
        workspace = protection.Workspace(Path(tmp) / "vault", sandbox=sandbox)
        for n, (row, values, gold) in enumerate(panel(16)):
            for arm in arms:
                path = folder / f"{arm}-{n:02}.json"
                if path.exists():
                    prior = annotation.decode(annotation.read(path))
                    check(prior["build"] == build and prior["row"] == row and
                          prior["code"] == code(arm), "RESUME")
                    continue
                stats = Counter()
                def observe(texts, labels, pred, masks, output, scope):
                    if labels is not gold:
                        return score(texts, labels, pred, masks, output, scope)
                    if arm == "base":
                        trace(texts, labels, pred, masks, output, [stats])
                    for i, a, b, k in pred:
                        if k != ORG:
                            continue
                        covered = sum(max(0, min(b, e)-max(a, s)) for j, s, e, t in labels
                                      if j == i and t == ORG)
                        stats["outside_org"] += max(0, b-a-covered)
                        if covered and covered < b-a:
                            stats["overextended"] += 1
                        if not covered:
                            value = texts[i][a:b]
                            stats["fp_upper"] += value.isupper()
                            stats["fp_single"] += len(value.split()) == 1
                    return score(texts, labels, pred, masks, output, scope)

                if arm == "base":
                    ctx = nullcontext()
                elif arm == "bridge":
                    ctx = v25_bridge.hook()
                else:
                    from v26 import hook
                    ctx = hook(arm)
                with ctx, patch.object(fp, "score", observe):
                    result = fp.measure(workspace, sandbox, "document.txt", "\n".join(values).encode(),
                                        values, gold, {ORG, "PERSON"})
                check(result["status"] == "MEASURED", result["status"])
                annotation.publish_local(path, annotation.encode(dict(
                    row=row, arm=arm, result=result, stats=stats, build=build, code=code(arm))))
                print(n, arm, result["counts"][ORG]["full"], flush=True)


def code(arm):
    names = ["v26_files", "v25", "v25_bridge"]
    if arm not in ("base", "bridge"):
        names.append("v26")
    return {name: fp.hashlib.sha256(Path(__file__).with_name(name+".py").read_bytes()).hexdigest()
            for name in names}


if __name__ == "__main__":
    from confirmation import install
    runtime = Path(sys.argv[1])
    install(runtime)
    run(runtime, Path(sys.argv[2]), sys.argv[3:])

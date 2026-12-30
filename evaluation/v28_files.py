"""Installed research substitution. Preserve V27 TXT pair identities and add R2 tails."""
import sys
import tempfile
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

import v28 as v
import v28_runtime as rt
import file_privacy as fp


def run(root, runtime):
    import annotation
    import v25
    import v26
    import v26_multi
    import v27_eval
    from privacyguard import protection, detection
    from e2e_doc_quality import _build_sandbox
    build = fp.build(runtime)
    prior = v.read(fp.ROOT/"docs/quality/ml/v27-20261230/results.json")
    for key in ("package", "policy", "models", "rule_inventory_sha256"):
        v.require(build[key] == prior["build"][key], "BUILD")
    model = rt.adapter(root)
    crf = v27_eval.load(root.parent/".pg-v27-20261230", "joint")

    def propose(lines, arm, unused):
        for text, _ in lines:
            yield v27_eval.predict(crf, text)

    sandbox = _build_sandbox(runtime)
    code = {p.name: v.pv.file_sha256(p) for p in (Path(__file__), Path(rt.__file__), Path(v.__file__))}
    with tempfile.TemporaryDirectory() as tmp:
        for n, (row, values, gold) in enumerate(v25.panel(18)):
            path = root/f"file-{n:02}.json"
            if path.exists():
                saved = v.read(path)
                v.require(saved["row"] == row and saved["build"] == build and saved["code"] == code, "RESUME")
                continue
            results = {}
            arms = ["candidate"] if row["ordinal"] < 16 else ["candidate", "base", "multi", "learned"]
            for arm in arms:
                ctx = {"candidate": patch.object(detection, "packaged_model", lambda: (model,)),
                       "base": nullcontext(), "multi": v26_multi.hook(), "learned": v26.hook("short")}[arm]
                with ctx, (patch.object(v26, "propose", propose) if arm == "learned" else nullcontext()):
                    workspace = protection.Workspace(Path(tmp)/arm, sandbox=sandbox)
                    result = fp.measure(workspace, sandbox, "document.txt", "\n".join(values).encode(),
                                        values, gold, set(v.LABELS[:2]))
                v.require(result["status"] == "MEASURED", result["status"])
                results[arm] = result
            annotation.publish_local(path, annotation.encode(dict(
                row=row, results=results, build=build, code=code, weights=model.sha256)))
            print(n, results["candidate"]["counts"]["ALL"]["full"], flush=True)


if __name__ == "__main__":
    from confirmation import install
    install(Path(sys.argv[2]))
    run(Path(sys.argv[1]), Path(sys.argv[2]))

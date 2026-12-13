"""Frozen mixed-language application comparison. Keep sample-level reports in private storage."""

import json
import subprocess
import sys
from pathlib import Path

from person_eval_job import COMMON, ROOT, candidate


def main(out, inputs, *, additive=False):
    model = inputs / "export/int8-embeddings-per-row-latin-cyrillic"
    expected = "bbc65ef85904c5cba5d561a9eb16d5eb6ae79c940d630b7575206dabcf4718e1"
    import provenance

    if provenance.weights_digest(model) != expected:
        raise ValueError("Wrong candidate")
    provenance.require_parent_integrity(model, allow_research=False)
    private = out / "private"
    private.mkdir(exist_ok=False)
    for split in (("development", "reference", "test") if additive else ("reference", "test")):
        configs = [{"name": "baseline", "args": ["--split", split, *COMMON, "--paired-with", str(model)]},
                   candidate("expanded", str(model), 0.70, split)]
        for config in configs:
            config["args"].append("--per-sample")
        if additive:
            options = configs[1]["args"]
            options[options.index("--ner-scope") + 1] = "kazakh"
            options.remove("--ner-replace-person")
            options.extend(["--ner-beside-packaged", "--add-kazakh-person"])
        config_path = private / f"{split}.json"
        config_path.write_text(json.dumps(configs), encoding="utf-8")
        folder = private / split
        subprocess.run([sys.executable, str(ROOT / "evaluation/person_eval_job.py"),
                        "--out", str(folder), "--config", str(config_path)], check=True)
        for name in ("baseline", "expanded"):
            report = json.loads((folder / f"{name}.json").read_bytes())
            for row in report["results"]:
                row.pop("per_sample", None)
            (out / f"{split}-{name}.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        subprocess.run([sys.executable, str(ROOT / "evaluation/paired_bootstrap.py"),
                        str(folder / "baseline.json"), str(folder / "expanded.json"),
                        "--output", str(out / f"{split}-paired.json")], check=True)
        if split == "development":
            def dev(name):
                results = json.loads((out / f"development-{name}.json").read_bytes())["results"]
                return next(r["metrics"]["PERSON"] for r in results if r["dataset"] == "kaznerd-valid")

            a, b = dev("baseline"), dev("expanded")
            if (b["overlap"]["precision"] < a["overlap"]["precision"] - 0.005
                    or b["protected_fully"] < a["protected_fully"]):
                print("Development screen failed. Protected evaluation withheld.")
                return


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), additive=sys.argv[3:] == ["--additive"])

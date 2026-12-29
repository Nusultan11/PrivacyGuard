"""Only the eight previously exercised V16 business originals. No confirmation TXT."""
import argparse
import hashlib
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

from confirmation import install
from file_privacy import ROOT, build, check, digest

HISTORICAL = ROOT / "docs/quality/ml/kk-org-v16-20261222/e2e-baseline-v15.json"


def status(row):
    if row.get("status") == "ANALYZE_FAILED":
        return "ANALYZE_FAILED"
    if row["protect_error"]:
        return "OUTPUT_UNVERIFIED" if row["protect_error"] == "OUTPUT_UNVERIFIED" else "PROTECT_FAILED"
    if row["reextract_error"] or not row["protected_bytes"]:
        return "OUTPUT_FAILED"
    if not row["extraction_complete"]:
        return "PARTIAL_TXT" if row["output_format"] == "txt" else "INVALID_EXPORT"
    return "EXPORTED_UNLABELED" if row["output_format"] == row["format"] else "INVALID_EXPORT"


def replay(runtime, folder):
    import annotation
    from e2e_doc_quality import EXT_TO_FORMAT, _build_sandbox, _evaluate_one_file
    from privacyguard.protection import Workspace
    folder = annotation.local(folder)
    history = json.loads(HISTORICAL.read_bytes())
    expected = {f["sha256"]: f["format"] for f in history["files"]
                if f["evidence_class"] == "E3_ORIGINAL_FILE_UNLABELED"}
    paths = list(folder.iterdir())
    check(len(paths) == len(expected) == 8, "PANEL_SIZE")
    sources = {}
    for path in paths:
        check(path.is_file() and not path.is_symlink(), "BAD_INPUT")
        raw = annotation.read(path)
        key = hashlib.sha256(raw).hexdigest()
        check(key in expected and key not in sources and path.suffix.lower() == "." + expected[key], "BAD_INPUT")
        sources[key] = raw
    info = build(runtime)
    sandbox = _build_sandbox(runtime)
    counts = Counter()
    with tempfile.TemporaryDirectory() as tmp:
        workspace = Workspace(Path(tmp) / "vault", sandbox=sandbox)
        for key, data in sources.items():
            ext = "." + expected[key]
            row = _evaluate_one_file(file_id="opaque", file_name="original" + ext, fmt=EXT_TO_FORMAT[ext],
                                     raw_bytes=data, gold_values=None, evidence_class="E3_ORIGINAL_FILE_UNLABELED",
                                     sandbox=sandbox, workspace=workspace)
            counts[ext + "/" + status(row)] += 1
    check(build(runtime) == info, "BUILD_CHANGED")
    return dict(build=info, evidence="E3_ORIGINAL_FILE_UNLABELED", documents=len(sources),
                source="kk-org-v16-20261222/e2e-baseline-v15.json", panel_sha256=digest(expected),
                implementation=annotation.digest(Path(__file__).read_bytes()), counts=dict(counts),
                method="Installed automatic Workspace export and AppContainer re-extraction. No gold.",
                command="python evaluation/original_replay.py RUNTIME ORIGINALS RECEIPT",
                independent_quality="NOT_EVALUATED")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("runtime", type=Path)
    parser.add_argument("originals", type=Path)
    parser.add_argument("receipt", type=Path)
    args = parser.parse_args()
    try:
        install(args.runtime)
        report = replay(args.runtime, args.originals)
        with args.receipt.open("x", encoding="utf8", newline="\n") as f:
            json.dump(report, f, indent=2, sort_keys=True)
            f.write("\n")
        print(report["counts"])
    except (Exception, SystemExit) as error:
        import traceback
        print(type(error).__name__, [(Path(f.filename).name, f.lineno) for f in traceback.extract_tb(error.__traceback__)])
        sys.exit(1)

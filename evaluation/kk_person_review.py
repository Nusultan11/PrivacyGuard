"""Validate a private consensus release and separate its receipts from inference caches."""

import json
import shutil
import sys
from collections import Counter
from pathlib import Path

import annotation
import annotate_run
import kk_person_expansion as kk


def review(root, expected, out):
    env = json.loads((root / "environment.json").read_bytes())
    if env["source_sha256"] != expected or env["exit_code"] != 0:
        raise ValueError("Wrong parent run")
    source = root / "vote"
    report = json.loads((source / "report.json").read_bytes())
    calibration = json.loads((source / "calibration.json").read_bytes())
    if not all(report[k] == v for k, v in calibration.items()):
        raise ValueError("Calibration mismatch")
    for name in ("report.json", "calibration.json"):
        shutil.copyfile(source / name, out / name)
    if not report["training_gate_passed"] or not annotate_run.kk_calibration_passed(report):
        return
    data = (source / "private/kk-training.jsonl").read_bytes()
    if annotation.digest(data) != report["release"]["sha256"]:
        raise ValueError("Release checksum mismatch")
    docs = list(annotation.release_rows(data, annotation.AI_FORMAT))
    counts, signals, domains = Counter(), Counter(), Counter()
    surfaces = Counter()
    for d in docs:
        lines = [s.text for s in d.segments]
        if annotate_run.document_sha256(lines) != d.source_sha256:
            raise ValueError("Source checksum mismatch")
        domains[d.domain] += 1
        signals.update(kk.audit(lines, d.mentions))
        for i, line in enumerate(lines):
            spans = [(a, b) for j, a, b, label, _ in d.mentions if j == i and label == "PERSON"]
            unknown = [(a, b) for j, a, b in d.uncertain if j == i]
            for match in kk.SIGNAL.finditer(line):
                if not any(x <= match.start() and match.end() <= y for x, y in spans + unknown):
                    raise ValueError("An unresolved name signal would receive negative supervision")
            counts["segments"] += 1
            counts["positive" if spans else "uncertain" if unknown else "no_person_label"] += 1
            for a, b in spans:
                surface = line[a:b]
                surfaces[surface.casefold()] += 1
                counts["initial"] += "." in surface
                counts["uppercase"] += surface.isupper()
                counts["glued"] += bool(a and line[a - 1].islower())
                counts["latin"] += any("a" <= c <= "z" for c in surface.lower())
    if len(docs) != report["release"]["released"] or len({d.source_group for d in docs}) != len(docs):
        raise ValueError("Unexpected release groups")
    (out / "review.json").write_bytes(annotation.encode({
        "documents": len(docs), "counts": counts, "signals": signals, "domains": domains,
        "unique_casefolded": len(surfaces), "singletons": sum(n == 1 for n in surfaces.values())}))
    (out / "kk-training.jsonl").write_bytes(data)


if __name__ == "__main__":
    review(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]))

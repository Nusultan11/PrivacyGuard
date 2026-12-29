"""Observe before/after existing propagation on the additional English regression."""
import sys
import tempfile
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

import v25_bridge
from v25 import fp, panel, check, ORG


def probe(runtime, folder):
    import annotation as a
    from privacyguard import ingestion, protection
    from e2e_doc_quality import _build_sandbox
    sandbox = _build_sandbox(runtime)
    result = {}
    original = ingestion.propagate_names
    reference = a.decode(a.read(folder / "pair-013.json"))
    row, values, gold = next(item for item in panel(16) if item[0]["ordinal"] == 12)
    check(row["dataset"] == reference["dataset"] and row["group"] == reference["group"], "PAIR")

    def observe(document, planned, **kwargs):
        updated = original(document, planned, **kwargs)
        for stage, decisions in [("before", planned), ("after", updated)]:
            pred = [(i, f.start, f.end, f.entity_type) for i, (_, d) in enumerate(decisions)
                    for f in (s.finding for s in d.spans)]
            c = fp.score(values, gold, pred, [], [], {ORG, "PERSON"})[ORG]
            result[arm][stage] = {k: c[k] for k in ("gold", "found", "predicted", "fp", "exact")}
        return updated

    with tempfile.TemporaryDirectory() as tmp, patch.object(ingestion, "propagate_names", observe):
        workspace = protection.Workspace(Path(tmp) / "vault", sandbox=sandbox)
        for arm in ("base", "bridge"):
            result[arm] = {}
            with v25_bridge.hook() if arm == "bridge" else nullcontext():
                stats = fp.measure(workspace, sandbox, "document.txt", "\n".join(values).encode(),
                                   values, gold, {ORG, "PERSON"})
                check(stats["status"] == "MEASURED", "FAILED")
                result[arm]["full"] = stats["counts"][ORG]["full"]
    print(result)
    a.publish_local(folder / "context.json", a.encode(result))


if __name__ == "__main__":
    from confirmation import install
    install(Path(sys.argv[1]))
    probe(Path(sys.argv[1]), Path(sys.argv[2]))

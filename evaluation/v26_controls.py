"""Counterfactual file export without ORG propagation and matched decision ablations."""
import sys
import tempfile
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import v26
from v25 import fp, panel, check, ORG, features
from v25_run import proposals
from v26_files import code


def inspect(values, gold, decisions):
    stats = {}
    reference = set()
    for arm, planned in decisions.items():
        pred = [(i, f.start, f.end, f.entity_type) for i, (_, d) in enumerate(planned)
                for f in (s.finding for s in d.spans)]
        masks = [(i, a, b) for i, a, b, _ in pred]
        counts = fp.score(values, gold, pred, masks, [], {ORG, "PERSON"})[ORG]
        c = stats[arm] = Counter({k: counts[k] for k in
                                 ("gold", "predicted", "found", "correct", "fp", "exact")})
        c["local"] = counts["full"]
        if arm == "base":
            reference = set(pred)
            anchors = {values[i][a:b] for i, a, b, k in pred if k == ORG}
            for i, text in enumerate(values):
                hits = [(s, e, k) for j, s, e, k in pred if j == i]
                for a, b in proposals(text, hits, [], anchors)[1]:
                    value = text[a:b]
                    c["copy"] += 1
                    c["copy_upper"] += value.isupper()
                    c["copy_single"] += len(value.split()) == 1
                    c["copy_overlaps_gold"] += any(j == i and s < b and a < e and k == ORG
                                                   for j, s, e, k in gold)
        c["lost_exact"] = len((reference - set(pred)) & set(gold))
        for i, a, b, k in set(pred) - reference:
            if k != ORG:
                continue
            c["new_exact" if (i, a, b, k) in gold else "new_inexact"] += 1
            c.update("new_" + key for key, flag in features(values[i][a:b], values[i]).items() if flag)
        for i, a, b, k in gold:
            if k == ORG and any(j == i and s <= a and e >= b for j, s, e in masks):
                c["covered_repeats"] += sum(t.casefold().count(values[i][a:b].casefold()) for t in values) > 1
    return stats


def run(runtime, folder):
    import annotation
    from privacyguard import ingestion, protection
    from e2e_doc_quality import _build_sandbox
    build = fp.build(runtime)
    sandbox = _build_sandbox(runtime)
    original = ingestion.propagate_names
    variants = {key: v26.hook(key).new for key in v26.ARMS}

    def observe(document, planned, **kw):
        decisions["base"] = original(document, planned, **kw)
        for key, fn in variants.items():
            decisions[key] = fn(document, planned, **kw)
        return decisions["without_names"]

    with tempfile.TemporaryDirectory() as tmp, patch.object(ingestion, "propagate_names", observe):
        workspace = protection.Workspace(Path(tmp) / "vault", sandbox=sandbox)
        for n, (row, values, gold) in enumerate(panel(16)):
            path = folder / f"without_names-{n:02}.json"
            decisions = {}
            result = fp.measure(workspace, sandbox, "document.txt", "\n".join(values).encode(),
                                values, gold, {ORG, "PERSON"})
            check(result["status"] == "MEASURED", result["status"])
            stats = inspect(values, gold, decisions)
            annotation.publish_local(path, annotation.encode(dict(
                row=row, arm="without_names", result=result, stats=stats, build=build,
                code=dict(code("joint"), v26_controls=fp.hashlib.sha256(Path(__file__).read_bytes()).hexdigest()))))
            print(n, [c["local"] for c in stats.values()], flush=True)


if __name__ == "__main__":
    from confirmation import install
    runtime = Path(sys.argv[1])
    install(runtime)
    run(runtime, Path(sys.argv[2]))

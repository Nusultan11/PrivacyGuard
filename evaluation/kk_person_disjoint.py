"""Filter new private research releases without changing earlier protected cohorts."""

import json
import sys
from pathlib import Path

import annotation
import real_data


def select(previous, item, documents):
    """Source order, never detector scores. Recheck accumulated conflicts after each insertion."""
    prior = real_data.document_leakage(previous)
    kept = []
    def consider(batch):
        trial = [*kept, *batch]
        affected = real_data.document_leakage([*previous, (item, trial, [item["role"]] * len(trial))])
        if not affected - prior:
            kept.extend(batch)
        elif len(batch) > 1:
            middle = len(batch) // 2
            consider(batch[:middle])
            consider(batch[middle:])

    for start in range(0, len(documents), 32 if item["role"] == "training" else 1):
        consider(documents[start:start + (32 if item["role"] == "training" else 1)])
    return kept


def protect_partitions(registry, item, docs):
    """Remove whole training acts implicated in the strongest overlap decision, then rescan."""
    class AllOwners(real_data.ContaminationScan):
        def _mark(self, indices, kind, owner, score=1.0):
            for index in indices:
                self._best[index, kind] = max(score, self._best.get((index, kind), 0.0))
                self._hits[index][kind].add(owner)

    cache = Path("/kaggle/temp/kk-filter")
    cache.mkdir(exist_ok=True)
    protected = []
    for source in registry["datasets"]:
        if source["language"] != "kk" or source["id"] == item["id"]:
            continue
        for role in real_data.parts(source):
            if role in real_data.PROTECTED_ROLES or role == "development":
                samples = real_data.iter_samples(source, real_data.fetch(source, cache),
                                                 role if source.get("split") else None)
                protected.extend(real_data.evaluated_sample(source, s) for s in samples)
    if not protected:
        raise ValueError("No protected samples")
    for _ in range(20):
        scan = AllOwners()
        for text, spans in protected:
            scan.add(text, spans)
        for doc in docs:
            scan.scan(doc.document_id, tuple(doc)[0])
        decisions = scan.complete()
        if scan.state != "complete":
            raise ValueError("Incomplete scan")
        blocked = {owner for kind, owners in decisions.values() if real_data.excludes(kind) for owner in owners}
        if not blocked:
            return docs
        docs = [d for d in docs if d.document_id not in blocked]
    raise ValueError("Selection did not converge")


def main(out, dataset):
    registry = real_data.load_registry()
    item = next(d for d in registry["datasets"] if d["id"] == dataset)
    assert item["language"] == "kk" and item["format"] == annotation.AI_FORMAT
    others = {"datasets": [d for d in registry["datasets"] if d["language"] == "kk"
                            and d["id"] != dataset and d["format"] in annotation.DOCUMENT_FORMATS]}
    prior = list(real_data.streamed_parts(others, None))
    raw = real_data.fetch(item, None)
    docs = list(annotation.release_rows(raw, annotation.AI_FORMAT))
    if len(docs) != item["parsed_samples"]:
        raise ValueError("Unverified document count")
    pool = protect_partitions(registry, item, docs) if item["role"] == "training" else docs
    kept = select(prior, item, pool)
    chosen = {d.document_id for d in kept}
    release = b"".join(line for line, doc in zip(raw.splitlines(keepends=True), docs, strict=True)
                       if doc.document_id in chosen)
    verified = list(annotation.release_rows(release, annotation.AI_FORMAT))
    if [d.document_id for d in verified] != [d.document_id for d in kept]:
        raise ValueError("Release does not reproduce the selected records")
    report = {"input_sha256": item["sha256"], "selected": len(kept), "input": len(docs), "pool": len(pool),
              "segments": sum(len(d.segments) for d in kept), "sha256": annotation.digest(release),
              "domains": sorted({d.domain for d in kept}),
              "targets": {label: sum(m[3] == label for d in kept for m in d.mentions)
                          for label in ("PERSON", "ORGANIZATION")}}
    (out / "disjoint.jsonl").write_bytes(release)
    (out / "selection.json").write_bytes(annotation.encode(report))


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])

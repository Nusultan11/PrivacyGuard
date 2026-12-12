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
    for doc in documents:
        trial = [*kept, doc]
        affected = real_data.document_leakage([*previous, (item, trial, [item["role"]] * len(trial))])
        if not affected - prior:
            kept.append(doc)
    return kept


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
    kept = select(prior, item, docs)
    chosen = {d.document_id for d in kept}
    release = b"".join(line for line, doc in zip(raw.splitlines(keepends=True), docs, strict=True)
                       if doc.document_id in chosen)
    verified = list(annotation.release_rows(release, annotation.AI_FORMAT))
    if [d.document_id for d in verified] != [d.document_id for d in kept]:
        raise ValueError("Release does not reproduce the selected records")
    report = {"input_sha256": item["sha256"], "selected": len(kept), "input": len(docs),
              "segments": sum(len(d.segments) for d in kept), "sha256": annotation.digest(release),
              "domains": sorted({d.domain for d in kept}),
              "targets": {label: sum(m[3] == label for d in kept for m in d.mentions)
                          for label in ("PERSON", "ORGANIZATION")}}
    (out / "disjoint.jsonl").write_bytes(release)
    (out / "selection.json").write_bytes(annotation.encode(report))


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])

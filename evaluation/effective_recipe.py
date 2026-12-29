"""Verify the deterministic sampling contract before fitting. Never persist row text."""
import hashlib
import json
from collections import Counter, defaultdict


def fingerprint(rows):
    h = hashlib.sha256()
    for row in rows:
        h.update(json.dumps(row, sort_keys=True, allow_nan=False, separators=(",", ":")).encode() + b"\n")
    return h.hexdigest()


def verify(pool, selected, spec, coverage):
    grouped = defaultdict(list)
    for row in pool:
        if row["dataset"] in spec:
            grouped[row["dataset"]].append(row)
    expected, sources = [], {}
    for dataset, (cap, repeat) in spec.items():
        rows = grouped[dataset]
        if not rows or type(repeat) is not int or repeat < 1 or (
                cap is not None and (type(cap) is not int or cap < 1)):
            raise ValueError("EMPTY_OR_INVALID_SOURCE")
        if any(r["annotation"]["coverage"] != coverage for r in rows):
            raise ValueError("SUPERVISION_MISMATCH")
        rows.sort(key=lambda row: hashlib.sha256(row["text"].encode()).digest())
        chosen = rows[:cap]
        expected.extend(chosen * repeat)
        sources[dataset] = dict(available=len(rows), cap=cap, selected=len(chosen), repeat=repeat,
                                draws=len(chosen) * repeat, coverage=coverage,
                                unknown=sum(bool(r.get("unknown")) for r in chosen),
                                labels=dict(Counter(label for r in chosen for _, _, label in r["spans"])),
                                selected_sha256=fingerprint(chosen))
    if not expected or expected != selected:
        raise ValueError("SAMPLER_MISMATCH")
    return sources

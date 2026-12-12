"""Audit training-only annotation gaps and freeze a disjoint Adilet expansion inventory."""

import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

UPPER = "А-ЯӘҒҚҢӨҰҮҺІЁ"
LOWER = "а-яәғқңөұүһіё"
SIGNAL = re.compile(
    rf"(?P<initial>[{UPPER}]\.\s*(?:[{UPPER}]\.\s*)?[{UPPER}][{LOWER}{UPPER}]{{2,}})"
    rf"|(?P<patronymic>[{UPPER}][{LOWER}]+(?:ұлы|қызы|ович|евич|овна|евна)\b)"
)


def audit(lines, mentions):
    """Count possible omissions, never assume the heuristic is gold."""
    counts = Counter(lines=len(lines))
    for i, line in enumerate(lines):
        spans = [(a, b) for j, a, b, label, _ in mentions if j == i and label == "PERSON"]
        counts["mentions"] += len(spans)
        for match in SIGNAL.finditer(line):
            a, b = match.span()
            status = ("covered" if any(x <= a and b <= y for x, y in spans)
                      else "partial" if any(x < b and a < y for x, y in spans) else "absent")
            counts[f"{match.lastgroup}_{status}"] += 1
            if a and line[a - 1].islower():
                counts[f"glued_{status}"] += 1
            if match.group().isupper():
                counts[f"uppercase_{status}"] += 1
    return counts


def expansion(previous, pool, normalize):
    blocked = {row["source_record"] for row in previous}
    seen = {normalize(line) for row in previous for line in row["segments"]}
    for row in pool:
        norms = {normalize(line) for line in row["segments"]}
        if row["source_record"] in blocked or 2 * len(norms & seen) > len(norms):
            continue
        seen.update(norms)
        blocked.add(row["source_record"])
        yield row


# Frozen extension of fresh-eval-20261204/kk-select, all tier B. No model-based sampling.
RESERVE = {
    "kk-akimat-resolution": (
        "V19VS006135 V23SB744515 V20VH007987 V20LC007602 V18GB003970 V20MC004316 V17P0005620 V16TA003541 "
        "V17TC003952 V18LD006475 V21PL007197 V17GK003547 V20G0004635 V20DE005528 V21M0026154 V17DR004158"),
    "kk-departmental-order": (
        "V2300032262 V2200028352 V2200027175 V2100022569 V2200030394 V2000020911 V1900019489 V2300032903 "
        "V2100026131 V2300033214 V2000021666"),
    "kk-maslikhat-decision": (
        "V20L0007609 V23NL101041 V16SJ003852 V23F0019518 V22ME029493 V17DQ004442 V19VF006318 V17VK005106 "
        "V22U0029594 V18DJ004716 V23IE006119 V19PB006276 V17DC004254 V20MF004361 V19LD006689 V21M0023093"),
}


def reserve_inventory(cache):
    """Evaluation candidates only. Never mix with training rows or optimize against their labels."""
    import annotation
    import heldout_cohort
    import real_data

    registry = real_data.load_registry()
    candidate = next(d for d in registry["acquisition_candidates"] if d["id"] == heldout_cohort.KK_CANDIDATE)
    source = next(d for d in registry["datasets"] if d["id"] == "kk-legalrag-distant-v2")
    wanted = {code: family for family, codes in RESERVE.items() for code in codes.split()}
    excluded, regions, _ = real_data.kk_legal_exclusions()
    if (regions or len(wanted) != 43 or not wanted.keys() <= excluded
            or not wanted.keys() <= set(candidate["reserved_records"]) or source["sha256"] != candidate["sha256"]):
        raise ValueError("Unverified reserve separation")
    data = real_data.fetch(source, cache)
    rows = []
    for code, _, _, text in heldout_cohort.kk_documents(data, Counter()):
        if code in wanted:
            group = f"adilet-{code.lower()}"
            rows.append({"document_id": group, "source_group": group, "source_record": group + ".txt",
                         "source_sha256": annotation.digest(text.encode()), "domain": wanted[code] + "-tier-b",
                         "language": "kk", "segments": [s.rstrip() for s in text.splitlines() if s.strip()]})
    if len(rows) != 43 or len({r["source_group"] for r in rows}) != 43:
        raise ValueError("Missing or repeated reserve acts")
    annotation.inventory(annotation.encode({"format": annotation.FORMAT, "categories": ["ORGANIZATION", "PERSON"],
                                             "documents": rows}))
    return rows


def training_inventory(cache):
    import annotate_run as driver
    import annotation
    import real_data

    prior = (driver.kk_legal_person_inventory_v2(cache, 120) + driver.kk_legal_inventory(cache, 40)
             + driver.kk_legal_person_inventory(cache, 50))
    rows = list(expansion(prior, driver.kk_legal_person_inventory_v2(cache, 800), real_data.normalized))
    if annotation.digest(annotation.encode(rows)) != "b62586bbd8a972b7eb68ef63137caef690b053bab3498e3c20d2925e25ab5d4e":
        raise ValueError("Unexpected training inventory")
    return rows


def consensus(document, votes):
    """Exclude unsupported and disputed boundaries from negative supervision."""
    import ai_annotation as ai

    accepted, uncertain = ai.ensemble(votes)
    candidates = set(uncertain)
    for spans in votes.values():
        candidates.update((i, a, b) for i, a, b, label in spans if label == "PERSON")
    for i, line in enumerate(document["segments"]):
        candidates.update((i, *m.span()) for m in SIGNAL.finditer(line))
    # Discard a conflicting mention instead of training a shorter boundary. Propagate
    # uncertainty across overlaps before merging to preserve the release invariant.
    regions = set()
    for i, a, b in candidates:
        if not any(i == j and x <= a and b <= y and label == "PERSON" for j, x, y, label in accepted):
            regions.add((i, a, b))
    for m in sorted(accepted):
        i, a, b, _ = m
        if any(i == j and x < b and a < y for j, x, y in regions):
            accepted.remove(m)
            regions.add((i, a, b))
    merged = []
    for i, a, b in sorted(regions):
        if merged and i == merged[-1][0] and a < merged[-1][2]:
            merged[-1] = (i, merged[-1][1], max(b, merged[-1][2]))
        else:
            merged.append((i, a, b))
    return accepted, merged


def main(out):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    import annotate_run as driver
    import annotation
    import real_data

    cache = Path("/kaggle/temp/kkp6-cache")
    cache.mkdir(exist_ok=True)
    item = next(d for d in real_data.load_registry()["datasets"] if d["id"] == "kk-legal-person-ai-v2")
    docs = list(annotation.release_rows(real_data.fetch(item, cache), annotation.AI_FORMAT))
    previous = driver.kk_legal_person_inventory_v2(cache, 120)
    sources = {row["source_record"]: row["source_sha256"] for row in previous}
    if len(docs) != item["parsed_samples"] or any(sources.get(d.source_record) != d.source_sha256 for d in docs):
        raise ValueError("Training inventory mismatch")
    counts = Counter()
    for doc in docs:
        result = audit([s.text for s in doc.segments], doc.mentions)
        counts.update(result)
        counts["flagged_documents"] += int(any(result[k] for k in (
            "initial_absent", "initial_partial", "patronymic_absent", "patronymic_partial")))
    prior = previous + driver.kk_legal_inventory(cache, 40) + driver.kk_legal_person_inventory(cache, 50)
    rows = list(expansion(prior, driver.kk_legal_person_inventory_v2(cache, 800), real_data.normalized))
    reserve = reserve_inventory(cache)
    report = {"reserve_digest": annotation.digest(annotation.encode(reserve)), "reserve_acts": len(reserve),
              "training_digest": item["sha256"], "training_documents": len(docs), "signals": counts,
              "inventory_digest": hashlib.sha256(annotation.encode(rows)).hexdigest(),
              "acts": len(rows), "lines": sum(len(r["segments"]) for r in rows),
              "domains": Counter(r["domain"] for r in rows),
              "candidate_signals": sum(len(SIGNAL.findall(s)) for r in rows for s in r["segments"])}
    (out / "inventory.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))

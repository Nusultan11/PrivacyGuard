"""Replay only pinned NER responses from en-law-gate v1. No training or scoring on EUR-Lex."""
from collections import Counter
import argparse
import hashlib
import json
from pathlib import Path

import ai_annotation as ai
import annotate_run as ar
import annotation
import real_data
from privacyguard.detection_ner import glue_view, view_offsets

ARCHIVE = "9366c1943270ce484df4a2d500692fa0b9ffd46e36f40fab14eb22c4fbbb6d72"
INVENTORY = "0a8dd3bbbb386bcb6c87a8986274db4239fc05af7277c58af0916ff30d370ef8"
PROFILE = "english-gpu"
TAB = "tab-echr-dev"
# A category is proposed only when the majority rule reaches this exact precision on TAB.
PRECISION_GATE = 0.90


def consensus(passes):
    """Keep exact majorities only. Any competing overlapping boundary or type vetoes a label."""
    if len(passes) != 3:
        raise ValueError("three extractors required")
    votes = Counter(m for spans in passes.values() for m in set(spans))
    return {m for m, n in votes.items() if n >= 2 and not any(
        m != other and m[0] == other[0] and m[1] < other[2] and other[1] < m[2] for other in votes)}


def extract(row, cache, environment, specs, used, oversized=False):
    """Majority input of one document. The archived job chunked an oversized segment alone;
    released proposals skip such documents (encoder windows may have cut them)."""
    pairs = [glue_view(s) for s in row["segments"]]
    doc = {"segments": [text for text, _ in pairs]}
    if not oversized and any(len(s) > ar.OFFLINE_CHARS for s in doc["segments"]):
        return None
    passes = {}
    for model in ar.ROLES[PROFILE]["extractors"]:
        spec = specs[model]
        found = set()
        for indices in ai.chunks(doc, limit=ar.OFFLINE_CHARS, lines=12):
            prompt = ai.extract_prompt(doc, indices, ai.EN_GUIDELINES)
            key = ai.fingerprint([ai.PROTOCOL, PROFILE, spec["revision"], spec.get("runtime"),
                                  environment, prompt, 768, 0.0, 0])
            path = cache / model / key[:2] / (key + ".resp")
            raw = path.read_bytes()
            used[key] = annotation.digest(raw)
            value = ai.response_json(raw.decode(), "entities")
            parsed = ai.entities(value, True) if value is not None else None
            if parsed is None:
                raise ValueError("invalid cached response")
            counts = Counter()
            found.update(ai.map_entities(doc, indices, parsed, counts))
            if counts["unmapped"]:
                raise ValueError("unmapped cached response")
        passes[model] = set(ai.flat((i, *view_offsets(pairs[i][1], s, e), label)
                                    for i, s, e, label in ai.flat(found)))
    return passes


def run(job, inventory, data_cache, out):
    if out.resolve().is_relative_to(real_data.ROOT):
        raise ValueError("private output must stay outside Git")
    def read(name):
        return json.loads((job / "output" / name).read_bytes())

    receipt = read("kaggle-receipt.json")
    env = read("environment.json")
    cal = read("calibrate/report.json")
    specs = ar.registry_specs(PROFILE)
    if not (receipt["version"] == 1 and receipt["source_archive_sha256"] == env["source_sha256"] == ARCHIVE
            and cal["protocol"] == ai.PROTOCOL and cal["workflow_options"]["input_view"] == "unglue-v1"
            and cal["roles"]["extractors"] == ar.ROLES[PROFILE]["extractors"]
            and all(specs[m]["revision"] == cal["models"][m]["revision"] for m in cal["roles"]["extractors"])
            and annotation.digest(inventory.read_bytes()) == INVENTORY
            and ar.en_legal_source()["status"] == "approved_for_private_annotation_only"):
        raise ValueError("incompatible provenance")
    cache = job / "cache-recovery/private-cache"
    item = next(d for d in real_data.load_registry()["datasets"] if d["id"] == TAB)
    samples = real_data.dataset_samples(item, real_data.fetch(item, data_cache), None)
    subset = sorted(samples, key=lambda pair: hashlib.sha256(pair[0].encode()).digest())[:25]
    docs, _ = ai.gold_documents(TAB, subset, item["labels"])
    used, gold, predictions = {}, set(), {}
    for k, doc in enumerate(docs):
        votes = extract(doc, cache, cal["inference_environment"], specs, used, oversized=True)
        for m in doc["gold"]:
            i, *span = ar.strip_honorific(doc["segments"], m)
            gold.add(((k, i), *span))
        for model, found in {**votes, "consensus": consensus(votes)}.items():
            predictions.setdefault(model, set()).update(((k, i), *span) for i, *span in found)
    scores = {name: ai.score(gold, found) for name, found in predictions.items()}
    for name in cal["roles"]["extractors"]:
        if scores[name] != cal["quality_against_human"][TAB]["single_annotators"][name]:
            raise ValueError("extractor replay differs from calibration")
    kept = sorted(c for c, m in scores["consensus"].items() if m["exact"]["precision"] >= PRECISION_GATE)
    records, counts = [], Counter()
    for row in json.loads(inventory.read_bytes()):
        votes = extract(row, cache, cal["inference_environment"], specs, used)
        if votes is None:
            continue
        accepted = sorted(m for m in consensus(votes) if m[3] in kept)
        counts.update(m[3] for m in accepted)
        records.append({"document_id": row["document_id"], "source_sha256": row["source_sha256"],
                        "coverage": "partial", "positive_proposals": accepted})
    data = b"".join(annotation.encode(row) for row in records)
    report = {"archive_sha256": ARCHIVE, "inventory_sha256": INVENTORY, "cache_sha256": ai.fingerprint(used),
              "responses": len(used), "tab_development": scores,
              "precision_gate": PRECISION_GATE, "proposed_categories": kept, "documents": len(records),
              "positive_proposals": dict(counts), "sha256": annotation.digest(data), "admitted": False}
    out.mkdir(parents=True, exist_ok=False)
    (out / "proposals.jsonl").write_bytes(data)
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("job", "inventory", "data_cache", "out"):
        parser.add_argument(name, type=Path)
    run(**vars(parser.parse_args()))

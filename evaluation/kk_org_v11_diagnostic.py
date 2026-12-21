"""Audit frozen V11 development predictions without fitting or opening a reserve."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

import real_data
from kk_org_fusion import AI, ORG, ai_rows, changed_application, eligible_domains, gold, measure, overlap
from kk_org_gate import result, select, sha
from kk_org_oof import digest
from privacyguard.detection_ner import MODEL_SCOPE, _scope_matches, model_digest


ROOT = Path(__file__).resolve().parents[1]
E1 = "kaznerd-valid"


def read(path):
    return json.loads(path.read_bytes())


def classify(row, findings, raw, counts):
    text = row["text"]
    expected = gold(row)
    predicted = [(a, b) for a, b, category in findings if category == ORG]
    in_scope = _scope_matches(MODEL_SCOPE, text)
    counts["gold"] += len(expected)
    for a, b in expected:
        covering = [(s, e) for s, e in predicted if s <= a and b <= e]
        if (a, b) in covering:
            counts["exact"] += 1
        elif covering:
            counts["wide"] += 1
        elif overlap((a, b), predicted):
            counts["partial"] += 1
        else:
            counts["missing"] += 1
            if not in_scope:
                counts["missing_outside_kk_scope"] += 1
            elif any(s <= a and b <= e for s, e, _ in raw):
                counts["missing_with_covering_raw_kk_proposal"] += 1
            elif overlap((a, b), [(s, e) for s, e, _ in raw]):
                counts["missing_with_partial_raw_kk_proposal"] += 1
            else:
                counts["missing_without_raw_kk_proposal"] += 1
    for a, b in predicted:
        if overlap((a, b), expected):
            continue
        counts["unmatched_predictions"] += 1
        counts["unmatched_one_word"] += len(text[a:b].split()) == 1
        counts["unmatched_overlapping_gold_person"] += overlap((a, b), gold(row, "PERSON"))


def audit(work, release, repair, verifier, cache):
    v10 = ROOT / "docs/quality/ml/kk-org-v10-20261219"
    v11 = ROOT / "docs/quality/ml/kk-org-v11-20261221"
    prior = read(v10 / "development.json")
    frozen = read(v11 / "development.json")
    corpus = work / "corpus-d"
    # This is a historical diagnostic. Only the digest-bound development file
    # is read. A historical corpus is ineligible for any new fitting.
    manifest = corpus / "provenance.json"
    dev = corpus / "development.jsonl"
    pins = {
        "corpus": sha(manifest.read_bytes()),
        "development": sha(dev.read_bytes()),
        "verifier": sha(verifier.read_bytes()),
        "repair_proposals": sha(repair.read_bytes()),
    }
    run = frozen["runs"]["colab-cpu"]
    if (pins["corpus"] != frozen["corpus"]
            or pins["development"] != read(manifest)["files"][dev.name]
            or pins["verifier"] != run["artifact_sha256"]
            or pins["repair_proposals"] != read(v10 / "training.json")["runs"]["repair"]["output_sha256"]
            or real_data.rule_inventory() != frozen["rule_inventory_sha256"]):
        raise ValueError("historical input digest mismatch")

    with dev.open(encoding="utf-8") as stream:
        e1 = [r for r in map(json.loads, stream) if r["dataset"] == E1]
    if len(e1) != 10980 or any(r.get("unknown") or r["annotation"]["coverage"] != "complete"
                               or not r["annotation"]["human_verified"] for r in e1):
        raise ValueError("unexpected human-labelled development cohort")
    domains_from_release = eligible_domains(work, release.read_bytes(), frozen["datasets"][AI])
    if domains_from_release != read(cache / "v10-domains.json"):
        raise ValueError("development domain cache did not reproduce")
    labels = [E1] * len(e1) + domains_from_release
    raw = read(cache / "v10-raw.json")
    baseline = read(cache / "v10-base.json")
    pins.update(raw_proposals=digest(raw), baseline=digest(baseline), domains=digest(labels))
    if pins["raw_proposals"] != prior["runs"]["V6f"]["proposals"]:
        raise ValueError("raw V6f proposal digest mismatch")
    selected = [(row, domain, before, findings, proposals)
                for row, domain, before, findings, proposals in
                zip(e1 + ai_rows(work), labels, raw, baseline, read(repair), strict=True) if domain]
    if len(selected) != 13759:
        raise ValueError("unexpected eligible development cohort")

    verified = result(verifier, frozen["matrix_sha256"], "cpu")
    if verified["sha256"] != run["sha256"]:
        raise ValueError("unexpected verifier weights")
    weights = np.asarray(verified["weights"], dtype=np.float32)
    rows, domains, raw, baseline, proposals = zip(*selected)
    with_guard = [select(row["text"], before, findings, extra, "cpu", weights, guarded=True)
                  for row, before, findings, extra in zip(rows, raw, baseline, proposals, strict=True)]
    guarded, replayed = changed_application(rows, baseline, raw, with_guard)
    published = frozen["scores"][run["sha256"]]["guarded"]
    if replayed != published["replayed"]:
        raise ValueError("guarded replay count mismatch")

    grouped = defaultdict(list)
    for index, domain in enumerate(domains):
        grouped[domain].append(index)
        if domain != E1:
            grouped["AI"].append(index)
    cohorts = {}
    for domain, indices in sorted(grouped.items()):
        examples = [rows[i] for i in indices]
        expected = prior["runs"]["V6f"][domain]
        published_guarded = {**expected, **published["changes"].get(domain, {})}
        taxonomy = {}
        for name, output, raw_output, recorded in (
            ("V6f", baseline, raw, expected),
            ("Linear guarded", guarded, with_guard, published_guarded),
        ):
            predictions = [output[i] for i in indices]
            if any(measure(examples, predictions, category) != recorded[category]
                   for category in (ORG, "PERSON")):
                raise ValueError("published application scores did not reproduce")
            counts = Counter()
            for i in indices:
                classify(rows[i], output[i], raw_output[i], counts)
            taxonomy[name] = dict(sorted(counts.items()))
        cohorts[domain] = {"lines": len(indices), "runs": taxonomy}

    return {
        "git": real_data.git_state(),
        "policy": frozen["policy"],
        "rule_inventory_sha256": frozen["rule_inventory_sha256"],
        "script_lf_sha256": sha(Path(__file__).read_bytes().replace(b"\r\n", b"\n")),
        "inputs": pins,
        "base_model_sha256": model_digest(ROOT / "src/privacyguard/models/ner-kk"),
        "replayed_lines": replayed,
        "method": "Single-line mixed application replay. Scope association is diagnostic, not causal. "
                  "Unmatched counts use any same-category overlap, unlike one-to-one precision.",
        "document_identity": "NOT_EVALUATED",
        "cohorts": cohorts,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("work", "release", "repair", "verifier", "cache", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    receipt = audit(args.work, args.release, args.repair, args.verifier, args.cache)
    with args.output.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(receipt, stream, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()

"""Calibrated consensus supervision of Kazakh organizations (protocol kk-org-consensus-v1, QR-02, QR-15).

V7 learned from the KazNERD encoder ensemble alone, which agrees with the fresh R2 reference only at
organization overlap precision 0.79-0.83, recall 0.71-0.78 and exact F1 about 0.4: the teacher was
weaker in-domain than the student it taught, and its KazNERD boundaries (no country prefix, no type
word after a quoted name, organizations inside positions left out) became training targets. This
workflow combines two correlated annotators of each training document:

- `ensemble`: the three KazNERD encoders, 2-of-3 vote with disagreements masked (ai-annotation-v3,
  the registered teachers of `kk-fresh-train-ai-20261217`);
- `pipeline`: the shipped application path (`ner-kk` encoder, Kazakh organization rules, span hygiene
  and boundaries `detection.v34`, document repeats and acronyms), run offline on the same text;

and keeps a span only by an explicit rule fixed before annotation. A span one annotator proposes and
the other does not becomes an uncertain region, never a negative (QR-02). The rule is chosen on the
development R2 reference only (`calibrate`, a pre-declared criterion), then applied unchanged to the
training documents (`annotate`). Passes, releases and the R2 text stay in private storage; receipts
carry counts and hashes only (QR-04).

    python evaluation/kk_org_teacher.py passes --documents RAW_RELEASE --expect-sha256 SHA256 --out PASSES.jsonl
    python evaluation/kk_org_teacher.py calibrate --passes DEV_PASSES.jsonl --reference DATASET_ID --receipt R.json
    python evaluation/kk_org_teacher.py annotate --training-source DATASET_ID --passes TRAIN_PASSES.jsonl --calibration R.json \\
        --out RELEASE.jsonl --receipt A.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))

import ai_annotation as ai  # noqa: E402
import annotation  # noqa: E402
import real_data  # noqa: E402

PROTOCOL = "kk-org-consensus-v1"
RULES = ("ensemble", "pipeline", "agree", "union")
# Pre-declared selection: the rule with the highest exact ORGANIZATION F1 on the development reference
# among rules whose accepted spans have overlap precision >= 0.90 and that leave at most 10 % of the
# reference organizations as negative supervision (neither accepted nor masked).
GATE = {"overlap_precision": 0.90, "false_negative_supervision": 0.10}
ENSEMBLE_TEACHERS = ("xlm-roberta-large-kaznerd", "kk-bert-small-morph-bpe-kaznerd", "kk-bert-small-unigram-kaznerd")
PIPELINE_TEACHER = "privacyguard-kk-pipeline-v34"


def _overlaps(a, b) -> bool:
    return a[0] == b[0] and a[1] < b[2] and b[1] < a[2]


def _index(spans):
    by_segment = defaultdict(list)
    for span in spans:
        by_segment[span[0]].append(span)
    return by_segment


def _hit(span, index) -> bool:
    return any(_overlaps(span, other) for other in index.get(span[0], ()))


def combine(rule: str, ensemble: dict, pipeline: list) -> tuple[set, set]:
    """Accepted (segment, start, end, category) mentions and uncertain (segment, start, end) regions of
    one document under `rule`. PERSON always follows the ensemble (calibrated on KazNERD, P/R ≥ 0.98)."""
    if rule not in RULES:
        raise ValueError(rule)
    e_men = {tuple(m) for m in ensemble["mentions"]}
    e_unc = {tuple(u) for u in ensemble["uncertain"]}
    e_org = {m for m in e_men if m[3] == "ORGANIZATION"}
    persons = {m for m in e_men if m[3] == "PERSON"}
    p_org = {tuple(m) for m in pipeline if m[3] == "ORGANIZATION"}
    e_any = _index(e_org | {(*u, "?") for u in e_unc})
    p_index = _index(p_org)
    if rule == "ensemble":
        org, unc = e_org, set(e_unc)
    elif rule == "pipeline":
        org = p_org
        unc = {m[:3] for m in e_org if not _hit(m, p_index)} | {u for u in e_unc if not _hit((*u, "?"), p_index)}
    elif rule == "agree":
        org = {m for m in p_org if _hit(m, e_any)}
        unc = ({m[:3] for m in p_org - org} | {m[:3] for m in e_org if not _hit(m, p_index)}
               | {u for u in e_unc if not _hit((*u, "?"), p_index)})
    else:  # union: pipeline spans, plus ensemble spans the pipeline did not cover
        org = p_org | {m for m in e_org if not _hit(m, p_index)}
        unc = {u for u in e_unc if not _hit((*u, "?"), _index(org))}
    accepted = set(ai.flat(org | persons))
    accepted_index = _index(accepted)
    # An uncertain region never overlaps an accepted mention (the mention is supervision, QR-02).
    regions = sorted(u for u in unc if not _hit((*u, "?"), accepted_index))
    merged = []
    for i, s, e in regions:
        if merged and merged[-1][0] == i and s <= merged[-1][2]:
            merged[-1] = (i, merged[-1][1], max(merged[-1][2], e))
        else:
            merged.append((i, s, e))
    return accepted, set(merged)


def supervision_quality(gold: set, accepted: set, uncertain: set) -> dict:
    """Agreement with the reference plus what training would learn: reference organizations taught
    as negatives (neither accepted nor masked) and accepted spans without a reference organization."""
    keyed_gold = {(f"{d}:{m[0]}", *m[1:]) for d, ms in gold.items() for m in ms}
    keyed_pred = {(f"{d}:{m[0]}", *m[1:]) for d, ms in accepted.items() for m in ms}
    quality = ai.score(keyed_gold, keyed_pred)
    negatives = masked = disputed = supported = 0
    for d, ms in gold.items():
        acc = _index(m for m in accepted[d] if m[3] == "ORGANIZATION")
        unc = _index({(*u, "?") for u in uncertain[d]})
        organizations = _index(m for m in ms if m[3] == "ORGANIZATION")
        disputed += len(uncertain[d])
        supported += sum(_hit(u, organizations) for u in uncertain[d])
        for m in ms:
            if m[3] != "ORGANIZATION" or _hit(m, acc):
                continue
            if _hit(m, unc):
                masked += 1
            else:
                negatives += 1
    total = sum(1 for ms in gold.values() for m in ms if m[3] == "ORGANIZATION")
    quality["ORGANIZATION"]["missed_masked"] = masked
    quality["ORGANIZATION"]["uncertain_with_gold_overlap"] = supported
    quality["ORGANIZATION"]["false_negative_supervision"] = negatives
    quality["ORGANIZATION"]["false_negative_supervision_rate"] = round(negatives / total, 4) if total else None
    quality["uncertain_regions"] = disputed
    return quality


# --- passes ------------------------------------------------------------------------------------

def pipeline_pass(documents: list[dict]) -> list[list]:
    """Protected PERSON/ORGANIZATION spans of the shipped application path per document."""
    import doc_quality as dq
    from privacyguard.detection import Detector
    from privacyguard.ingestion import analyze_document
    from privacyguard.policies import Action, PolicyEngine, Profile

    engine = PolicyEngine(Detector())
    out = []
    for doc in documents:
        ir = dq._build_document_ir(doc["document_id"], doc["segments"])
        analysis = analyze_document(ir, access_granted=True, profile=Profile.FINANCIAL_ANALYSIS, engine=engine)
        spans = []
        for i, (_, (_, decision)) in enumerate(zip(ir.elements, analysis.decisions, strict=True)):
            for span in decision.spans:
                f = span.finding
                if f.entity_type in ai.CATEGORIES and span.action in (Action.MASK, Action.TOKENIZE):
                    s, e = ai.trim(doc["segments"][i], f.start, f.end)
                    if s < e:
                        spans.append([i, s, e, f.entity_type])
        out.append(sorted(set(map(tuple, spans))))
    return out


def ensemble_pass(documents: list[dict], batch_size: int = 16) -> list[dict]:
    """ai-annotation-v3 KazNERD ensemble (2-of-3, single lower-case words dropped), as in h7_annotate_v3."""
    from huggingface_hub import snapshot_download

    import h7_annotate_v3 as h7
    import teacher_ft

    specs = teacher_ft.annotation_specs(ENSEMBLE_TEACHERS)
    passes = {}
    for model_id in ENSEMBLE_TEACHERS:
        path = snapshot_download(specs[model_id]["repo"], revision=specs[model_id]["revision"])
        passes[model_id] = h7.predict_docs(path, specs[model_id], documents, unglue=True, batch_size=batch_size)
    out = []
    for k, doc in enumerate(documents):
        acc, unc = ai.ensemble({m: passes[m][k] for m in passes}, need=2)
        segs = doc["segments"]
        acc = {x for x in acc if not (len(segs[x[0]][x[1]:x[2]].split()) == 1
                                      and not any(c.isupper() for c in segs[x[0]][x[1]:x[2]]))}
        out.append({"mentions": sorted(map(list, acc)), "uncertain": sorted(map(list, unc))})
    return out


def _rows(release: bytes, fmt: str) -> list[dict]:
    return [{"document_id": d.document_id, "source_group": d.source_group, "source_record": d.source_record,
             "source_sha256": d.source_sha256, "domain": d.domain, "language": d.language,
             "segments": [s.text for s in d.segments],
             "mentions": [list(m[:4]) for m in d.mentions], "uncertain": [list(u) for u in d.uncertain]}
            for d in annotation.release_rows(release, fmt)]


def cmd_passes(args) -> int:
    started = time.time()
    if args.documents.endswith(".jsonl") and Path(args.documents).is_file():
        # A verified raw ensemble release of these documents (the ai-annotation-v3 output itself).
        data = Path(args.documents).read_bytes()
        if annotation.digest(data) != args.expect_sha256:
            raise SystemExit("raw ensemble release digest mismatch")
        rows = _rows(data, annotation.AI_FORMAT)
        ensembles = [{"mentions": r["mentions"], "uncertain": r["uncertain"]} for r in rows]
        source = {"raw_release_sha256": annotation.digest(data)}
    else:
        from privacyguard.storage import CloudStorage, resolve_storage_root

        item = {d["id"]: d for d in real_data.load_registry()["datasets"]}[args.documents]
        data = real_data.fetch(item, None, storage=CloudStorage(resolve_storage_root(None, repo_root=ROOT)))
        rows = _rows(data, item["format"])
        ensembles = ensemble_pass(rows, args.batch_size)
        source = {"dataset": item["id"], "sha256": item["sha256"]}
    pipelines = pipeline_pass(rows)
    with open(args.out, "w", encoding="utf-8", newline="\n") as handle:
        for row, ens, pipe in zip(rows, ensembles, pipelines, strict=True):
            document = {k: row[k] for k in ("document_id", "source_group", "source_record", "source_sha256",
                                            "domain", "language", "segments")}
            handle.write(json.dumps({"document": document, "ensemble": ens, "pipeline": pipe},
                                    ensure_ascii=False) + "\n")
    print(json.dumps({"documents": len(rows), **source, "seconds": round(time.time() - started, 1)}))
    return 0


def _read_passes(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _versions() -> dict:
    from privacyguard.detection_ner import MODEL_SHA256, ORG_MODEL_SHA256
    from privacyguard.policies import POLICY_VERSION

    return {"policy": POLICY_VERSION, "ner_kk_sha256": MODEL_SHA256, "ner_org_sha256": ORG_MODEL_SHA256,
            "git": real_data.git_state()}


def select_rule(results: dict) -> str | None:
    eligible = []
    for rule in RULES:
        score = results[rule]["ORGANIZATION"]
        rate = score["false_negative_supervision_rate"]
        if (rate is not None and rate <= GATE["false_negative_supervision"]
                and (score["overlap"]["precision"] or 0) >= GATE["overlap_precision"]):
            eligible.append(rule)
    return max(eligible, key=lambda r: (results[r]["ORGANIZATION"]["exact"]["f1"] or 0, r), default=None)


def cmd_calibrate(args) -> int:
    from privacyguard.storage import CloudStorage, resolve_storage_root

    item = {d["id"]: d for d in real_data.load_registry()["datasets"]}[args.reference]
    if item.get("role") != "reference" or "development" not in item.get("domain", "") + item["id"] and "dev" not in item["id"]:
        raise SystemExit("calibration uses a development reference only")
    data = real_data.fetch(item, None, storage=CloudStorage(resolve_storage_root(None, repo_root=ROOT)))
    reference = {d.document_id: d for d in annotation.release_rows(data, item["format"])}
    passes = _read_passes(args.passes)
    if len(passes) != len(reference) or {p["document"]["document_id"] for p in passes} != set(reference):
        raise SystemExit("passes do not cover exactly the reference documents")
    gold = {}
    for p in passes:
        ref = reference[p["document"]["document_id"]]
        if [s.text for s in ref.segments] != p["document"]["segments"]:
            raise SystemExit("reference text differs from the passes")
        gold[ref.document_id] = {tuple(m[:4]) for m in ref.mentions}
    results = {}
    for rule in RULES:
        accepted, uncertain = {}, {}
        for p in passes:
            a, u = combine(rule, p["ensemble"], [tuple(m) for m in p["pipeline"]])
            accepted[p["document"]["document_id"]], uncertain[p["document"]["document_id"]] = a, u
        results[rule] = supervision_quality(gold, accepted, uncertain)
    chosen = select_rule(results)
    receipt = {"protocol": PROTOCOL, "stage": "calibrate", "gate": GATE,
               "selection": "highest exact ORGANIZATION F1 among rules passing the gate",
               "reference": {"id": item["id"], "sha256": item["sha256"], "documents": len(reference),
                             "evidence": "R2 development reference (single-agent self-verified)"},
               "passes_sha256": hashlib.sha256(args.passes.read_bytes()).hexdigest(),
               "teachers": {"ensemble": list(ENSEMBLE_TEACHERS), "pipeline": PIPELINE_TEACHER},
               "versions": _versions(), "rules": results, "chosen_rule": chosen,
               "training_gate_passed": chosen is not None,
               "python": platform.python_version()}
    args.receipt.parent.mkdir(parents=True, exist_ok=True)
    args.receipt.write_text(json.dumps(receipt, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({r: {"exact_f1": results[r]["ORGANIZATION"]["exact"]["f1"],
                          "overlap_p": results[r]["ORGANIZATION"]["overlap"]["precision"],
                          "overlap_r": results[r]["ORGANIZATION"]["overlap"]["recall"],
                          "fn_sup": results[r]["ORGANIZATION"]["false_negative_supervision_rate"]} for r in RULES}
                     | {"chosen": chosen}, indent=1))
    return 0


def verify_training_source(passes, item, data):
    """Reannotation must preserve the entire registered training cohort and its source groups."""
    if (item.get("role") != "training" or item.get("format") != annotation.AI_FORMAT
            or item.get("language") != "kk" or item.get("sha256") != annotation.digest(data)):
        raise SystemExit("expected a pinned Kazakh AI training release")
    expected = {}
    for row in _rows(data, item["format"]):
        row.pop("mentions")
        row.pop("uncertain")
        expected[row["document_id"]] = row
    if not expected or len(passes) != len(expected):
        raise SystemExit("training cohort size mismatch")
    for entry in passes:
        doc = entry["document"]
        if expected.pop(doc["document_id"], None) != doc:
            raise SystemExit("training source or partition mismatch")


def cmd_annotate(args) -> int:
    from privacyguard.storage import CloudStorage, resolve_storage_root
    import teacher_ft

    calibration = json.loads(args.calibration.read_text(encoding="utf-8"))
    if (calibration.get("protocol") != PROTOCOL or calibration.get("stage") != "calibrate"
            or calibration.get("training_gate_passed") is not True or calibration.get("gate") != GATE):
        raise SystemExit("the consensus rule did not pass its calibration gate")
    rule = calibration["chosen_rule"]
    if not rule or rule != select_rule(calibration["rules"]):
        raise SystemExit("invalid calibrated rule")
    versions = _versions()
    if any(calibration["versions"].get(k) != versions[k] for k in ("policy", "ner_kk_sha256", "ner_org_sha256")):
        raise SystemExit("the pipeline teacher changed after calibration")
    if hashlib.sha256(args.passes.read_bytes()).hexdigest() == calibration["passes_sha256"]:
        raise SystemExit("calibration passes cannot become training labels")
    passes = _read_passes(args.passes)
    item = {d["id"]: d for d in real_data.load_registry()["datasets"]}.get(args.training_source)
    if not item or item.get("role") != "training":
        raise SystemExit("a registered training source is required")
    data = real_data.fetch(item, None, storage=CloudStorage(resolve_storage_root(None, repo_root=ROOT)))
    verify_training_source(passes, item, data)
    lines = []
    for p in passes:
        row = p["document"]
        accepted, uncertain = combine(rule, p["ensemble"], [tuple(m) for m in p["pipeline"]])
        links = teacher_ft.link_people(row, accepted)
        lines.append(annotation.encode(ai.release_line(row, accepted, links, annotation.AI_FORMAT, uncertain)))
    release = b"".join(lines)
    documents = list(annotation.release_rows(release, annotation.AI_FORMAT))
    args.out.write_bytes(release)
    receipt = {"protocol": PROTOCOL, "stage": "annotate", "rule": rule,
               "training_source": {"id": item["id"], "sha256": item["sha256"]},
               "calibration_sha256": ai.fingerprint(calibration),
               "passes_sha256": hashlib.sha256(args.passes.read_bytes()).hexdigest(),
               "release": {"sha256": annotation.digest(release), "documents": len(documents),
                           "segments": sum(len(d.segments) for d in documents),
                           "mentions": dict(sorted(Counter(m[3] for d in documents for m in d.mentions).items())),
                           "uncertain_regions": sum(len(d.uncertain) for d in documents),
                           "domains": dict(sorted(Counter(d.domain for d in documents).items()))},
               "versions": _versions()}
    args.receipt.parent.mkdir(parents=True, exist_ok=True)
    args.receipt.write_text(json.dumps(receipt, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(receipt["release"], indent=1))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("passes")
    p.add_argument("--documents", required=True, help="registered document dataset id, or a raw ensemble release")
    p.add_argument("--expect-sha256")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--batch-size", type=int, default=16)
    c = sub.add_parser("calibrate")
    c.add_argument("--passes", type=Path, required=True)
    c.add_argument("--reference", required=True)
    c.add_argument("--receipt", type=Path, required=True)
    a = sub.add_parser("annotate")
    a.add_argument("--training-source")
    a.add_argument("--passes", type=Path, required=True)
    a.add_argument("--calibration", type=Path, required=True)
    a.add_argument("--out", type=Path, required=True)
    a.add_argument("--receipt", type=Path, required=True)
    args = parser.parse_args(argv)
    for attribute in ("out", "passes"):
        path = getattr(args, attribute, None)
        if isinstance(path, Path) and path.resolve().is_relative_to(ROOT):
            raise SystemExit("private passes and releases stay outside the repository (QR-04)")
    return {"passes": cmd_passes, "calibrate": cmd_calibrate, "annotate": cmd_annotate}[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())

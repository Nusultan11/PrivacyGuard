"""Evaluate deterministic PrivacyGuard recognizers on real human-annotated corpora (QR-05).

    python evaluation/eval_deterministic.py --cache DIR --output FILE [--packaged]

Uses already-admitted, real, human-annotated public corpora whose publisher annotations include
categories beyond PERSON/ORGANIZATION:
  - KazNERD (`kaznerd-test`, CC BY 4.0):
      * `CONTACT` -> PHONE_NUMBER / EMAIL_ADDRESS / ADDRESS / URL-shaped contact spans
      * `MONEY`   -> COMMERCIAL_AMOUNT (diagnostic monetary-value overlap)
  - TAB-ECHR (`tab-echr-test`, MIT):
      * `CODE`    -> CASE_NUMBER / DOCUMENT_NUMBER / KZ_IDENTIFIER / IBAN_CODE / CREDIT_CARD / RU_* IDs
  - `--development`: `tab-echr-dev` CODE only, the part the CASE_NUMBER rules were designed on.
  - `--packaged`: check interactions with the shipped name recognizers on the same
    previously reported samples. No selection or independent model qualification.

Reports precision, recall, F1 (exact & overlap), Wilson 95% CIs, fully-protected rate, and
document-level leakage metrics — aggregate counts only, zero text (QR-04).
"""

import argparse
import json
import platform
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))

import real_data  # noqa: E402
from privacyguard.detection import Detector  # noqa: E402
from privacyguard.policies import POLICY_VERSION, PolicyEngine  # noqa: E402


_CODE_CATEGORIES = ("CASE_NUMBER", "DOCUMENT_NUMBER", "KZ_IIN", "KZ_BIN", "KZ_IDENTIFIER", "IBAN_CODE", "CREDIT_CARD",
                    "RU_INN", "RU_OGRN", "RU_SNILS", "RU_BIK", "RU_BANK_ACCOUNT")
SUITES = (
    {
        "name": "kaznerd-test/CONTACT",
        "dataset_id": "kaznerd-test",
        "gold_labels": ("CONTACT",),
        "detector_categories": ("PHONE_NUMBER", "EMAIL_ADDRESS", "ADDRESS"),
        "note": "KazNERD CONTACT spans mix phones, emails, postal addresses, and web handles/URLs; measures deterministic contact coverage.",
    },
    {
        "name": "kaznerd-test/MONEY",
        "dataset_id": "kaznerd-test",
        "gold_labels": ("MONEY",),
        "detector_categories": ("COMMERCIAL_AMOUNT",),
        "note": "KazNERD MONEY spans include all public monetary figures, whereas COMMERCIAL_AMOUNT targets contractual/commercial amounts (recall diagnostic).",
    },
    {
        "name": "tab-echr-test/CODE",
        "dataset_id": "tab-echr-test",
        "gold_labels": ("CODE",),
        "detector_categories": _CODE_CATEGORIES,
        "note": "TAB-ECHR CODE spans cover court application numbers and legal reference codes.",
    },
)
# Development suites design rules (selection evidence only, never quality evidence).
DEVELOPMENT_SUITES = (
    {
        "name": "tab-echr-dev/CODE",
        "dataset_id": "tab-echr-dev",
        "gold_labels": ("CODE",),
        "detector_categories": _CODE_CATEGORIES,
        "note": "Development part used to design the CASE_NUMBER rules (detection.v20).",
    },
)


def evaluate_suite(suite: dict, registry: dict, cache: Path, detector: Detector, storage=None) -> dict:
    item = next(d for d in registry["datasets"] if d["id"] == suite["dataset_id"])
    data = real_data.fetch(item, cache, storage=storage)
    samples = real_data.dataset_samples(item, data, None)
    gold_labels = set(suite["gold_labels"])
    det_cats = set(suite["detector_categories"])
    counts = Counter()
    outcome = Counter()
    engine = PolicyEngine(detector)
    shapes = defaultdict(Counter)
    docs_with_gold = docs_zero_leak = 0
    started = time.perf_counter()
    for text, spans in samples:
        if spans is None:
            continue
        truth = {(s, e) for s, e, lbl in spans if lbl in gold_labels}
        findings = real_data.pipeline_findings(text, engine, "mixed", outcome)
        counts["characters"] += len(text)
        pred = {(f.start, f.end) for f in findings if f.entity_type in det_cats}
        counts["samples"] += 1
        counts["gold"] += len(truth)
        counts["predicted"] += len(pred)
        counts["exact"] += len(truth & pred)
        ov_found = sum(1 for s, e in truth if any(ps < e and s < pe for ps, pe in pred))
        ov_corr = sum(1 for ps, pe in pred if any(ps < e and s < pe for s, e in truth))
        protection = real_data._SpanIndex([(f.start, f.end) for f in findings])
        repeated = defaultdict(list)
        covered = 0
        for s, e in truth:
            full = protection.covers(s, e)
            covered += full
            value = text[s:e]
            digits = sum(c.isdigit() for c in value)
            counts["short_numbers"] += 0 < digits <= 4
            counts["slash_codes"] += "/" in value and digits in (6, 7)
            shape = ("at_sign" if "@" in value else "url" if "://" in value else
                     "digits_and_letters" if any(c.isalpha() for c in value) and any(c.isdigit() for c in value)
                     else "numeric" if any(c.isdigit() for c in value) else "other")
            shapes[shape]["gold"] += 1
            shapes[shape]["full" if full else "partial" if protection.overlaps(s, e) else "missed"] += 1
            repeated[value.casefold()].append(full)
        for flags in repeated.values():
            if len(flags) > 1:
                counts["groups"] += 1
                counts["inconsistent"] += any(flags) and not all(flags)
                counts["all_protected"] += all(flags)
        counts["overlap_found"] += ov_found
        counts["overlap_correct"] += ov_corr
        counts["covered"] += covered
        if truth:
            docs_with_gold += 1
            if covered == len(truth):
                docs_zero_leak += 1
    p = counts["overlap_correct"] / counts["predicted"] if counts["predicted"] else None
    r = counts["overlap_found"] / counts["gold"] if counts["gold"] else None
    ep = counts["exact"] / counts["predicted"] if counts["predicted"] else None
    er = counts["exact"] / counts["gold"] if counts["gold"] else None
    return {
        "suite": suite["name"],
        "dataset": item["id"],
        "sha256": item["sha256"],
        "part": item["role"],
        "evidence": real_data.evidence(item),
        "language": item["language"],
        "gold_labels": list(suite["gold_labels"]),
        "detector_categories": list(suite["detector_categories"]),
        "note": suite["note"],
        "samples": counts["samples"],
        "gold": counts["gold"],
        "predicted": counts["predicted"],
        "overlap": {
            "precision": real_data._round(p),
            "recall": real_data._round(r),
            "f1": real_data._round(real_data._f1(p, r)),
        },
        "exact": {
            "precision": real_data._round(ep),
            "recall": real_data._round(er),
            "f1": real_data._round(real_data._f1(ep, er)),
        },
        "protected_fully": real_data._round(counts["covered"] / counts["gold"]) if counts["gold"] else None,
        "documents_with_gold": docs_with_gold,
        "residual_mentions": counts["gold"] - counts["covered"],
        "document_leakage_rate": real_data._round(1 - docs_zero_leak / docs_with_gold) if docs_with_gold else None,
        "unmatched_predictions_per_1k_chars": real_data._round(
            1000 * (counts["predicted"] - counts["overlap_correct"]) / counts["characters"]
        ) if counts["characters"] else None,
        "repeated_surfaces": {k: counts[k] for k in ("groups", "inconsistent", "all_protected")},
        "shape_diagnostics": dict(shapes),
        "one_to_four_digits": counts["short_numbers"],
        "six_or_seven_digits_with_slash": counts["slash_codes"],
        "pipeline_outcomes": dict(outcome),
        "document_zero_leakage_rate": real_data._round(docs_zero_leak / docs_with_gold) if docs_with_gold else None,
        "wilson_95ci": {
            "exact_precision": real_data.wilson(counts["exact"], counts["predicted"]),
            "exact_recall": real_data.wilson(counts["exact"], counts["gold"]),
            "document_leakage": real_data.wilson(docs_with_gold - docs_zero_leak, docs_with_gold),
            "overlap_precision": real_data.wilson(counts["overlap_correct"], counts["predicted"]),
            "overlap_recall": real_data.wilson(counts["overlap_found"], counts["gold"]),
            "protected_fully": real_data.wilson(counts["covered"], counts["gold"]),
        },
        "seconds": round(time.perf_counter() - started, 2),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--development", action="store_true", help="development suites only (rule design)")
    parser.add_argument("--packaged", action="store_true", help="include the packaged name recognizers")
    args = parser.parse_args()
    registry = real_data.load_registry()
    detector = Detector() if args.packaged else Detector(ner_model=None)
    suites = DEVELOPMENT_SUITES if args.development else SUITES
    from privacyguard.storage import CloudStorage, resolve_storage_root

    root = resolve_storage_root(None, repo_root=ROOT)
    storage = CloudStorage(root) if root is not None else None
    results = [evaluate_suite(suite, registry, args.cache, detector, storage) for suite in suites]
    report = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "policy": POLICY_VERSION,
        "privacyguard": real_data.__version__, "git": real_data.git_state(),
        "python": platform.python_version(), "platform": platform.platform(),
        "rule_inventory_sha256": real_data.rule_inventory(),
        "command": "python evaluation/eval_deterministic.py --cache CACHE --output OUTPUT"
                   + (" --development" if args.development else "") + (" --packaged" if args.packaged else ""),
        "pipeline": "document",
        "method": (("Packaged" if args.packaged else "Rules-only") +
                   " diagnostic on previously reported human labels. One original sample per "
                   "document. Full protection includes all masked categories. Label families are proxies. "
                   "Unmatched predictions may be outside publisher scope. No QR-06 or independence claim."),
        "mode": "packaged" if args.packaged else "rules_only",
        "results": results,
    }
    if args.packaged:
        from privacyguard.detection_ner import packaged_model

        report["model_sha256"] = [model.sha256 for model in packaged_model()]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

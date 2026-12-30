"""V29 baseline diagnosis: V28 limitations, masked-vs-tuned root cause, and corpus consolidation audit."""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import v28
import v29

ROOT = Path(__file__).resolve().parents[1]
V28_DIR = ROOT / "docs/quality/ml/v28-20261230"


def diagnose(out_path: Path) -> dict:
    v29.verify("e5-small", include_partial=True)
    v29.verify("xlmr-base", include_partial=True)

    # 1. Verify V28 masked-vs-tuned root cause from committed receipts & V24 corpus
    v28_tune = v29.read(V28_DIR / "tune.json")
    v28_follow_probes = v29.read(V28_DIR / "follow-probes.json")
    v28_inst1 = v29.read(V28_DIR / "installed.json")
    v28_inst2 = v29.read(V28_DIR / "follow-installed.json")
    v28_files = v29.read(V28_DIR / "follow-results.json")

    masked_vs_tuned = {}
    for cell_name in ("v27", "extension", "kk-v16-biz-dev-ai-20261222", "kaznerd-valid", "tab-echr-dev", "factrueval-2016", "mixed_script"):
        arms = v28_follow_probes["cells"][cell_name]["arms"]
        masked_vs_tuned[cell_name] = {
            cat: {
                "continued_exact_f1": arms["continued"].get(cat, {}).get("exact_f1"),
                "tuned_exact_f1": arms["tuned"].get(cat, {}).get("exact_f1"),
                "masked_exact_f1": arms["masked"].get(cat, {}).get("exact_f1"),
                "tuned_fp": arms["tuned"].get(cat, {}).get("fp"),
                "masked_fp": arms["masked"].get(cat, {}).get("fp"),
                "tuned_boundary": arms["tuned"].get(cat, {}).get("boundary"),
                "masked_boundary": arms["masked"].get(cat, {}).get("boundary"),
            }
            for cat in ("ORGANIZATION", "PERSON")
            if cat in arms["tuned"]
        }

    # Check exact negative-row ratio in V28's tuned control vs masked extra rows
    v28_rows, _ = v28.select(True)
    kk_biz_clean = [r for r in v28_rows if r["dataset"] == "kk-v16-biz-train-ai-v2"]
    kk_biz_clean_neg = sum(1 for r in kk_biz_clean if not r["spans"])
    v28_masked_partial = v28_tune["partial"]

    # 2. Audit V29 corpus profiles vs V28
    profiles = {}
    dev_rows, _ = v29.select_dev()
    dev_hashes = {v29.digest(r["text"]) for r in dev_rows}

    for prof in ("v28", "v29_complete", "v29_partial"):
        rows, counts = v29.select_v29(profile=prof)
        train_hashes = {v29.digest(r["text"]) for r in rows}
        v29.require(len(train_hashes) == len(rows), f"DUP:{prof}")
        v29.require(not (train_hashes & dev_hashes), f"DEV_OVERLAP:{prof}")
        totals = Counter()
        for k, c in counts.items():
            totals["distinct_rows"] += c["used"]
            totals["unknown_rows"] += c.get("unknown_used", 0)
            totals["partial_rows"] += c["used"] if c.get("partial") else 0
            totals["negative_rows"] += c.get("negative", 0)
            for lab in v29.LABELS:
                totals[lab] += c.get(lab, 0)
            totals["long_org"] += c.get("long_org", 0)
            rep = v29.V29_COMPLETE_REPEATS.get(k, 1) if prof != "v28" else (2 if k == "kk-v15-train-ai-v2" else 4 if k == "kk-v16-biz-train-ai-v2" else 1)
            totals["draws_per_epoch"] += c["used"] * rep
        profiles[prof] = {
            "totals": dict(totals),
            "sources": counts,
        }

    # 3. Summarize V28 vs V20 installed gap
    gap_files = {}
    for key in ("all/ALL", "all/ORGANIZATION", "all/PERSON",
                "cap-us-court-r2-dev-20261214/en/ORGANIZATION", "cap-us-court-r2-dev-20261214/en/PERSON",
                "kk-fresh-dev-r2-20261217/kk/ORGANIZATION", "kk-fresh-dev-r2-20261217/kk/PERSON",
                "ru-admin-reselect-20261202/ru/ORGANIZATION", "ru-admin-reselect-20261202/ru/PERSON"):
        entry = v28_files["panels"]["history"]["base"][key]
        gap_files[key] = {
            "gold": entry["base"]["gold"],
            "v20_full": entry["base"]["full"],
            "v28_full": entry["candidate"]["full"],
            "v20_exact_f1": entry["paired"]["base"]["exact_f1"],
            "v28_exact_f1": entry["paired"]["candidate"]["exact_f1"],
            "v20_fp": entry["base"]["fp"],
            "v28_fp": entry["candidate"]["fp"],
            "v20_boundary": entry["base"]["boundary"],
            "v28_boundary": entry["candidate"]["boundary"],
            "v20_miss": entry["base"]["miss"],
            "v28_miss": entry["candidate"]["miss"],
        }

    report = {
        "schema": "privacyguard.v29_diag.v1",
        "v28_masked_root_cause": {
            "kk_biz_clean_rows": len(kk_biz_clean),
            "kk_biz_clean_negative_rows": kk_biz_clean_neg,
            "kk_biz_clean_negative_share": round(kk_biz_clean_neg / len(kk_biz_clean), 4),
            "v28_masked_used_rows": v28_masked_partial["used"],
            "v28_masked_dropped_no_positive_rows": v28_masked_partial["no_positive"],
            "v28_masked_negative_share": 0.0,
            "v28_positive_class_weight": 4.0,
            "v28_threshold": 0.0,
            "v28_exported_follow_arm": "masked (last loop variable in v28_follow.py, trailing tuned on v27 ORG 0.6756 vs 0.6881)",
            "masked_vs_tuned": masked_vs_tuned,
        },
        "v28_vs_v20_file_gap": gap_files,
        "corpus_profiles": profiles,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    for prof, data in profiles.items():
        print(prof, data["totals"], flush=True)
    return report


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / ".pg-v29-20261230/diag.json"
    diagnose(out)

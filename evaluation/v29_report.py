"""Publish aggregate-only V29 receipts (QR-04, QR-11) and print per-language/paired bootstrap tables."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import provenance as pv
import v29 as v

ARMS_ALL = ("e5-12l-v28data", "e5-12l-scale", "e5-12l-partial", "e5-12l-distill", "xlmr-12l-scale")
ARMS_EXPORTED = ("e5-12l-partial", "e5-12l-distill", "xlmr-12l-scale")
ARMS_LOAD = ("e5-12l-distill", "xlmr-12l-scale")


def _write_json(path: Path, obj: dict) -> None:
    path.write_bytes(
        json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")).encode("utf-8")
        + b"\n"
    )


def publish(root: Path, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    scripts = {p.name: pv.file_sha256(p) for p in sorted(Path(__file__).parent.glob("v29*.py"))}

    # 1. diag.json
    diag = v.read(root / "diag.json")
    _write_json(out / "diag.json", diag)

    # 2. train.json
    train = v.read(root / "train_manifest.json")
    train["scripts"] = scripts
    _write_json(out / "train.json", train)

    # 3. teacher.json
    teacher = v.read(root / "teachers/v20_spans.meta.json")
    _write_json(out / "teacher.json", teacher)

    # 4. dev.json
    dev = {"arms": {arm: v.read(root / "dev" / f"{arm}.json") for arm in ARMS_ALL}}
    _write_json(out / "dev.json", dev)

    # 5. export.json
    export = {"arms": {arm: v.read(root / "exports" / arm / "export.json") for arm in ARMS_EXPORTED}}
    _write_json(out / "export.json", export)

    # 6. installed.json
    installed = {"arms": {arm: v.read(root / "eval" / arm / "installed.json") for arm in ARMS_EXPORTED}}
    _write_json(out / "installed.json", installed)

    # 7. results.json
    results = {
        "qualification": "NOT_EVALUATED",
        "scripts": scripts,
        "arms": {arm: v.read(root / "eval" / arm / "results.json") for arm in ARMS_EXPORTED},
    }
    _write_json(out / "results.json", results)

    # 8. load.json
    load = {
        "qualification": "NOT_EVALUATED",
        "arms": {arm: v.read(root / "eval" / arm / "load.json") for arm in ARMS_LOAD},
    }
    _write_json(out / "load.json", load)

    # Print crisp tables for README & STATE
    print("=== PER-LANGUAGE HISTORY FILE PRIVACY (48 FILES) ===")
    for arm in ARMS_EXPORTED:
        hb = results["arms"][arm]["panels"]["history"]["base"]
        print(f"\n--- {arm} ---")
        for key in (
            "all/ALL",
            "all/ORGANIZATION",
            "all/PERSON",
            "kk-fresh-dev-r2-20261217/kk/ORGANIZATION",
            "kk-fresh-dev-r2-20261217/kk/PERSON",
            "ru-admin-reselect-20261202/ru/ORGANIZATION",
            "ru-admin-reselect-20261202/ru/PERSON",
            "cap-us-court-r2-dev-20261214/en/ORGANIZATION",
            "cap-us-court-r2-dev-20261214/en/PERSON",
        ):
            c = hb[key]["candidate"]
            b = hb[key]["base"]
            p = hb[key]["paired"]
            ci_full = p["protected_fully_difference_95ci"]
            ci_ef1 = p["exact_f1_difference_95ci"]
            print(
                f"  {key:44s} g={b['gold']:3d} | cand full={c['full']:3d} exF1={p['candidate']['exact_f1']:.4f} fp={c['fp']:3d} "
                f"| V20 full={b['full']:3d} exF1={p['base']['exact_f1']:.4f} fp={b['fp']:3d} "
                f"| dFull_CI=[{ci_full[0]*100:+.2f},{ci_full[1]*100:+.2f}] dExF1_CI=[{ci_ef1[0]*100:+.2f},{ci_ef1[1]*100:+.2f}]"
            )
        ext = results["arms"][arm]["panels"]["extension"]["base"]
        print(
            f"  EXTENSION (6 files): ALL full={ext['all/ALL']['candidate']['full']}/79 (V20={ext['all/ALL']['base']['full']}) "
            f"ORG={ext['all/ORGANIZATION']['candidate']['full']}/47 (V20={ext['all/ORGANIZATION']['base']['full']}) "
            f"PER={ext['all/PERSON']['candidate']['full']}/32 (V20={ext['all/PERSON']['base']['full']}) "
            f"restore={results['arms'][arm]['panels']['extension']['restore']}"
        )

    print("\n=== PAIRED VS V28 MASKED (48 HISTORY FILES) ===")
    for arm in ARMS_EXPORTED:
        hv = results["arms"][arm]["panels"]["history"]["v28_masked"]
        p_all = hv["all/ALL"]["paired"]
        p_org = hv["all/ORGANIZATION"]["paired"]
        print(
            f"  {arm:16s} vs V28: ALL dFull_CI={p_all['protected_fully_difference_95ci']} "
            f"ORG dExF1_CI={p_org['exact_f1_difference_95ci']} "
            f"clean_CI={p_all['document_zero_leakage_difference_95ci']}"
        )

    print("\n=== E4 LOAD MEDIANS ===")
    for arm in ARMS_LOAD:
        m = load["arms"][arm]["medians"]
        print(f"  {arm:16s} cand={m['candidate']} | base={m['base']}")


if __name__ == "__main__":
    publish(Path(sys.argv[1]), Path(sys.argv[2]))

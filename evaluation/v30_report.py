"""Publish aggregate-only V30 receipts (QR-04, QR-11) and print Pareto-frontier & paired bootstrap tables."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import provenance as pv
import v30 as v

ARMS_ALL = (
    "xlmr-12l-v30-partial",
    "xlmr-12l-v30-distill",
    "e5-12l-v30-cal",
    "e5-12l-v30-kd",
    "e5-12l-v30-kd2",
    "e5-12l-v30-xlmrkd",
    "e5-8l-v30-kd",
)
ARMS_FINAL = ("xlmr-12l-v30-partial", "e5-12l-v30-xlmrkd", "e5-8l-v30-kd")
VARIANT = "pruned_int8_fp16"


def _write_json(path: Path, obj: dict) -> None:
    path.write_bytes(
        json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")).encode("utf-8")
        + b"\n"
    )


def publish(root: Path, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    scripts = {p.name: pv.file_sha256(p) for p in sorted(Path(__file__).parent.glob("v30*.py"))}

    # 1. diag.json
    diag = v.read(root / "diag.json")
    _write_json(out / "diag.json", diag)

    # 2. train.json
    train = v.read(root / "train_manifest.json")
    train["scripts"] = scripts
    _write_json(out / "train.json", train)

    # 3. soft_teacher.json
    soft_meta = v.read(root / "teachers/xlmr_v30_soft.meta.json")
    _write_json(out / "soft_teacher.json", soft_meta)

    # 4. dev.json
    dev = {"arms": {arm: v.read(root / "dev" / f"{arm}.json") for arm in ARMS_ALL if (root / "dev" / f"{arm}.json").is_file()}}
    _write_json(out / "dev.json", dev)

    # 5. export.json
    export = {"arms": {arm: v.read(root / "exports" / arm / "export.json") for arm in ARMS_FINAL}}
    _write_json(out / "export.json", export)

    # 6. installed.json
    installed = {
        "variant": VARIANT,
        "arms": {arm: v.read(root / "eval" / f"{arm}__{VARIANT}" / "installed.json") for arm in ARMS_FINAL},
    }
    _write_json(out / "installed.json", installed)

    # 7. results.json
    results = {
        "qualification": "NOT_EVALUATED",
        "variant": VARIANT,
        "scripts": scripts,
        "arms": {arm: v.read(root / "eval" / f"{arm}__{VARIANT}" / "results.json") for arm in ARMS_FINAL},
    }
    _write_json(out / "results.json", results)

    # 8. load.json
    load = {
        "qualification": "NOT_EVALUATED",
        "variant": VARIANT,
        "arms": {arm: v.read(root / "eval" / f"{arm}__{VARIANT}" / "load.json") for arm in ARMS_FINAL},
    }
    _write_json(out / "load.json", load)

    print("=== V30 PER-LANGUAGE HISTORY FILE PRIVACY (48 FILES) ===")
    for arm in ARMS_FINAL:
        hb = results["arms"][arm]["panels"]["history"]["base"]
        print(f"\n--- {arm} ({VARIANT}) ---")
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
        print(
            f"  CLEAN DOCS: {hb['all/ALL']['candidate']['clean']}/47 (V20={hb['all/ALL']['base']['clean']}/47) | "
            f"restore={results['arms'][arm]['panels']['history']['restore']}"
        )
        ext = results["arms"][arm]["panels"]["extension"]["base"]
        print(
            f"  EXTENSION (6 files): ALL full={ext['all/ALL']['candidate']['full']}/79 (V20={ext['all/ALL']['base']['full']}) "
            f"ORG={ext['all/ORGANIZATION']['candidate']['full']}/47 (V20={ext['all/ORGANIZATION']['base']['full']}) "
            f"PER={ext['all/PERSON']['candidate']['full']}/32 (V20={ext['all/PERSON']['base']['full']}) "
            f"restore={results['arms'][arm]['panels']['extension']['restore']}"
        )

    print("\n=== PAIRED VS V29 BASELINES (48 HISTORY FILES) ===")
    for arm in ARMS_FINAL:
        for ref in ("v29_xlmr", "v29_e5_distill", "v28_masked"):
            hr = results["arms"][arm]["panels"]["history"][ref]
            pa = hr["all/ALL"]["paired"]
            po = hr["all/ORGANIZATION"]["paired"]
            pp = hr["all/PERSON"]["paired"]
            print(
                f"  {arm:22s} vs {ref:14s}: ALL dFull_CI={pa['protected_fully_difference_95ci']} "
                f"ORG dExF1_CI={po['exact_f1_difference_95ci']} PER dFull_CI={pp['protected_fully_difference_95ci']}"
            )

    print("\n=== E4 LOAD MEDIANS ===")
    for arm in ARMS_FINAL:
        m = load["arms"][arm]["medians"]
        mb = export["arms"][arm]["variants"][VARIANT]["mb"]
        print(
            f"  {arm:22s} size={mb:6.2f}MB | cand analyze={m['candidate']['analyze']:.3f}s "
            f"load={m['candidate']['load']:.3f}s peak={m['candidate']['peak_mb']:.1f}MB "
            f"| V20 analyze={m['base']['analyze']:.3f}s peak={m['base']['peak_mb']:.1f}MB"
        )


if __name__ == "__main__":
    publish(Path(sys.argv[1]), Path(sys.argv[2]))

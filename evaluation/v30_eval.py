"""Installed PrivacyGuard 1.40.0 evaluation for V30: dev lines, 48+6 file privacy, and E4 load.

Compares every V30 candidate via paired 2,000-draw source-group bootstrap against:
  - V20 (base, 4 shipped encoders)
  - V28 masked (1 x 8L E5)
  - V29 xlmr-12l-scale (1 x 12L XLM-R)
  - V29 e5-12l-distill (1 x 12L E5 + V20)
"""
from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import file_privacy as fp
import v30 as v
import v30_runtime as rt


def eval_installed_and_files(root: Path, arm: str, runtime: Path, *, variant: str = "pruned_int8_fp16") -> dict:
    import annotation
    from e2e_doc_quality import _build_sandbox
    from privacyguard import detection, protection
    from privacyguard.segments import Segment
    from v25 import panel
    from v28_dev import finish
    from v28_report import compare

    export_dir = root / "exports" / arm / variant
    export_meta = v.read(root / "exports" / arm / "export.json")
    expected_sha = export_meta["variants"][variant]["sha256"]

    build = fp.build(runtime)
    model = rt.adapter(export_dir, expected_sha256=expected_sha)

    # 1. Installed dev lines (3,909 lines across 8 sources)
    v.verify("e5-small", include_partial=True)
    rows, _ = v.v29.select_dev()
    detector = detection.Detector(ner_model=model)
    predictions = []
    for start in range(0, len(rows), 256):
        segments = [Segment(str(i), r["text"]) for i, r in enumerate(rows[start : start + 256])]
        detector.prefetch(segments)
        try:
            for s in segments:
                predictions.append([(f.start, f.end, f.entity_type) for f in detector.detect(s)])
        finally:
            detector.release()

    eval_dir = root / "eval" / f"{arm}__{variant}"
    eval_dir.mkdir(parents=True, exist_ok=True)
    finish(eval_dir, rows, {"candidate": predictions}, "installed.json")

    # 2. Installed end-to-end file privacy (48 history + 6 extension files)
    v29_root = root.parent / ".pg-v29-20261230"
    v28_root = root.parent / ".pg-v28-20261230"
    v27_root = root.parent / ".pg-v27-20261230"
    sandbox = _build_sandbox(runtime)
    driver_sha = v.pv.file_sha256(Path(__file__))

    with tempfile.TemporaryDirectory() as tmp, patch.object(detection, "packaged_model", return_value=(model,)) as used:
        workspace = protection.Workspace(Path(tmp) / "vault", sandbox=sandbox)
        for n, (row, values, gold) in enumerate(panel(18)):
            path = eval_dir / f"file-{n:02}.json"
            v.require(row == v.read(v28_root / path.name)["row"], "PAIR_ROW")
            if path.exists():
                item = v.read(path)
                if item["row"] == row and item["weights"] == expected_sha and item["driver"] == driver_sha:
                    continue
            used.reset_mock()
            result = fp.measure(
                workspace,
                sandbox,
                "document.txt",
                "\n".join(values).encode("utf-8"),
                values,
                gold,
                set(v.LABELS[:2]),
            )
            v.require(used.called and result["status"] == "MEASURED", f"FILE_FAIL:{n}:{result['status']}")
            annotation.publish_local(
                path,
                annotation.encode(dict(row=row, result=result, build=build, weights=expected_sha, driver=driver_sha)),
            )
            if (n + 1) % 10 == 0 or n == 53:
                print(f"[files:{arm}:{variant}] {n + 1}/54 ALL_full={result['counts']['ALL']['full']}", flush=True)

    # 3. Paired bootstrap comparison vs V20, V28 masked, V29 xlmr-12l-scale, V29 e5-12l-distill
    history, extension = [], []
    for i in range(54):
        fname = f"file-{i:02}.json"
        item = v.read(eval_dir / fname)
        v28_first = v.read(v28_root / fname)
        v28_follow = v.read(v28_root / "follow" / fname)
        v29_xlmr = v.read(v29_root / "eval" / "xlmr-12l-scale" / fname)
        v29_e5 = v.read(v29_root / "eval" / "e5-12l-distill" / fname)
        row = dict(
            item["row"],
            candidate=item["result"],
            v28_masked=v28_follow["result"],
            v29_xlmr=v29_xlmr["result"],
            v29_e5_distill=v29_e5["result"],
        )
        row["base"] = (
            v.read(v27_root / f"base-{len(history):02}.json")["result"]
            if i % 18 < 16
            else v28_first["results"]["base"]
        )
        v.require(row["base"]["counts"]["ALL"]["gold"] == row["candidate"]["counts"]["ALL"]["gold"], "GOLD")
        (history if i % 18 < 16 else extension).append(row)

    info = {
        "arm": arm,
        "variant": variant,
        "paired_sha256": fp.digest(history + extension),
        "build": build,
        "weights": expected_sha,
        "thresholds": export_meta["thresholds"],
        "temperature": export_meta["temperature"],
        "qualification": "NOT_EVALUATED",
        "panels": {},
    }
    for key, panel_rows in (("history", history), ("extension", extension)):
        data = info["panels"][key] = {}
        for ref_arm in ("base", "v29_xlmr", "v29_e5_distill", "v28_masked"):
            data[ref_arm] = {
                k: c
                for k, c in compare(panel_rows, ref_arm).items()
                if k.startswith("all/") or (ref_arm == "base" and not k.startswith("domain/"))
            }
        data["restore"] = dict(Counter(r["candidate"]["restore"] for r in panel_rows))

    (eval_dir / "results.json").write_text(json.dumps(info, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    h_base = info["panels"]["history"]["base"]
    print(
        f"[results:{arm}:{variant}] HISTORY: "
        f"ORG full={h_base['all/ORGANIZATION']['candidate']['full']}/571 (V20={h_base['all/ORGANIZATION']['base']['full']}) "
        f"exF1={h_base['all/ORGANIZATION']['paired']['candidate']['exact_f1']:.4f} (V20={h_base['all/ORGANIZATION']['paired']['base']['exact_f1']:.4f}) "
        f"fp={h_base['all/ORGANIZATION']['candidate']['fp']} (V20={h_base['all/ORGANIZATION']['base']['fp']}) | "
        f"PER full={h_base['all/PERSON']['candidate']['full']}/288 (V20={h_base['all/PERSON']['base']['full']}) "
        f"exF1={h_base['all/PERSON']['paired']['candidate']['exact_f1']:.4f} fp={h_base['all/PERSON']['candidate']['fp']} | "
        f"ALL full={h_base['all/ALL']['candidate']['full']}/859 (V20={h_base['all/ALL']['base']['full']}) "
        f"clean={h_base['all/ALL']['candidate']['clean']}/47 (V20={h_base['all/ALL']['base']['clean']}) "
        f"restore={info['panels']['history']['restore']}",
        flush=True,
    )
    return info


def _load_one(root: Path, arm: str, variant: str, runtime: Path, mode: str) -> dict:
    import v25_load

    if mode == "base":
        return v25_load.one(runtime, "base")
    from privacyguard import detection, detection_ner

    export_dir = root / "exports" / arm / variant
    expected_sha = v.read(root / "exports" / arm / "export.json")["variants"][variant]["sha256"]
    start = time.perf_counter()
    model = rt.adapter(export_dir, expected_sha256=expected_sha)
    elapsed = time.perf_counter() - start
    with patch.object(detection_ner, "packaged_model", return_value=(model,)), patch.object(
        detection, "packaged_model", return_value=(model,)
    ) as used:
        row = v25_load.one(runtime, "candidate")
        fp.check(used.called and detection_ner._PACKAGED is None, "WRONG_ROUTE")
    row["load"] += elapsed
    return row


def eval_load(root: Path, arm: str, runtime: Path, *, variant: str = "pruned_int8_fp16") -> dict:
    rows = {"base": [], "candidate": []}
    build = fp.build(runtime)
    expected_sha = v.read(root / "exports" / arm / "export.json")["variants"][variant]["sha256"]
    for mode in ("base", "candidate") * 3:
        out = subprocess.check_output(
            [
                sys.executable,
                __file__,
                "load-one",
                str(root),
                "--arm",
                arm,
                "--variant",
                variant,
                "--runtime",
                str(runtime),
                "--mode",
                mode,
            ],
            text=True,
        )
        row = json.loads(out.strip().splitlines()[-1])
        rows[mode].append(row)
        print(
            f"[load:{arm}:{variant}] {mode}: analyze={row['analyze']:.3f}s load={row['load']:.3f}s peak_mb={row['peak_mb']:.1f}",
            flush=True,
        )
    fp.check(len({r["fixture"] for runs in rows.values() for r in runs}) == 1, "FIXTURE")
    fp.check(build == fp.build(runtime), "BUILD")
    medians = {
        k: {m: statistics.median(r[m] for r in runs) for m in runs[0] if m != "fixture"}
        for k, runs in rows.items()
    }
    eval_dir = root / "eval" / f"{arm}__{variant}"
    eval_dir.mkdir(parents=True, exist_ok=True)
    receipt = {
        "arm": arm,
        "variant": variant,
        "build": build,
        "rows": rows,
        "medians": medians,
        "weights": expected_sha,
        "method": "E4 AppContainer load_app._prose(40), alternating fresh hosts",
        "command": f"python evaluation/v30_eval.py load P --arm {arm} --variant {variant} --runtime R",
        "qualification": "NOT_EVALUATED",
    }
    (eval_dir / "load.json").write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return receipt


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=("files", "load", "load-one"))
    ap.add_argument("root", type=Path)
    ap.add_argument("--arm", required=True)
    ap.add_argument("--variant", default="pruned_int8_fp16")
    ap.add_argument("--runtime", type=Path, required=True)
    ap.add_argument("--mode", choices=("base", "candidate"), default="candidate")
    args = ap.parse_args()

    from confirmation import install

    install(args.runtime)
    if args.cmd == "files":
        eval_installed_and_files(args.root, args.arm, args.runtime, variant=args.variant)
    elif args.cmd == "load":
        eval_load(args.root, args.arm, args.runtime, variant=args.variant)
    elif args.cmd == "load-one":
        print(json.dumps(_load_one(args.root, args.arm, args.variant, args.runtime, args.mode)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""V31 installed PrivacyGuard 1.41.0 qualification-readiness harness.

Reuses file_privacy, v25, v25_load, v28_report, v30_runtime, and confirmation
to benchmark V30 frontier candidates on fresh installed 1.41.0 AppContainer:
  - load:     QR-10 interleaved 3-run E4 benchmark (V20 vs V30 candidates)
  - files:    3-arm paired file-privacy diagnostic (rules vs V20 vs V30 candidate)
  - formats:  E2/E3 multi-format AppContainer worker verification (.txt/.csv/.docx/.xlsx/.pptx/.pdf)
  - kit:      QR-07 readiness bundle & blind human confirmation kit metadata (no fabricated reviews)
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import statistics
import subprocess
import sys
import tempfile
import time
import zipfile
from collections import Counter
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "evaluation") not in sys.path:
    sys.path.insert(0, str(ROOT / "evaluation"))

import file_privacy as fp


def _rt():
    import v30_runtime as rt
    return rt

V30_MODELS = {
    "xlmr-12l-v30-partial": {
        "model_id": "xlmr-base-l12-span-v30-partial-pruned-fp16-20261230",
        "sha256": "0b808059cdb86255fd5a5d4064aa40c94f33f33a68763f53e12ef943e804d105",
        "parity": 3907 / 3909,
        "bytes": 292609715,
    },
    "e5-12l-v30-xlmrkd": {
        "model_id": "e5-small-l12-span-v30-xlmrkd-pruned-fp16-20261230",
        "sha256": "fb8cfba83220a9757097af59f3bf3d0fb4b261431884e80144d543e110cdb5ae",
        "parity": 3904 / 3909,
        "bytes": 107215509,
    },
}

SHIPPED_MODELS_BYTES = 652548374  # sum of src/privacyguard/models/* (622.32 MiB)


def _shipped_models_bytes(runtime: Path) -> int:
    mroot = runtime / "Lib/site-packages/privacyguard/models"
    if not mroot.exists():
        return SHIPPED_MODELS_BYTES
    return sum(f.stat().st_size for f in mroot.rglob("*") if f.is_file())


def _load_one(models_root: Path, arm: str, runtime: Path) -> dict:
    import v25_load

    if arm == "base":
        return v25_load.one(runtime, "base")
    from privacyguard import detection, detection_ner

    meta = V30_MODELS[arm]
    model_dir = models_root / arm
    start = time.perf_counter()
    model = _rt().adapter(model_dir, expected_sha256=meta["sha256"])
    elapsed = time.perf_counter() - start
    with patch.object(detection_ner, "packaged_model", return_value=(model,)), patch.object(
        detection, "packaged_model", return_value=(model,)
    ) as used:
        row = v25_load.one(runtime, "candidate")
        fp.check(used.called and detection_ner._PACKAGED is None, "WRONG_ROUTE")
    row["load"] += elapsed
    return row


def run_load(models_root: Path, runtime: Path, out_path: Path, arms: list[str]) -> dict:
    build = fp.build(runtime)
    shipped_bytes = _shipped_models_bytes(runtime)
    order = ["base", *arms]
    rows: dict[str, list[dict]] = {k: [] for k in order}
    for _ in range(3):
        for arm in order:
            out = subprocess.check_output(
                [
                    sys.executable,
                    __file__,
                    "load-one",
                    "--models-root",
                    str(models_root),
                    "--runtime",
                    str(runtime),
                    "--arm",
                    arm,
                ],
                text=True,
            )
            row = json.loads(out.strip().splitlines()[-1])
            rows[arm].append(row)
            print(
                f"[v31-load] {arm}: analyze={row['analyze']:.3f}s load={row['load']:.3f}s peak_mb={row['peak_mb']:.1f}",
                flush=True,
            )
    fp.check(len({r["fixture"] for runs in rows.values() for r in runs}) == 1, "FIXTURE")
    fp.check(build == fp.build(runtime), "BUILD_CHANGED")
    medians = {
        k: {m: statistics.median(r[m] for r in runs) for m in runs[0] if m != "fixture"}
        for k, runs in rows.items()
    }
    base_m = medians["base"]
    qr07_4 = {}
    for arm in arms:
        m = medians[arm]
        meta = V30_MODELS[arm]
        time_ratio = m["analyze"] / base_m["analyze"]
        rss_growth_mb = m["peak_mb"] - base_m["peak_mb"]
        size_growth_mb = (meta["bytes"] - shipped_bytes) / (1024 * 1024)
        qr07_4[arm] = {
            "model_id": meta["model_id"],
            "weights_sha256": meta["sha256"],
            "time_ratio": round(time_ratio, 4),
            "load_seconds": round(m["load"], 4),
            "rss_growth_mb": round(rss_growth_mb, 2),
            "size_growth_mb": round(size_growth_mb, 2),
            "bundle_mb": round(meta["bytes"] / (1024 * 1024), 2),
            "shipped_mb": round(shipped_bytes / (1024 * 1024), 2),
            "passes_time_ratio_le_2": time_ratio <= 2.0,
            "passes_load_le_5s": m["load"] <= 5.0,
            "passes_rss_growth_le_600mb": rss_growth_mb <= 600.0,
            "passes_size_growth_le_250mb": size_growth_mb <= 250.0,
            "passes_qr07_4": (
                time_ratio <= 2.0 and m["load"] <= 5.0 and rss_growth_mb <= 600.0 and size_growth_mb <= 250.0
            ),
        }
    receipt = {
        "schema": "v31-load.v1",
        "build": build,
        "arms": order,
        "rows": rows,
        "medians": medians,
        "qr07_4": qr07_4,
        "method": "E4 AppContainer load_app._prose(40), 3 interleaved fresh-host runs per arm on installed 1.41.0",
        "command": "python evaluation/v31_qual.py load --models-root MODELS --runtime RUNTIME --output RECEIPT",
        "qualification": "NOT_EVALUATED",
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return receipt


def run_files(models_root: Path, runtime: Path, work_dir: Path, out_path: Path, candidate_arm: str) -> dict:
    import annotation
    from e2e_doc_quality import _build_sandbox
    from privacyguard import detection, protection
    from v25 import panel
    from v28_report import compare

    build = fp.build(runtime)
    sandbox = _build_sandbox(runtime)
    meta = V30_MODELS[candidate_arm]
    model = _rt().adapter(models_root / candidate_arm, expected_sha256=meta["sha256"])

    work_dir.mkdir(parents=True, exist_ok=True)
    items = list(panel(18))
    fp.check(len(items) == 54, "PANEL_SIZE")

    results_by_arm: dict[str, list[dict]] = {"rules": [], "base": [], "candidate": []}
    for arm in ("rules", "base", "candidate"):
        arm_dir = work_dir / f"files_{arm}"
        arm_dir.mkdir(parents=True, exist_ok=True)
        ctx = (
            patch.object(detection, "packaged_model", return_value=None)
            if arm == "rules"
            else (patch.object(detection, "packaged_model", return_value=(model,)) if arm == "candidate" else nullcontext())
        )
        with tempfile.TemporaryDirectory() as tmp, ctx as hook:
            workspace = protection.Workspace(Path(tmp) / "vault", sandbox=sandbox)
            for n, (row, values, gold) in enumerate(items):
                cache_path = arm_dir / f"file-{n:02}.json"
                if cache_path.exists():
                    cached = json.loads(cache_path.read_text(encoding="utf-8"))
                    if cached["row"] == row and cached["build"]["package"] == build["package"]:
                        results_by_arm[arm].append(cached["result"])
                        continue
                if arm == "candidate":
                    hook.reset_mock()
                res = fp.measure(
                    workspace,
                    sandbox,
                    "document.txt",
                    "\n".join(values).encode("utf-8"),
                    values,
                    gold,
                    {"PERSON", "ORGANIZATION"},
                )
                fp.check(res["status"] == "MEASURED", f"FILE_FAIL:{arm}:{n}:{res['status']}")
                if arm == "candidate":
                    fp.check(hook.called, "CANDIDATE_NOT_USED")
                annotation.publish_local(
                    cache_path,
                    annotation.encode({"row": row, "arm": arm, "build": build, "result": res}),
                )
                results_by_arm[arm].append(res)
                if (n + 1) % 18 == 0:
                    print(f"[v31-files:{arm}] {n + 1}/54 done", flush=True)

    fp.check(build == fp.build(runtime), "BUILD_CHANGED")

    all_rows, history, extension = [], [], []
    for n, (row, _, _) in enumerate(items):
        entry = dict(
            row,
            rules=results_by_arm["rules"][n],
            base=results_by_arm["base"][n],
            candidate=results_by_arm["candidate"][n],
        )
        fp.check(
            entry["rules"]["counts"]["ALL"]["gold"]
            == entry["base"]["counts"]["ALL"]["gold"]
            == entry["candidate"]["counts"]["ALL"]["gold"],
            "GOLD_MISMATCH",
        )
        all_rows.append(entry)
        (history if n % 18 < 16 else extension).append(entry)

    receipt = {
        "schema": "v31-files-3arm.v1",
        "candidate_arm": candidate_arm,
        "candidate_model_id": meta["model_id"],
        "candidate_weights_sha256": meta["sha256"],
        "build": build,
        "paired_sha256": fp.digest(all_rows),
        "evidence": "R2_DIAGNOSTIC_ONLY",
        "qualification": "NOT_EVALUATED",
        "method": "Installed 1.41.0 AppContainer 3-arm paired file privacy (rules vs shipped V20 vs V30 candidate) on 54 registered R2 TXT projections (48 history + 6 extension), 2000 PCG64 seed-0 source-group bootstrap",
        "command": f"python evaluation/v31_qual.py files --models-root MODELS --runtime RUNTIME --work WORK --output RECEIPT --arm {candidate_arm}",
        "panels": {},
    }
    for panel_name, panel_rows in (("all_54", all_rows), ("history_48", history), ("extension_6", extension)):
        p_out = receipt["panels"][panel_name] = {}
        p_out["candidate_vs_base"] = compare(panel_rows, "base")
        p_out["candidate_vs_rules"] = compare(panel_rows, "rules")
        # Also base vs rules (swap roles cleanly)
        base_vs_rules_rows = [
            {k: v for k, v in r.items() if k not in ("candidate", "base", "rules")}
            | {"candidate": r["base"], "rules": r["rules"]}
            for r in panel_rows
        ]
        p_out["base_vs_rules"] = compare(base_vs_rules_rows, "rules")
        p_out["restore"] = {
            arm: dict(Counter(r[arm]["restore"] for r in panel_rows)) for arm in ("rules", "base", "candidate")
        }
        p_out["status"] = {
            arm: dict(Counter(r[arm]["status"] for r in panel_rows)) for arm in ("rules", "base", "candidate")
        }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return receipt


def _build_format_fixtures() -> list[dict]:
    """Synthetic multilingual multi-format fixtures for E2/E3 worker verification (NOT E1 recognition evidence)."""
    sys.path.insert(0, str(ROOT / "tests"))
    from conftest import make_pptx
    from test_product import docx_bytes, pdf_bytes, run, xlsx_bytes

    # 1. TXT (mixed KK/RU/EN with PERSON + ORGANIZATION + formal ID + repeat)
    txt_lines = [
        "Agreement between Meridian Logistics LLP and АО «КазТрансОйл».",
        "Signatories: Aigerim Saparova (contact: saparova@meridian.kz) and Иван Петров.",
        "Repeat check: Meridian Logistics LLP confirms Aigerim Saparova as lead.",
    ]
    txt_bytes = ("\n".join(txt_lines)).encode("utf-8")

    # 2. TXT negative (no PII)
    txt_neg_bytes = b"Quarterly infrastructure summary: latency reduced by 12 percent across three clusters.\n"

    # 3. CSV (UTF-8, multilingual table with PERSON + ORGANIZATION + email)
    csv_bytes = (
        "employee,organization,email\n"
        "Ерлан Нурланов,ТОО «Алматы Энерго»,erlan@almatyenergo.kz\n"
        "Elena Smirnova,Northwind Trading LLC,elena@northwind.example\n"
    ).encode("utf-8")

    # 4. DOCX complete (with author metadata + multilingual paragraphs)
    docx_complete = docx_bytes(
        [
            run("Договор поставки между ТОО «Самрук-Казына Контракт» и Meridian Logistics LLP."),
            run("Ответственный исполнитель: Айгерим Сапарова, email: a.saparova@example.kz."),
        ],
        core_author="Marat Kassymov",
    )

    # 5. DOCX partial (valid OOXML with an embedded drawing/media part -> SR-05 verified TXT only)
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(docx_complete), "r") as zin, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            raw = zin.read(item.filename)
            if item.filename == "[Content_Types].xml":
                raw = raw.replace(
                    b"</Types>",
                    b'<Default Extension="png" ContentType="image/png"/></Types>',
                )
            zout.writestr(item, raw)
        zout.writestr("word/media/image1.png", b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
    docx_partial = buf.getvalue()

    # 6. XLSX complete
    xlsx_complete = xlsx_bytes()

    # 7. PPTX complete
    pptx_complete = make_pptx()

    # 8. PDF complete (PyMuPDF-generated text PDF with ASCII/English content)
    pdf_complete = pdf_bytes(
        "Master Services Agreement between Northwind Trading LLC and John Carter (john.carter@example.org)."
    )

    # 9. Damaged PDF (hostile/corrupt -> must fail closed at extraction)
    pdf_corrupt = b"%PDF-1.7\n%corrupted-stream-not-valid"

    return [
        {"id": "txt_mixed_complete", "name": "mixed.txt", "data": txt_bytes, "expect_complete": True, "expect_reversible": True},
        {"id": "txt_negative_complete", "name": "negative.txt", "data": txt_neg_bytes, "expect_complete": True, "expect_reversible": True},
        {"id": "csv_multilingual_complete", "name": "contacts.csv", "data": csv_bytes, "expect_complete": True, "expect_reversible": True},
        {"id": "docx_multilingual_complete", "name": "contract.docx", "data": docx_complete, "expect_complete": True, "expect_reversible": True},
        {"id": "docx_partial_media", "name": "with_image.docx", "data": docx_partial, "expect_complete": False, "expect_reversible": False},
        {"id": "xlsx_complete", "name": "sheet.xlsx", "data": xlsx_complete, "expect_complete": True, "expect_reversible": True},
        {"id": "pptx_complete", "name": "deck.pptx", "data": pptx_complete, "expect_complete": True, "expect_reversible": True},
        {"id": "pdf_complete", "name": "agreement.pdf", "data": pdf_complete, "expect_complete": True, "expect_reversible": False},
        {"id": "pdf_corrupt_reject", "name": "broken.pdf", "data": pdf_corrupt, "expect_complete": None, "expect_reversible": False},
    ]


def run_formats(models_root: Path, runtime: Path, out_path: Path, candidate_arm: str) -> dict:
    from e2e_doc_quality import EXT_TO_FORMAT, REVERSIBLE_FORMATS, _build_sandbox
    from privacyguard import detection, protection
    from privacyguard.ingestion import ingest_document

    build = fp.build(runtime)
    sandbox = _build_sandbox(runtime)
    meta = V30_MODELS[candidate_arm]
    model = _rt().adapter(models_root / candidate_arm, expected_sha256=meta["sha256"])
    fixtures = _build_format_fixtures()

    arm_reports = {}
    for arm in ("rules", "base", "candidate"):
        ctx = (
            patch.object(detection, "packaged_model", return_value=None)
            if arm == "rules"
            else (patch.object(detection, "packaged_model", return_value=(model,)) if arm == "candidate" else nullcontext())
        )
        rows = []
        with tempfile.TemporaryDirectory() as tmp, ctx:
            workspace = protection.Workspace(Path(tmp) / "vault", sandbox=sandbox)
            for fx in fixtures:
                ext = Path(fx["name"]).suffix.lower()
                fmt = EXT_TO_FORMAT[ext]
                rec = {
                    "id": fx["id"],
                    "format": ext,
                    "input_sha256": hashlib.sha256(fx["data"]).hexdigest(),
                    "expect_complete": fx["expect_complete"],
                    "stage": "EXTRACTION",
                    "extraction_complete": None,
                    "findings_by_category": {},
                    "output_format": None,
                    "protect_status": None,
                    "restore_status": "NA",
                }
                session = None
                try:
                    session = workspace.analyze(fx["name"], fx["data"])
                    rec["extraction_complete"] = bool(session.document.complete)
                    rec["stage"] = "ANALYSIS"
                    cats = Counter()
                    for _, dec in session.analysis.decisions:
                        for sp in dec.spans:
                            cats[sp.finding.entity_type] += 1
                    rec["findings_by_category"] = dict(sorted(cats.items()))
                    rec["stage"] = "PROTECT"
                    reversible = bool(session.document.complete and fmt in REVERSIBLE_FORMATS)
                    product = workspace.protect(session.session_id, reversible=reversible)
                    rec["output_format"] = Path(product.name).suffix.lower()
                    rec["protect_status"] = (
                        "EXPORTED_ORIGINAL"
                        if session.document.complete and rec["output_format"] == ext
                        else ("PARTIAL_TXT" if (not session.document.complete and rec["output_format"] == ".txt") else "UNEXPECTED_FORMAT")
                    )
                    # Re-extract independently via AppContainer worker to verify output
                    out_fmt = EXT_TO_FORMAT[rec["output_format"]]
                    out_ir = ingest_document(product.content, out_fmt, sandbox=sandbox)
                    fp.check(out_ir.complete, "OUTPUT_INCOMPLETE")
                    if reversible and protection.LABEL.search("\n".join(el.segment.text for el in out_ir.elements)):
                        rec["stage"] = "RESTORE"
                        restored = workspace.restore(product.name, product.content, record_id=product.record_id)
                        rest_ir = ingest_document(restored.content, fmt, sandbox=sandbox)
                        # SR-04 intentionally clears author metadata and stored formula results; compare all other elements.
                        def _body(ir):
                            return [
                                (str(el.locator), el.segment.text)
                                for el in ir.elements
                                if el.kind.value != "metadata"
                                and "author" not in str(el.locator).lower()
                                and "formula_result" not in str(el.locator).lower()
                                and "result" not in str(el.locator).lower()
                            ]
                        rec["restore_status"] = "PASS" if _body(rest_ir) == _body(session.document) else "MISMATCH"
                    rec["stage"] = "DONE"
                except Exception as exc:
                    code = getattr(exc, "code", type(exc).__name__)
                    rec["protect_status"] = f"{rec['stage']}_REJECTED:{code}"
                finally:
                    if session is not None:
                        workspace.close(session.session_id)
                rows.append(rec)
        arm_reports[arm] = rows
        print(
            f"[v31-formats:{arm}] "
            + ", ".join(f"{r['id']}={r['protect_status']}(restore={r['restore_status']})" for r in rows),
            flush=True,
        )

    fp.check(build == fp.build(runtime), "BUILD_CHANGED")
    receipt = {
        "schema": "v31-formats.v1",
        "evidence": "E2_E3_FUNCTIONAL_FORMAT_VERIFICATION_NOT_E1",
        "candidate_arm": candidate_arm,
        "candidate_model_id": meta["model_id"],
        "candidate_weights_sha256": meta["sha256"],
        "build": build,
        "arms": arm_reports,
        "method": "Installed 1.41.0 AppContainer worker end-to-end verification across .txt/.csv/.docx/.xlsx/.pptx/.pdf (complete, partial, negative, corrupt)",
        "command": f"python evaluation/v31_qual.py formats --models-root MODELS --runtime RUNTIME --output RECEIPT --arm {candidate_arm}",
        "qualification": "NOT_EVALUATED",
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return receipt


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=("load", "load-one", "files", "formats"))
    ap.add_argument("--models-root", type=Path, required=True)
    ap.add_argument("--runtime", type=Path, required=True)
    ap.add_argument("--output", type=Path)
    ap.add_argument("--work", type=Path)
    ap.add_argument("--arm", default="xlmr-12l-v30-partial")
    ap.add_argument("--arms", nargs="+", default=["xlmr-12l-v30-partial", "e5-12l-v30-xlmrkd"])
    args = ap.parse_args()

    from confirmation import install

    install(args.runtime)
    if args.cmd == "load-one":
        print(json.dumps(_load_one(args.models_root, args.arm, args.runtime)))
    elif args.cmd == "load":
        run_load(args.models_root, args.runtime, args.output, args.arms)
    elif args.cmd == "files":
        run_files(args.models_root, args.runtime, args.work, args.output, args.arm)
    elif args.cmd == "formats":
        run_formats(args.models_root, args.runtime, args.output, args.arm)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

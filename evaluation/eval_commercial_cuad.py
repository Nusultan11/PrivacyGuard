"""Clause-level diagnostic of commercial rules on real CC BY 4.0 CUAD v1 contracts (QR-13, aggregate counts only).

    python evaluation/eval_commercial_cuad.py --output @OUT/commercial-cuad.json

Downloads pinned CUAD v1 (The-Atticus-Project/cuad, commit 67faa0e6, CC BY 4.0, 510 real SEC EDGAR
commercial contracts, lawyer-annotated), runs PrivacyGuard's deterministic rules on every annotated
commercial clause and on non-commercial contract negative passages, and reports aggregate recall,
hit rate, and false-positive rate per clause type without writing any contract text.
"""

import argparse
import hashlib
import io
import json
import sys
import time
import urllib.request
import zipfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evaluation"))

import real_data  # noqa: E402
from privacyguard import __version__  # noqa: E402
from privacyguard.detection import Detector  # noqa: E402
from privacyguard.policies import POLICY_VERSION  # noqa: E402
from privacyguard.segments import Segment  # noqa: E402

CUAD_URL = "https://raw.githubusercontent.com/The-Atticus-Project/cuad/67faa0e6023b04fcaae6cc09497ab00e5d63a2a2/data.zip"
CUAD_SHA256 = "f8161d18bea4e9c05e78fa6dda61c19c846fb8087ea969c172753bc2f45b999a"

# CUAD clause categories aligned with PrivacyGuard's COMMERCIAL_AMOUNT / COMMERCIAL_TERMS rules.
TARGET_CLAUSES = (
    "Cap On Liability",
    "Exclusivity",
    "Liquidated Damages",
    "Minimum Commitment",
    "Non-Compete",
    "No-Solicit Of Customers",
    "No-Solicit Of Employees",
    "Price Restrictions",
    "Revenue/Profit Sharing",
    "Volume Restriction",
)
COMMERCIAL_ENTITIES = frozenset({"COMMERCIAL_AMOUNT", "COMMERCIAL_TERMS"})


def fetch_cuad(cache: Path | None) -> bytes:
    if cache is not None:
        cached = cache / f"cuad-v1-{CUAD_SHA256[:12]}.zip"
        if cached.is_file() and hashlib.sha256(cached.read_bytes()).hexdigest() == CUAD_SHA256:
            return cached.read_bytes()
    req = urllib.request.Request(CUAD_URL, headers={"User-Agent": "privacyguard-evaluation"})
    data = urllib.request.urlopen(req, timeout=120).read()
    if hashlib.sha256(data).hexdigest() != CUAD_SHA256:
        raise SystemExit("CUAD SHA-256 mismatch")
    if cache is not None:
        cache.mkdir(parents=True, exist_ok=True)
        (cache / f"cuad-v1-{CUAD_SHA256[:12]}.zip").write_bytes(data)
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=None)
    args = parser.parse_args()

    started = time.perf_counter()
    raw = fetch_cuad(args.cache)
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        cuad = json.loads(archive.read("CUADv1.json").decode("utf-8"))

    detector = Detector(ner_model=None)
    by_clause = {name: Counter() for name in TARGET_CLAUSES}
    rule_hits = Counter()
    contracts_evaluated = 0
    neg_paragraphs = 0
    neg_triggered = 0

    for doc in cuad["data"]:
        contracts_evaluated += 1
        for para in doc["paragraphs"]:
            context = para["context"]
            positive_ranges = []
            for qa in para["qas"]:
                question = qa["question"]
                if '"' not in question:
                    continue
                category = question.split('"')[1]
                if category not in by_clause:
                    continue
                for ans in qa.get("answers", ()):
                    text = (ans.get("text") or "").strip()
                    if not text:
                        continue
                    s = ans.get("answer_start", 0)
                    positive_ranges.append((s, s + len(text)))
                    by_clause[category]["clauses"] += 1
                    findings = detector.detect(Segment("cuad", text), language="en")
                    commercial = [f for f in findings if f.entity_type in COMMERCIAL_ENTITIES]
                    if commercial:
                        by_clause[category]["clauses_with_commercial_hit"] += 1
                        for f in commercial:
                            by_clause[category][f"hits_{f.entity_type}"] += 1
                            rule_hits[f.rule_id] += 1
            # Sample non-commercial control chunks (outside any positive clause range) to check selectivity.
            cursor = 0
            for line in context.split("\n"):
                end = cursor + len(line)
                if 60 <= len(line.strip()) <= 500 and not any(cursor < pe and ps < end for ps, pe in positive_ranges):
                    neg_paragraphs += 1
                    if any(f.entity_type in COMMERCIAL_ENTITIES for f in detector.detect(Segment("cuad-neg", line), language="en")):
                        neg_triggered += 1
                    if neg_paragraphs >= 5000:
                        break
                cursor = end + 1

    clause_summary = {}
    total_clauses = total_hits = 0
    for name, c in sorted(by_clause.items()):
        n = c["clauses"]
        h = c["clauses_with_commercial_hit"]
        total_clauses += n
        total_hits += h
        clause_summary[name] = {
            "clauses": n,
            "clauses_with_commercial_hit": h,
            "clause_hit_rate": round(h / n, 4) if n else None,
            "hits_COMMERCIAL_AMOUNT": c["hits_COMMERCIAL_AMOUNT"],
            "hits_COMMERCIAL_TERMS": c["hits_COMMERCIAL_TERMS"],
        }

    report = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "purpose": "Clause-level diagnostic of deterministic commercial rules on real CC BY 4.0 CUAD v1 contracts (QR-13; aggregate counts only).",
        "dataset": {"id": "cuad-v1", "licence": "CC BY 4.0", "url": CUAD_URL, "sha256": CUAD_SHA256},
        "privacyguard": __version__,
        "policy": POLICY_VERSION,
        "rule_inventory_sha256": real_data.rule_inventory(),
        "git": real_data.git_state(),
        "contracts": contracts_evaluated,
        "total_target_clauses": total_clauses,
        "total_clauses_with_commercial_hit": total_hits,
        "overall_clause_hit_rate": round(total_hits / total_clauses, 4) if total_clauses else None,
        "non_target_control_paragraphs": neg_paragraphs,
        "non_target_control_triggered": neg_triggered,
        "non_target_trigger_rate": round(neg_triggered / neg_paragraphs, 4) if neg_paragraphs else None,
        "by_clause": clause_summary,
        "rule_hits": dict(sorted(rule_hits.items())),
        "seconds": round(time.perf_counter() - started, 2),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({k: v for k, v in report.items() if k != "by_clause"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

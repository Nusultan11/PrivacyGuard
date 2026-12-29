"""V24 fresh publisher/ID-disjoint multilingual development & confirmation intake (QR-01–QR-04, QR-15, SR-16).

Collects genuinely fresh, human-written corporate, financial, and regulatory documents strictly
disjoint from all V1–V23 training, development, confirmation cohorts, and the protected
38-document V21 human reserve (`1575000..1572000`, OCC):

  - `ru-v24-dev-e1ai-20261228`: `kase.kz/ru/information/news/show/` IDs `1568900..1565000` (40 docs,
    role `development` — addresses the shortage of Russian development data beyond FactRuEval's 88 ORG)
  - `ru-v24-confirm-e1ai-20261228`: `kase.kz/ru/information/news/show/` IDs `1564900..1562000` (20 docs)
  - `kk-v24-confirm-e1ai-20261228`: `kase.kz/kz/information/news/show/` IDs `1570400..1567000` (20 docs)
  - `en-v24-confirm-e1ai-20261228`: U.S. federal agency press releases (Public Domain under 17 U.S.C. § 105:
    EPA / FCC / DOL / Treasury — publisher-disjoint from SEC, DOJ, Fed, FTC, CFTC, OCC, CFPB, and FDIC).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evaluation"))
sys.path.insert(0, str(ROOT / "src"))

from v21_confirm_intake import _collect_kase, _collect_rss  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="Output directory outside the repository")
    parser.add_argument("--receipt", type=Path, required=True, help="Aggregate-only JSON receipt path")
    parser.add_argument("--dev-count", type=int, default=40)
    parser.add_argument("--confirm-count", type=int, default=20)
    parser.add_argument("--only", nargs="*", default=None, help="Subset of cohort keys (ru-dev, ru-confirm, kk-confirm, en-confirm)")
    args = parser.parse_args()
    if args.out.resolve().is_relative_to(ROOT):
        raise ValueError("intake output must stay outside the repository")
    args.out.mkdir(parents=True, exist_ok=True)
    want = set(args.only) if args.only else {"ru-dev", "ru-confirm", "kk-confirm", "en-confirm"}

    cohorts = {}
    if "ru-dev" in want:
        cohorts["ru-v24-dev-e1ai-20261228"] = _collect_kase(
            args.out, "ru-v24-dev-e1ai-20261228", "ru", "ru", 1568900, 1565000, args.dev_count, "ru-biz-capital-markets"
        )
    if "ru-confirm" in want:
        cohorts["ru-v24-confirm-e1ai-20261228"] = _collect_kase(
            args.out, "ru-v24-confirm-e1ai-20261228", "ru", "ru", 1564900, 1562000, args.confirm_count, "ru-biz-capital-markets"
        )
    if "kk-confirm" in want:
        cohorts["kk-v24-confirm-e1ai-20261228"] = _collect_kase(
            args.out, "kk-v24-confirm-e1ai-20261228", "kk", "kz", 1570400, 1567000, args.confirm_count, "kk-biz-capital-markets"
        )
    if "en-confirm" in want:
        cohorts["en-v24-confirm-e1ai-20261228"] = _collect_rss(
            args.out,
            "en-v24-confirm-e1ai-20261228",
            (
                "https://www.trade.gov/rss.xml",
                "https://www.nist.gov/news-events/news/rss.xml",
            ),
            args.confirm_count,
            "en-biz-trade-standards-regulatory",
            "ita-nist",
        )

    receipt = {
        "schema": "privacyguard.v24_intake.v1",
        "cohorts": cohorts,
    }
    args.receipt.parent.mkdir(parents=True, exist_ok=True)
    args.receipt.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(receipt, ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

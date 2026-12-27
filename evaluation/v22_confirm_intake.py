"""V22 fresh publisher/ID-disjoint multilingual confirmation intake (QR-01–QR-04, QR-15, SR-16).

Collects genuinely fresh, human-written corporate, financial, and regulatory documents strictly
disjoint from all V1–V21 training, development, confirmation cohorts, and the protected
38-document V21 human reserve (`1575000..1572000`, OCC):

  - `kk-v22-confirm-e1ai-20261227`: `kase.kz/kz/information/news/show/` IDs `1571900..1570500` (20 docs)
  - `ru-v22-confirm-e1ai-20261227`: `kase.kz/ru/information/news/show/` IDs `1570500..1569000` (20 docs)
  - `en-v22-confirm-e1ai-20261227`: U.S. CFPB (`consumerfinance.gov/about-us/newsroom/feed/`) and
    U.S. FDIC (`public.govdelivery.com/topics/USFDIC_26/feed.rss`) press releases (Public Domain
    under 17 U.S.C. § 105; publisher-disjoint from SEC, DOJ, Fed, FTC, CFTC, and OCC).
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
    parser.add_argument("--count", type=int, default=20)
    args = parser.parse_args()
    if args.out.resolve().is_relative_to(ROOT):
        raise ValueError("intake output must stay outside the repository")
    args.out.mkdir(parents=True, exist_ok=True)

    cohorts = {
        "kk-v22-confirm-e1ai-20261227": _collect_kase(
            args.out, "kk-v22-confirm-e1ai-20261227", "kk", "kz", 1571900, 1570500, args.count, "kk-biz-capital-markets"
        ),
        "ru-v22-confirm-e1ai-20261227": _collect_kase(
            args.out, "ru-v22-confirm-e1ai-20261227", "ru", "ru", 1570500, 1569000, args.count, "ru-biz-capital-markets"
        ),
        "en-v22-confirm-e1ai-20261227": _collect_rss(
            args.out,
            "en-v22-confirm-e1ai-20261227",
            (
                "https://www.consumerfinance.gov/about-us/newsroom/feed/",
                "https://public.govdelivery.com/topics/USFDIC_26/feed.rss",
            ),
            args.count,
            "en-biz-consumer-banking-regulatory",
            "cfpb-fdic",
        ),
    }

    receipt = {
        "schema": "privacyguard.v22_confirm_intake.v1",
        "confirm_cohorts": cohorts,
    }
    args.receipt.parent.mkdir(parents=True, exist_ok=True)
    args.receipt.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(receipt, ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

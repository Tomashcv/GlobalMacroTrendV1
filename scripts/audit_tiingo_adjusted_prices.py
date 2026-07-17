from __future__ import annotations

import argparse
import json
from pathlib import Path

from global_macro_trend.audits.adjusted_prices import (
    audit_tiingo_adjusted_prices,
    render_adjusted_prices_markdown,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=("Audit Tiingo adjusted OHLC factors and dividend total-return reconciliation.")
    )

    parser.add_argument(
        "--symbol",
        default="SPY",
    )

    parser.add_argument(
        "--prices",
        type=Path,
        default=None,
        help="Optional explicit raw prices JSON path.",
    )

    return parser


def _find_latest_prices(
    project_root: Path,
    symbol: str,
) -> Path:
    directory = project_root / "data" / "raw" / "tiingo" / "eod" / symbol

    candidates = sorted(directory.glob("*/prices_*.json"))

    if not candidates:
        raise SystemExit(f"ERROR: no Tiingo prices found for {symbol}")

    return candidates[-1]


def main() -> None:
    args = build_parser().parse_args()

    project_root = Path(__file__).resolve().parents[1]
    symbol = args.symbol.strip().upper()

    prices_path = (
        args.prices.resolve()
        if args.prices is not None
        else _find_latest_prices(project_root, symbol)
    )

    rows = json.loads(prices_path.read_text(encoding="utf-8"))

    audit = audit_tiingo_adjusted_prices(
        rows,
        symbol=symbol,
    )

    retrieval_id = prices_path.parent.name

    output_directory = project_root / "storage" / "audits" / "tiingo" / "adjusted_prices" / symbol

    output_directory.mkdir(
        parents=True,
        exist_ok=True,
    )

    json_path = output_directory / f"{retrieval_id}_adjusted_prices.json"

    markdown_path = output_directory / f"{retrieval_id}_adjusted_prices.md"

    json_path.write_text(
        json.dumps(
            audit,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )

    markdown_path.write_text(
        render_adjusted_prices_markdown(audit),
        encoding="utf-8",
    )

    print("=== TIINGO ADJUSTED-PRICES AUDIT ===")
    print(f"Symbol: {audit['symbol']}")
    print(f"Status: {str(audit['status']).upper()}")
    print(f"Rows: {audit['row_count']}")
    print(f"Factor regimes: {audit['factor_regime_count']}")
    print(f"Dividend events: {audit['dividend_event_count']}")
    print(f"Split events: {audit['split_event_count']}")
    print(f"Maximum OHLC factor spread: {audit['max_ohlc_factor_spread']:.16g}")
    print(f"Maximum dividend return error: {audit['max_dividend_return_error']:.16g}")
    print(f"JSON report: {json_path}")
    print(f"Markdown report: {markdown_path}")

    if audit["status"] != "pass":
        print()
        print("Failures:")

        for failure in audit["failures"]:
            print(f"- {failure}")

        raise SystemExit(1)


if __name__ == "__main__":
    main()

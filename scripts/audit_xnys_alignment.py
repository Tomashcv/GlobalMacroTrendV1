from __future__ import annotations

import argparse
import json
from pathlib import Path

from global_macro_trend.audits.xnys_alignment import (
    audit_xnys_alignment,
    render_xnys_alignment_markdown,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=("Map Tiingo session labels to XNYS regular-session open and close timestamps.")
    )

    parser.add_argument("--symbol", default="SPY")
    parser.add_argument("--prices", type=Path, default=None)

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

    audit = audit_xnys_alignment(
        rows,
        symbol=symbol,
    )

    retrieval_id = prices_path.parent.name

    output_directory = project_root / "storage" / "audits" / "xnys_alignment" / symbol

    output_directory.mkdir(
        parents=True,
        exist_ok=True,
    )

    json_path = output_directory / f"{retrieval_id}_xnys_alignment.json"

    markdown_path = output_directory / f"{retrieval_id}_xnys_alignment.md"

    json_path.write_text(
        json.dumps(audit, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    markdown_path.write_text(
        render_xnys_alignment_markdown(audit),
        encoding="utf-8",
    )

    print("=== XNYS SESSION-ALIGNMENT AUDIT ===")
    print(f"Symbol: {audit['symbol']}")
    print(f"Status: {str(audit['status']).upper()}")
    print(f"Provider rows: {audit['provider_row_count']}")
    print(f"Expected sessions: {audit['expected_xnys_session_count']}")
    print(f"Month-end rebalances: {audit['month_end_rebalance_count']}")
    print(f"Early closes: {audit['early_close_count']}")
    print(f"Missing sessions: {len(audit['missing_sessions'])}")
    print(f"Non-session dates: {len(audit['non_session_dates'])}")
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

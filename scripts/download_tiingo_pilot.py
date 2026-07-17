from __future__ import annotations

import argparse
import os
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

from global_macro_trend.data.raw_store import (
    store_tiingo_snapshot,
)
from global_macro_trend.data.tiingo import (
    fetch_eod_prices,
    fetch_ticker_metadata,
)

DEVELOPMENT_END = date(2014, 12, 31)


def _parse_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected YYYY-MM-DD") from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=("Download one small Tiingo EOD development-period audit snapshot.")
    )

    parser.add_argument(
        "--symbol",
        default="SPY",
    )

    parser.add_argument(
        "--start",
        type=_parse_date,
        default=date(2012, 1, 1),
    )

    parser.add_argument(
        "--end",
        type=_parse_date,
        default=date(2012, 6, 30),
    )

    return parser


def main() -> None:
    args = build_parser().parse_args()

    project_root = Path(__file__).resolve().parents[1]

    load_dotenv(project_root / ".env")

    if args.start > args.end:
        raise SystemExit("ERROR: --start must not be after --end")

    if args.end > DEVELOPMENT_END:
        raise SystemExit(
            "ERROR: pilot downloads are restricted to the development period ending 2014-12-31"
        )

    api_key = os.getenv(
        "TIINGO_API_KEY",
        "",
    ).strip()

    if not api_key:
        raise SystemExit("ERROR: TIINGO_API_KEY is missing from the local .env file")

    symbol = args.symbol.strip().upper()

    print(f"Downloading Tiingo pilot: {symbol} {args.start} -> {args.end}")

    metadata = fetch_ticker_metadata(
        symbol,
        api_key=api_key,
    )

    prices = fetch_eod_prices(
        symbol,
        start_date=args.start,
        end_date=args.end,
        api_key=api_key,
    )

    stored = store_tiingo_snapshot(
        project_root,
        symbol=symbol,
        start_date=args.start,
        end_date=args.end,
        metadata=metadata,
        prices=prices,
    )

    print(f"Rows: {len(prices)}")
    print(f"First provider date: {prices[0]['date']}")
    print(f"Last provider date:  {prices[-1]['date']}")
    print(f"Raw prices: {stored['prices_path']}")
    print(f"Manifest:   {stored['manifest_path']}")
    print("Frozen test remains untouched.")


if __name__ == "__main__":
    main()

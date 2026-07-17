from __future__ import annotations

import argparse
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from global_macro_trend.data.raw_store import store_tiingo_snapshot
from global_macro_trend.data.research_window import (
    FROZEN_TEST_START,
    RESEARCH_HISTORY_END,
    RESEARCH_HISTORY_START,
    ResearchWindowError,
    normalize_research_symbols,
    validate_research_history_window,
)
from global_macro_trend.data.tiingo import (
    TiingoDownloadError,
    fetch_eod_prices,
    fetch_ticker_metadata,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Download the fixed Tiingo development and validation history. "
            "The frozen test beginning in 2020 remains inaccessible."
        )
    )

    parser.add_argument(
        "--symbols",
        nargs="+",
        default=None,
        help=(
            "Optional subset of the frozen universe, used only for retries. "
            "Dates cannot be changed."
        ),
    )

    return parser


def _provider_date(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("provider date must be a string")

    return datetime.fromisoformat(value.replace("Z", "+00:00")).date().isoformat()


def _write_batch_manifest(
    project_root: Path,
    *,
    batch_id: str,
    symbols: list[str],
    results: list[dict[str, Any]],
) -> Path:
    output_path = (
        project_root / "storage" / "manifests" / "tiingo" / "research_history" / f"{batch_id}.json"
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)

    payload = {
        "schema_version": 1,
        "mode": "research_only",
        "dataset": "tiingo_pre_frozen_research_history",
        "batch_id": batch_id,
        "created_at_utc": datetime.now(UTC).isoformat(),
        "requested_symbols": symbols,
        "requested_start_date": RESEARCH_HISTORY_START.isoformat(),
        "requested_end_date": RESEARCH_HISTORY_END.isoformat(),
        "frozen_test_start": FROZEN_TEST_START.isoformat(),
        "frozen_test_accessed": False,
        "results": results,
        "status": ("pass" if all(item["status"] == "pass" for item in results) else "fail"),
    }

    output_path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    return output_path


def main() -> None:
    args = build_parser().parse_args()
    project_root = Path(__file__).resolve().parents[1]

    load_dotenv(project_root / ".env")

    validate_research_history_window(
        RESEARCH_HISTORY_START,
        RESEARCH_HISTORY_END,
    )

    symbols = normalize_research_symbols(args.symbols)

    api_key = os.getenv("TIINGO_API_KEY", "").strip()

    if not api_key:
        raise SystemExit("ERROR: TIINGO_API_KEY is missing from the local .env file")

    batch_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    results: list[dict[str, Any]] = []

    print("=== TIINGO PRE-FROZEN RESEARCH HISTORY ===")
    print(f"Window: {RESEARCH_HISTORY_START} -> {RESEARCH_HISTORY_END}")
    print(f"Frozen test begins: {FROZEN_TEST_START}")
    print(f"Symbols: {', '.join(symbols)}")
    print()

    for symbol in symbols:
        print("============================================================")
        print(f"DOWNLOADING {symbol}")
        print("============================================================")

        try:
            metadata = fetch_ticker_metadata(
                symbol,
                api_key=api_key,
            )

            prices = fetch_eod_prices(
                symbol,
                start_date=RESEARCH_HISTORY_START,
                end_date=RESEARCH_HISTORY_END,
                api_key=api_key,
            )

            first_provider_date = _provider_date(prices[0]["date"])
            last_provider_date = _provider_date(prices[-1]["date"])

            if first_provider_date != RESEARCH_HISTORY_START.isoformat():
                raise ValueError(
                    f"{symbol}: first provider date "
                    f"{first_provider_date} does not equal "
                    f"{RESEARCH_HISTORY_START}"
                )

            if last_provider_date != RESEARCH_HISTORY_END.isoformat():
                raise ValueError(
                    f"{symbol}: last provider date "
                    f"{last_provider_date} does not equal "
                    f"{RESEARCH_HISTORY_END}"
                )

            stored = store_tiingo_snapshot(
                project_root,
                symbol=symbol,
                start_date=RESEARCH_HISTORY_START,
                end_date=RESEARCH_HISTORY_END,
                metadata=metadata,
                prices=prices,
            )

            result = {
                "symbol": symbol,
                "status": "pass",
                "rows": len(prices),
                "first_provider_date": prices[0]["date"],
                "last_provider_date": prices[-1]["date"],
                "snapshot_manifest_path": str(stored["manifest_path"].relative_to(project_root)),
            }

            print(f"{symbol} PASS")
            print(f"Rows: {len(prices)}")
            print(f"First: {prices[0]['date']}")
            print(f"Last:  {prices[-1]['date']}")

        except (TiingoDownloadError, ValueError, OSError) as exc:
            result = {
                "symbol": symbol,
                "status": "fail",
                "error_type": type(exc).__name__,
                "error": str(exc),
            }

            print(f"{symbol} FAIL")
            print(f"{type(exc).__name__}: {exc}")

        results.append(result)
        print()

    batch_manifest = _write_batch_manifest(
        project_root,
        batch_id=batch_id,
        symbols=symbols,
        results=results,
    )

    passed = sum(item["status"] == "pass" for item in results)
    failed = len(results) - passed

    print("=== DOWNLOAD SUMMARY ===")
    print(f"Passed: {passed}")
    print(f"Failed: {failed}")
    print(f"Batch manifest: {batch_manifest}")
    print("Frozen-test access: FALSE")

    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    try:
        main()
    except ResearchWindowError as exc:
        raise SystemExit(f"ERROR: {exc}") from None

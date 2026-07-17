from __future__ import annotations

import argparse
import json
import os
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from global_macro_trend.data.fred import (
    FredDataContractError,
    FredDownloadError,
    fetch_series_metadata,
    fetch_series_observations,
)
from global_macro_trend.data.fred_store import store_fred_snapshot

RATE_HISTORY_START = date(2006, 1, 1)
RATE_HISTORY_END = date(2019, 12, 31)
FROZEN_TEST_START = date(2020, 1, 1)

ALLOWED_SERIES = (
    "DGS3MO",
    "DTB3",
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Download fixed pre-frozen FRED Treasury-rate history. "
            "No observations from 2020 onward are permitted."
        )
    )

    parser.add_argument(
        "--series",
        nargs="+",
        default=None,
        help=("Optional subset of DGS3MO and DTB3 for retries. The date window cannot be changed."),
    )

    return parser


def normalize_series(values: list[str] | None) -> list[str]:
    if not values:
        return list(ALLOWED_SERIES)

    normalized = [value.strip().upper() for value in values]

    if len(normalized) != len(set(normalized)):
        raise ValueError("duplicate FRED series are not allowed")

    unknown = sorted(set(normalized) - set(ALLOWED_SERIES))

    if unknown:
        raise ValueError(
            "FRED series outside the frozen cash-data policy are prohibited: " + ", ".join(unknown)
        )

    return normalized


def write_batch_manifest(
    project_root: Path,
    *,
    batch_id: str,
    requested_series: list[str],
    results: list[dict[str, Any]],
) -> Path:
    output_path = (
        project_root / "storage" / "manifests" / "fred" / "cash_history" / f"{batch_id}.json"
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)

    payload = {
        "schema_version": 1,
        "mode": "research_only",
        "dataset": "fred_pre_frozen_cash_rates",
        "batch_id": batch_id,
        "created_at_utc": datetime.now(UTC).isoformat(),
        "requested_series": requested_series,
        "observation_start": RATE_HISTORY_START.isoformat(),
        "observation_end": RATE_HISTORY_END.isoformat(),
        "frozen_test_start": FROZEN_TEST_START.isoformat(),
        "frozen_test_accessed": False,
        "results": results,
        "status": ("pass" if all(result["status"] == "pass" for result in results) else "fail"),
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

    series_ids = normalize_series(args.series)
    api_key = os.getenv("FRED_API_KEY", "").strip()

    if not api_key:
        raise SystemExit("ERROR: FRED_API_KEY is missing from the local .env file")

    if RATE_HISTORY_END >= FROZEN_TEST_START:
        raise SystemExit("ERROR: frozen-test FRED access is prohibited")

    batch_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    results: list[dict[str, Any]] = []

    print("=== FRED PRE-FROZEN CASH-RATE HISTORY ===")
    print(f"Window: {RATE_HISTORY_START} -> {RATE_HISTORY_END}")
    print(f"Frozen test begins: {FROZEN_TEST_START}")
    print(f"Series: {', '.join(series_ids)}")
    print()

    for series_id in series_ids:
        print("============================================================")
        print(f"DOWNLOADING {series_id}")
        print("============================================================")

        try:
            metadata = fetch_series_metadata(
                series_id,
                api_key=api_key,
            )

            observations = fetch_series_observations(
                series_id,
                start_date=RATE_HISTORY_START,
                end_date=RATE_HISTORY_END,
                api_key=api_key,
            )

            if observations[-1]["date"] != RATE_HISTORY_END.isoformat():
                raise ValueError(
                    f"{series_id}: final observation date is "
                    f"{observations[-1]['date']}, expected {RATE_HISTORY_END}"
                )

            forbidden = [
                row["date"] for row in observations if row["date"] >= FROZEN_TEST_START.isoformat()
            ]

            if forbidden:
                raise ValueError(f"{series_id}: frozen-test observations detected")

            stored = store_fred_snapshot(
                project_root,
                series_id=series_id,
                start_date=RATE_HISTORY_START,
                end_date=RATE_HISTORY_END,
                metadata=metadata,
                observations=observations,
            )

            numeric_rows = sum(row["value"] != "." for row in observations)

            missing_rows = len(observations) - numeric_rows

            result = {
                "series_id": series_id,
                "status": "pass",
                "rows": len(observations),
                "numeric_rows": numeric_rows,
                "missing_value_rows": missing_rows,
                "first_date": observations[0]["date"],
                "last_date": observations[-1]["date"],
                "snapshot_manifest_path": str(stored["manifest_path"].relative_to(project_root)),
            }

            print(f"{series_id} PASS")
            print(f"Rows: {len(observations)}")
            print(f"Numeric rows: {numeric_rows}")
            print(f"Missing values: {missing_rows}")
            print(f"First: {observations[0]['date']}")
            print(f"Last:  {observations[-1]['date']}")

        except (
            FredDownloadError,
            FredDataContractError,
            ValueError,
            OSError,
        ) as exc:
            result = {
                "series_id": series_id,
                "status": "fail",
                "error_type": type(exc).__name__,
                "error": str(exc),
            }

            print(f"{series_id} FAIL")
            print(f"{type(exc).__name__}: {exc}")

        results.append(result)
        print()

    batch_manifest = write_batch_manifest(
        project_root,
        batch_id=batch_id,
        requested_series=series_ids,
        results=results,
    )

    passed = sum(result["status"] == "pass" for result in results)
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
    except ValueError as exc:
        raise SystemExit(f"ERROR: {exc}") from None

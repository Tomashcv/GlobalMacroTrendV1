from __future__ import annotations

import hashlib
import json
from pathlib import Path

from global_macro_trend.audits.metadata_coverage import (
    audit_tiingo_metadata_coverage,
)


def _write_snapshot(
    root: Path,
    *,
    symbol: str,
    start_date: str,
    end_date: str,
    retrieval_id: str,
) -> None:
    metadata_path = (
        root / "data" / "raw" / "tiingo" / "eod" / symbol / retrieval_id / "metadata.json"
    )

    metadata_path.parent.mkdir(parents=True, exist_ok=True)

    metadata = {
        "ticker": symbol,
        "name": f"{symbol} Fund",
        "description": "Synthetic test fixture",
        "startDate": start_date,
        "endDate": end_date,
        "exchangeCode": "NYSE",
    }

    content = (json.dumps(metadata, indent=2, sort_keys=True) + "\n").encode()

    metadata_path.write_bytes(content)

    manifest_path = (
        root / "storage" / "manifests" / "tiingo" / "eod" / symbol / f"{retrieval_id}.json"
    )

    manifest_path.parent.mkdir(parents=True, exist_ok=True)

    manifest = {
        "symbol": symbol,
        "retrieved_at_utc": "2026-01-01T00:00:00+00:00",
        "files": {
            "metadata": {
                "path": str(metadata_path.relative_to(root)),
                "sha256": hashlib.sha256(content).hexdigest(),
            }
        },
    }

    manifest_path.write_text(
        json.dumps(manifest, indent=2) + "\n",
        encoding="utf-8",
    )


def test_latest_start_date_limits_common_universe(
    tmp_path: Path,
) -> None:
    _write_snapshot(
        tmp_path,
        symbol="SPY",
        start_date="1993-01-29",
        end_date="2025-12-31",
        retrieval_id="20260101T000000000000Z",
    )

    _write_snapshot(
        tmp_path,
        symbol="DBC",
        start_date="2006-02-03",
        end_date="2025-12-31",
        retrieval_id="20260101T000000000000Z",
    )

    audit = audit_tiingo_metadata_coverage(
        tmp_path,
        symbols=["SPY", "DBC"],
        lookback_months=12,
    )

    assert audit["status"] == "pass"
    assert audit["common_start_date"] == "2006-02-03"
    assert audit["limiting_start_symbols"] == ["DBC"]
    assert audit["first_eligible_signal_date"] == "2007-02-28"
    assert audit["first_eligible_execution_date"] == "2007-03-01"


def test_hash_mismatch_fails_closed(tmp_path: Path) -> None:
    _write_snapshot(
        tmp_path,
        symbol="SPY",
        start_date="1993-01-29",
        end_date="2025-12-31",
        retrieval_id="20260101T000000000000Z",
    )

    metadata_path = next(
        (tmp_path / "data" / "raw" / "tiingo" / "eod" / "SPY").glob("*/metadata.json")
    )

    metadata_path.write_text("tampered\n", encoding="utf-8")

    audit = audit_tiingo_metadata_coverage(
        tmp_path,
        symbols=["SPY"],
    )

    assert audit["status"] == "fail"
    assert audit["symbol_count_valid"] == 0

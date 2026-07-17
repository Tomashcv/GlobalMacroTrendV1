from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any


def _serialize_json(payload: object) -> bytes:
    text = json.dumps(
        payload,
        indent=2,
        sort_keys=True,
        ensure_ascii=False,
    )

    return f"{text}\n".encode()


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temporary = path.with_name(f".{path.name}.tmp")

    with temporary.open("wb") as handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())

    os.replace(
        temporary,
        path,
    )


def store_tiingo_snapshot(
    project_root: Path,
    *,
    symbol: str,
    start_date: date,
    end_date: date,
    metadata: dict[str, Any],
    prices: list[dict[str, Any]],
) -> dict[str, Any]:
    """Write an immutable raw snapshot and checksum manifest."""
    root = project_root.resolve()
    normalized_symbol = symbol.strip().upper()

    retrieved_at = datetime.now(UTC)
    retrieval_id = retrieved_at.strftime("%Y%m%dT%H%M%S%fZ")

    raw_directory = root / "data" / "raw" / "tiingo" / "eod" / normalized_symbol / retrieval_id

    metadata_path = raw_directory / "metadata.json"

    prices_path = raw_directory / (f"prices_{start_date.isoformat()}_{end_date.isoformat()}.json")

    manifest_path = (
        root
        / "storage"
        / "manifests"
        / "tiingo"
        / "eod"
        / normalized_symbol
        / f"{retrieval_id}.json"
    )

    metadata_content = _serialize_json(metadata)
    prices_content = _serialize_json(prices)

    _atomic_write(
        metadata_path,
        metadata_content,
    )

    _atomic_write(
        prices_path,
        prices_content,
    )

    manifest = {
        "schema_version": 1,
        "mode": "research_only",
        "provider": "tiingo",
        "dataset": "eod_prices",
        "symbol": normalized_symbol,
        "retrieved_at_utc": retrieved_at.isoformat(),
        "request": {
            "metadata_endpoint": (f"/tiingo/daily/{normalized_symbol}"),
            "prices_endpoint": (f"/tiingo/daily/{normalized_symbol}/prices"),
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "resample_frequency": "daily",
        },
        "files": {
            "metadata": {
                "path": str(metadata_path.relative_to(root)),
                "sha256": _sha256(metadata_content),
                "bytes": len(metadata_content),
            },
            "prices": {
                "path": str(prices_path.relative_to(root)),
                "sha256": _sha256(prices_content),
                "bytes": len(prices_content),
                "rows": len(prices),
                "first_provider_date": prices[0]["date"],
                "last_provider_date": prices[-1]["date"],
            },
        },
    }

    _atomic_write(
        manifest_path,
        _serialize_json(manifest),
    )

    return {
        "raw_directory": raw_directory,
        "metadata_path": metadata_path,
        "prices_path": prices_path,
        "manifest_path": manifest_path,
        "manifest": manifest,
    }

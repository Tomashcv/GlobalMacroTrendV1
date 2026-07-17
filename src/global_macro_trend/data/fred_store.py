from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any


def _serialize_json(payload: object) -> bytes:
    return (
        json.dumps(
            payload,
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        )
        + "\n"
    ).encode()


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")

    with temporary.open("wb") as handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())

    os.replace(temporary, path)


def store_fred_snapshot(
    project_root: Path,
    *,
    series_id: str,
    start_date: date,
    end_date: date,
    metadata: dict[str, Any],
    observations: list[dict[str, Any]],
) -> dict[str, Any]:
    root = project_root.resolve()
    normalized_id = series_id.strip().upper()

    retrieved_at = datetime.now(UTC)
    retrieval_id = retrieved_at.strftime("%Y%m%dT%H%M%S%fZ")

    raw_directory = root / "data" / "raw" / "fred" / normalized_id / retrieval_id

    metadata_path = raw_directory / "metadata.json"

    observations_path = raw_directory / (
        f"observations_{start_date.isoformat()}_{end_date.isoformat()}.json"
    )

    manifest_path = root / "storage" / "manifests" / "fred" / normalized_id / f"{retrieval_id}.json"

    metadata_content = _serialize_json(metadata)
    observations_content = _serialize_json(observations)

    _atomic_write(metadata_path, metadata_content)
    _atomic_write(observations_path, observations_content)

    manifest = {
        "schema_version": 1,
        "mode": "research_only",
        "provider": "fred",
        "dataset": "interest_rate_series",
        "series_id": normalized_id,
        "retrieved_at_utc": retrieved_at.isoformat(),
        "request": {
            "metadata_endpoint": "/fred/series",
            "observations_endpoint": "/fred/series/observations",
            "observation_start": start_date.isoformat(),
            "observation_end": end_date.isoformat(),
            "sort_order": "asc",
        },
        "files": {
            "metadata": {
                "path": str(metadata_path.relative_to(root)),
                "sha256": _sha256(metadata_content),
                "bytes": len(metadata_content),
            },
            "observations": {
                "path": str(observations_path.relative_to(root)),
                "sha256": _sha256(observations_content),
                "bytes": len(observations_content),
                "rows": len(observations),
                "first_date": observations[0]["date"],
                "last_date": observations[-1]["date"],
                "numeric_rows": sum(row["value"] != "." for row in observations),
                "missing_value_rows": sum(row["value"] == "." for row in observations),
            },
        },
    }

    _atomic_write(
        manifest_path,
        _serialize_json(manifest),
    )

    return {
        "metadata_path": metadata_path,
        "observations_path": observations_path,
        "manifest_path": manifest_path,
        "manifest": manifest,
    }

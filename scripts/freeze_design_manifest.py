from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path

DESIGN_FILES = (
    "configs/universe_v1.yaml",
    "configs/splits_v1.yaml",
    "configs/experiments_v1.yaml",
    "configs/costs_v1.yaml",
    "docs/preregistration_v1.md",
    "docs/temporal_semantics.md",
    "docs/corporate_actions_policy.md",
    "docs/survivorship_policy.md",
    "docs/frozen_test_protocol.md",
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()

    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)

    return digest.hexdigest()


def atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")

    with temporary.open("wb") as handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())

    os.replace(temporary, path)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parents[1]

    output_path = project_root / "docs" / "manifests" / "design_freeze_v1.json"

    if output_path.exists() and not args.force:
        raise SystemExit(
            f"ERROR: {output_path} already exists. Design freezes must not be silently overwritten."
        )

    records: dict[str, dict[str, object]] = {}

    for relative_name in DESIGN_FILES:
        path = project_root / relative_name

        if not path.is_file():
            raise SystemExit(f"ERROR: missing design file: {relative_name}")

        records[relative_name] = {
            "sha256": sha256_file(path),
            "bytes": path.stat().st_size,
        }

    manifest = {
        "schema_version": 1,
        "design_id": "GlobalMacroTrendV1",
        "mode": "research_only",
        "freeze_stage": "before_full_history_download",
        "frozen_at_utc": datetime.now(UTC).isoformat(),
        "universe_common_start": "2006-02-06",
        "first_eligible_signal_date": "2007-02-28",
        "first_eligible_execution_date": "2007-03-01",
        "development_end": "2014-12-31",
        "validation_end": "2019-12-31",
        "frozen_test_start": "2020-01-01",
        "frozen_test_end": "2025-12-31",
        "frozen_test_status": "sealed",
        "files": records,
    }

    content = (
        json.dumps(
            manifest,
            indent=2,
            sort_keys=True,
        )
        + "\n"
    ).encode()

    atomic_write(output_path, content)

    print(f"Design manifest written: {output_path}")
    print(f"Manifest SHA-256: {hashlib.sha256(content).hexdigest()}")


if __name__ == "__main__":
    main()

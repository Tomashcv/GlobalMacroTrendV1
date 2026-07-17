from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import exchange_calendars as xcals


class MetadataCoverageError(ValueError):
    """Raised when provider metadata cannot support a safe universe window."""


def _parse_provider_date(value: object, *, field: str, symbol: str) -> date:
    if not isinstance(value, str) or not value.strip():
        raise MetadataCoverageError(f"{symbol}: metadata field {field} must be a non-empty string")

    normalized = value.strip()

    try:
        if "T" in normalized:
            return datetime.fromisoformat(normalized.replace("Z", "+00:00")).date()

        return date.fromisoformat(normalized)
    except ValueError as exc:
        raise MetadataCoverageError(f"{symbol}: invalid {field} value {value!r}") from exc


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()

    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)

    return digest.hexdigest()


def _find_latest_manifest(project_root: Path, symbol: str) -> Path:
    directory = project_root / "storage" / "manifests" / "tiingo" / "eod" / symbol

    candidates = sorted(directory.glob("*.json"))

    if not candidates:
        raise MetadataCoverageError(f"{symbol}: no Tiingo EOD manifest was found")

    return candidates[-1]


def _first_signal_and_execution(
    common_start_date: date,
    *,
    lookback_months: int,
) -> tuple[date, date]:
    if lookback_months < 1:
        raise ValueError("lookback_months must be positive")

    search_end = common_start_date + timedelta(days=800)

    # Explicit bounds are required because the library's default
    # historical window changes relative to the current date.
    calendar = xcals.get_calendar(
        "XNYS",
        start=common_start_date.isoformat(),
        end=search_end.isoformat(),
    )

    schedule = calendar.schedule.loc[common_start_date.isoformat() : search_end.isoformat()]

    session_dates = [label.date() for label in schedule.index]

    month_end_positions: list[int] = []

    for position in range(len(session_dates) - 1):
        current = session_dates[position]
        following = session_dates[position + 1]

        if current.month != following.month:
            month_end_positions.append(position)

    # A 12-month return needs 13 month-end observations:
    # the current observation plus the observation 12 months earlier.
    required_position = lookback_months

    if len(month_end_positions) <= required_position:
        raise MetadataCoverageError("calendar window was too short to derive first signal")

    signal_position = month_end_positions[required_position]
    signal_date = session_dates[signal_position]
    execution_date = session_dates[signal_position + 1]

    return signal_date, execution_date


def audit_tiingo_metadata_coverage(
    project_root: Path,
    *,
    symbols: list[str],
    lookback_months: int = 12,
) -> dict[str, Any]:
    root = project_root.resolve()
    normalized_symbols = [symbol.strip().upper() for symbol in symbols]

    if len(normalized_symbols) != len(set(normalized_symbols)):
        raise MetadataCoverageError("universe contains duplicate symbols")

    failures: list[str] = []
    records: list[dict[str, Any]] = []

    for symbol in normalized_symbols:
        try:
            manifest_path = _find_latest_manifest(root, symbol)

            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

            if str(manifest.get("symbol", "")).upper() != symbol:
                raise MetadataCoverageError(f"{symbol}: manifest symbol mismatch")

            metadata_entry = manifest["files"]["metadata"]
            metadata_path = root / metadata_entry["path"]

            if not metadata_path.is_file():
                raise MetadataCoverageError(
                    f"{symbol}: metadata file does not exist: {metadata_path}"
                )

            actual_hash = _sha256(metadata_path)
            expected_hash = str(metadata_entry["sha256"])

            if actual_hash != expected_hash:
                raise MetadataCoverageError(f"{symbol}: metadata SHA-256 does not match manifest")

            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))

            returned_symbol = str(metadata.get("ticker", "")).strip().upper()

            if returned_symbol != symbol:
                raise MetadataCoverageError(
                    f"{symbol}: provider returned ticker {returned_symbol!r}"
                )

            start_date = _parse_provider_date(
                metadata.get("startDate"),
                field="startDate",
                symbol=symbol,
            )

            end_date = _parse_provider_date(
                metadata.get("endDate"),
                field="endDate",
                symbol=symbol,
            )

            if start_date > end_date:
                raise MetadataCoverageError(f"{symbol}: startDate is after endDate")

            records.append(
                {
                    "symbol": symbol,
                    "name": metadata.get("name"),
                    "description": metadata.get("description"),
                    "exchange_code": metadata.get("exchangeCode"),
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "manifest_path": str(manifest_path.relative_to(root)),
                    "metadata_path": str(metadata_path.relative_to(root)),
                    "metadata_sha256": actual_hash,
                    "retrieved_at_utc": manifest.get("retrieved_at_utc"),
                }
            )

        except (
            KeyError,
            TypeError,
            json.JSONDecodeError,
            MetadataCoverageError,
        ) as exc:
            failures.append(str(exc))

    if not records:
        return {
            "schema_version": 1,
            "mode": "research_only",
            "audit": "tiingo_metadata_coverage",
            "status": "fail",
            "provider": "tiingo",
            "symbols_requested": normalized_symbols,
            "symbols_valid": [],
            "symbol_count_requested": len(normalized_symbols),
            "symbol_count_valid": 0,
            "lookback_months": lookback_months,
            "common_start_date": None,
            "common_end_date": None,
            "first_eligible_signal_date": None,
            "first_eligible_execution_date": None,
            "limiting_start_symbols": [],
            "limiting_end_symbols": [],
            "records": [],
            "failures": failures or ["no valid metadata records were available"],
        }

    start_dates = {record["symbol"]: date.fromisoformat(record["start_date"]) for record in records}

    end_dates = {record["symbol"]: date.fromisoformat(record["end_date"]) for record in records}

    common_start_date = max(start_dates.values())
    common_end_date = min(end_dates.values())

    limiting_start_symbols = sorted(
        symbol for symbol, value in start_dates.items() if value == common_start_date
    )

    limiting_end_symbols = sorted(
        symbol for symbol, value in end_dates.items() if value == common_end_date
    )

    if common_start_date > common_end_date:
        failures.append("universe has no common metadata coverage interval")
        first_signal_date = None
        first_execution_date = None
    else:
        first_signal_date, first_execution_date = _first_signal_and_execution(
            common_start_date,
            lookback_months=lookback_months,
        )

    return {
        "schema_version": 1,
        "mode": "research_only",
        "audit": "tiingo_metadata_coverage",
        "status": "pass" if not failures else "fail",
        "provider": "tiingo",
        "symbols_requested": normalized_symbols,
        "symbols_valid": [record["symbol"] for record in records],
        "symbol_count_requested": len(normalized_symbols),
        "symbol_count_valid": len(records),
        "lookback_months": lookback_months,
        "common_start_date": common_start_date.isoformat(),
        "common_end_date": common_end_date.isoformat(),
        "first_eligible_signal_date": (
            first_signal_date.isoformat() if first_signal_date is not None else None
        ),
        "first_eligible_execution_date": (
            first_execution_date.isoformat() if first_execution_date is not None else None
        ),
        "limiting_start_symbols": limiting_start_symbols,
        "limiting_end_symbols": limiting_end_symbols,
        "records": sorted(records, key=lambda item: item["symbol"]),
        "failures": failures,
    }


def render_metadata_coverage_markdown(
    audit: dict[str, Any],
) -> str:
    lines = [
        "# Tiingo metadata-coverage audit",
        "",
        f"- Status: **{str(audit['status']).upper()}**",
        f"- Provider: `{audit['provider']}`",
        (f"- Symbols: {audit['symbol_count_valid']}/{audit['symbol_count_requested']}"),
        f"- Common start: `{audit['common_start_date']}`",
        f"- Common end: `{audit['common_end_date']}`",
        (f"- Limiting start symbols: `{', '.join(audit['limiting_start_symbols'])}`"),
        (
            "- First eligible signal with "
            f"{audit['lookback_months']}m lookback: "
            f"`{audit['first_eligible_signal_date']}`"
        ),
        (f"- First eligible execution: `{audit['first_eligible_execution_date']}`"),
        "",
        "## Instrument metadata",
        "",
        "| Symbol | Exchange | Start | End | Name |",
        "|---|---|---|---|---|",
    ]

    for record in audit["records"]:
        lines.append(
            "| "
            f"{record['symbol']} | "
            f"{record['exchange_code'] or ''} | "
            f"{record['start_date']} | "
            f"{record['end_date']} | "
            f"{record['name'] or ''} |"
        )

    if audit["failures"]:
        lines.extend(["", "## Failures", ""])

        for failure in audit["failures"]:
            lines.append(f"- {failure}")

    return "\n".join(lines) + "\n"

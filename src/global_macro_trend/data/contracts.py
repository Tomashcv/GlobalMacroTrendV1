from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from numbers import Real
from typing import Any

TIINGO_EOD_REQUIRED_FIELDS = (
    "date",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "adjOpen",
    "adjHigh",
    "adjLow",
    "adjClose",
    "adjVolume",
    "divCash",
    "splitFactor",
)

_POSITIVE_FIELDS = (
    "open",
    "high",
    "low",
    "close",
    "adjOpen",
    "adjHigh",
    "adjLow",
    "adjClose",
    "splitFactor",
)

_NON_NEGATIVE_FIELDS = (
    "volume",
    "adjVolume",
    "divCash",
)


class DataContractError(ValueError):
    """Raised when provider data violates the expected raw-data contract."""


def _parse_provider_datetime(value: object, *, row_index: int) -> datetime:
    if not isinstance(value, str):
        raise DataContractError(f"row {row_index}: date must be a string")

    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise DataContractError(f"row {row_index}: invalid ISO-8601 date {value!r}") from exc

    if parsed.tzinfo is None:
        raise DataContractError(f"row {row_index}: date must include a timezone")

    return parsed


def _require_real(
    row: Mapping[str, Any],
    field: str,
    *,
    row_index: int,
) -> float:
    value = row[field]

    if isinstance(value, bool) or not isinstance(value, Real):
        raise DataContractError(f"row {row_index}: {field} must be numeric")

    return float(value)


def validate_tiingo_eod_rows(
    payload: object,
) -> list[dict[str, Any]]:
    """Validate a Tiingo EOD JSON response without altering its values."""
    if not isinstance(payload, list):
        raise DataContractError("Tiingo EOD payload must be a JSON list")

    if not payload:
        raise DataContractError("Tiingo EOD payload is empty")

    normalized: list[dict[str, Any]] = []
    previous_date: datetime | None = None
    seen_dates: set[datetime] = set()

    for row_index, raw_row in enumerate(payload):
        if not isinstance(raw_row, Mapping):
            raise DataContractError(f"row {row_index}: expected a JSON object")

        missing = sorted(set(TIINGO_EOD_REQUIRED_FIELDS) - set(raw_row))

        if missing:
            raise DataContractError(f"row {row_index}: missing fields: {', '.join(missing)}")

        row = dict(raw_row)
        row_date = _parse_provider_datetime(
            row["date"],
            row_index=row_index,
        )

        if row_date in seen_dates:
            raise DataContractError(f"row {row_index}: duplicate date {row['date']}")

        if previous_date is not None and row_date <= previous_date:
            raise DataContractError("Tiingo EOD rows must be strictly increasing by date")

        for field in _POSITIVE_FIELDS:
            value = _require_real(
                row,
                field,
                row_index=row_index,
            )

            if value <= 0:
                raise DataContractError(f"row {row_index}: {field} must be greater than zero")

        for field in _NON_NEGATIVE_FIELDS:
            value = _require_real(
                row,
                field,
                row_index=row_index,
            )

            if value < 0:
                raise DataContractError(f"row {row_index}: {field} must be non-negative")

        raw_open = float(row["open"])
        raw_high = float(row["high"])
        raw_low = float(row["low"])
        raw_close = float(row["close"])

        if raw_high < max(raw_open, raw_close, raw_low):
            raise DataContractError(f"row {row_index}: raw OHLC ordering is impossible")

        if raw_low > min(raw_open, raw_close, raw_high):
            raise DataContractError(f"row {row_index}: raw OHLC ordering is impossible")

        adj_open = float(row["adjOpen"])
        adj_high = float(row["adjHigh"])
        adj_low = float(row["adjLow"])
        adj_close = float(row["adjClose"])

        if adj_high < max(adj_open, adj_close, adj_low):
            raise DataContractError(f"row {row_index}: adjusted OHLC ordering is impossible")

        if adj_low > min(adj_open, adj_close, adj_high):
            raise DataContractError(f"row {row_index}: adjusted OHLC ordering is impossible")

        seen_dates.add(row_date)
        previous_date = row_date
        normalized.append(row)

    return normalized

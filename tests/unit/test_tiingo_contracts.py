from __future__ import annotations

from copy import deepcopy

import pytest

from global_macro_trend.data.contracts import (
    DataContractError,
    validate_tiingo_eod_rows,
)


def _row(
    date_value: str = "2012-01-03T00:00:00.000Z",
) -> dict[str, object]:
    return {
        "date": date_value,
        "open": 100.0,
        "high": 103.0,
        "low": 99.0,
        "close": 102.0,
        "volume": 1000,
        "adjOpen": 80.0,
        "adjHigh": 82.4,
        "adjLow": 79.2,
        "adjClose": 81.6,
        "adjVolume": 1250,
        "divCash": 0.0,
        "splitFactor": 1.0,
    }


def test_valid_rows_are_accepted() -> None:
    rows = [
        _row(),
        _row("2012-01-04T00:00:00.000Z"),
    ]

    assert validate_tiingo_eod_rows(rows) == rows


def test_missing_required_field_is_rejected() -> None:
    row = _row()
    del row["adjClose"]

    with pytest.raises(
        DataContractError,
        match="missing fields: adjClose",
    ):
        validate_tiingo_eod_rows([row])


def test_duplicate_date_is_rejected() -> None:
    with pytest.raises(
        DataContractError,
        match="duplicate date",
    ):
        validate_tiingo_eod_rows(
            [
                _row(),
                deepcopy(_row()),
            ]
        )


def test_unsorted_dates_are_rejected() -> None:
    rows = [
        _row("2012-01-04T00:00:00Z"),
        _row("2012-01-03T00:00:00Z"),
    ]

    with pytest.raises(
        DataContractError,
        match="strictly increasing",
    ):
        validate_tiingo_eod_rows(rows)


def test_negative_dividend_is_rejected() -> None:
    row = _row()
    row["divCash"] = -1.0

    with pytest.raises(
        DataContractError,
        match="divCash must be non-negative",
    ):
        validate_tiingo_eod_rows([row])

from __future__ import annotations

from datetime import date

import pytest

from global_macro_trend.data.fred import (
    FredDataContractError,
    validate_fred_observations,
)


def _row(
    observation_date: str,
    value: str,
) -> dict[str, str]:
    return {
        "realtime_start": "2026-07-17",
        "realtime_end": "2026-07-17",
        "date": observation_date,
        "value": value,
    }


def test_numeric_and_missing_fred_values_are_accepted() -> None:
    rows = [
        _row("2006-01-02", "."),
        _row("2006-01-03", "4.16"),
    ]

    result = validate_fred_observations(
        rows,
        series_id="DGS3MO",
        start_date=date(2006, 1, 1),
        end_date=date(2006, 1, 31),
    )

    assert result == rows


def test_unsorted_fred_dates_are_rejected() -> None:
    rows = [
        _row("2006-01-04", "4.17"),
        _row("2006-01-03", "4.16"),
    ]

    with pytest.raises(
        FredDataContractError,
        match="strictly increasing",
    ):
        validate_fred_observations(
            rows,
            series_id="DGS3MO",
            start_date=date(2006, 1, 1),
            end_date=date(2006, 1, 31),
        )


def test_non_numeric_fred_value_is_rejected() -> None:
    rows = [
        _row("2006-01-03", "not-a-number"),
    ]

    with pytest.raises(
        FredDataContractError,
        match="invalid value",
    ):
        validate_fred_observations(
            rows,
            series_id="DGS3MO",
            start_date=date(2006, 1, 1),
            end_date=date(2006, 1, 31),
        )


def test_observation_outside_window_is_rejected() -> None:
    rows = [
        _row("2020-01-02", "1.52"),
    ]

    with pytest.raises(
        FredDataContractError,
        match="outside the requested window",
    ):
        validate_fred_observations(
            rows,
            series_id="DGS3MO",
            start_date=date(2006, 1, 1),
            end_date=date(2019, 12, 31),
        )


def test_all_missing_observations_are_rejected() -> None:
    rows = [
        _row("2006-01-02", "."),
        _row("2006-01-03", "."),
    ]

    with pytest.raises(
        FredDataContractError,
        match="no numeric observations",
    ):
        validate_fred_observations(
            rows,
            series_id="DGS3MO",
            start_date=date(2006, 1, 1),
            end_date=date(2006, 1, 31),
        )

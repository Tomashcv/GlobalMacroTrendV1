from __future__ import annotations

import pandas as pd

from global_macro_trend.audits.fred_cash_rates import (
    audit_fred_cash_rate_rows,
    discount_to_investment_yield_pct,
)


def _row(date_value: str, value: str) -> dict[str, str]:
    return {
        "date": date_value,
        "value": value,
        "realtime_start": "2026-07-17",
        "realtime_end": "2026-07-17",
    }


def test_discount_conversion_is_positive_and_above_discount_quote() -> None:
    discount = pd.Series([5.0])

    converted = discount_to_investment_yield_pct(discount)

    assert converted.iloc[0] > 5.0
    assert converted.iloc[0] < 5.5


def test_compatible_rate_series_pass() -> None:
    dtb_values = pd.Series([5.00, 5.10, 4.90, 4.80])

    converted = discount_to_investment_yield_pct(dtb_values)

    dgs_rows = [
        _row(
            f"2006-01-0{index + 2}",
            f"{value + 0.02:.8f}",
        )
        for index, value in enumerate(converted)
    ]

    dtb_rows = [
        _row(
            f"2006-01-0{index + 2}",
            f"{value:.8f}",
        )
        for index, value in enumerate(dtb_values)
    ]

    audit = audit_fred_cash_rate_rows(
        dgs_rows,
        dtb_rows,
        minimum_overlap=4,
    )

    assert audit["status"] == "pass"
    assert audit["date_grid_equal"]
    assert audit["paired_numeric_count"] == 4
    assert audit["correlation"] > 0.99


def test_different_date_grids_fail() -> None:
    dgs_rows = [
        _row("2006-01-02", "5.10"),
        _row("2006-01-03", "5.20"),
    ]

    dtb_rows = [
        _row("2006-01-02", "5.00"),
        _row("2006-01-04", "5.10"),
    ]

    audit = audit_fred_cash_rate_rows(
        dgs_rows,
        dtb_rows,
        minimum_overlap=1,
    )

    assert audit["status"] == "fail"
    assert not audit["date_grid_equal"]


def test_different_missing_masks_fail() -> None:
    dgs_rows = [
        _row("2006-01-02", "."),
        _row("2006-01-03", "5.20"),
    ]

    dtb_rows = [
        _row("2006-01-02", "5.00"),
        _row("2006-01-03", "5.10"),
    ]

    audit = audit_fred_cash_rate_rows(
        dgs_rows,
        dtb_rows,
        minimum_overlap=1,
    )

    assert audit["status"] == "fail"
    assert not audit["missing_mask_equal"]
    assert any("missing-value masks differ" in failure for failure in audit["failures"])

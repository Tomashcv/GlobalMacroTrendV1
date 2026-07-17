from __future__ import annotations

import math

import pandas as pd

from global_macro_trend.canonical.monthly import (
    build_monthly_asset_decisions,
    build_monthly_calendar,
    build_monthly_periods,
)


def _split_config() -> dict[str, object]:
    return {
        "warmup": {
            "start": "2006-01-01",
            "end": "2006-12-31",
        },
        "development": {
            "start": "2007-01-01",
            "end": "2014-12-31",
        },
        "validation": {
            "start": "2015-01-01",
            "end": "2019-12-31",
        },
    }


def test_december_2019_signal_is_excluded_without_2020_execution() -> None:
    sessions = pd.DataFrame(
        {
            "session_date": [
                "2019-11-29",
                "2019-12-02",
                "2019-12-31",
            ],
            "regular_close_utc": [
                "2019-11-29T18:00:00+00:00",
                "2019-12-02T21:00:00+00:00",
                "2019-12-31T21:00:00+00:00",
            ],
            "is_month_end_session": [
                True,
                False,
                True,
            ],
            "next_session_date": [
                "2019-12-02",
                "2019-12-03",
                "2020-01-02",
            ],
            "next_regular_open_utc": [
                "2019-12-02T14:30:00+00:00",
                "2019-12-03T14:30:00+00:00",
                "2020-01-02T14:30:00+00:00",
            ],
        }
    )

    calendar = build_monthly_calendar(
        sessions,
        split_config=_split_config(),
    )

    assert len(calendar) == 1
    assert calendar.iloc[0]["signal_session_date"] == "2019-11-29"
    assert calendar.iloc[0]["execution_session_date"] == "2019-12-02"


def test_decisions_use_signal_close_and_next_open() -> None:
    calendar = pd.DataFrame(
        {
            "decision_id": ["signal_2012-03-30"],
            "signal_month": ["2012-03"],
            "signal_session_date": ["2012-03-30"],
            "signal_close_utc": ["2012-03-30T20:00:00+00:00"],
            "execution_session_date": ["2012-04-02"],
            "execution_open_utc": ["2012-04-02T13:30:00+00:00"],
            "execution_partition": ["development"],
            "has_next_pre_frozen_execution": [False],
        }
    )

    daily = pd.DataFrame(
        {
            "symbol": ["SPY", "SPY"],
            "session_date": [
                "2012-03-30",
                "2012-04-02",
            ],
            "adj_close": [100.0, 102.0],
            "adj_open": [99.0, 101.0],
        }
    )

    decisions = build_monthly_asset_decisions(
        daily,
        calendar,
    )

    assert len(decisions) == 1
    assert decisions.iloc[0]["signal_adj_close"] == 100.0
    assert decisions.iloc[0]["execution_adj_open"] == 101.0


def test_monthly_asset_and_cash_returns_are_open_to_open() -> None:
    calendar = pd.DataFrame(
        {
            "decision_id": [
                "signal_2012-03-30",
                "signal_2012-04-30",
            ],
            "signal_month": [
                "2012-03",
                "2012-04",
            ],
            "signal_session_date": [
                "2012-03-30",
                "2012-04-30",
            ],
            "signal_close_utc": [
                "2012-03-30T20:00:00+00:00",
                "2012-04-30T20:00:00+00:00",
            ],
            "execution_session_date": [
                "2012-04-02",
                "2012-05-01",
            ],
            "execution_open_utc": [
                "2012-04-02T13:30:00+00:00",
                "2012-05-01T13:30:00+00:00",
            ],
            "execution_partition": [
                "development",
                "development",
            ],
            "has_next_pre_frozen_execution": [
                True,
                False,
            ],
        }
    )

    decisions = pd.DataFrame(
        {
            "decision_id": [
                "signal_2012-03-30",
                "signal_2012-04-30",
            ],
            "symbol": ["SPY", "SPY"],
            "execution_adj_open": [100.0, 110.0],
        }
    )

    cash = pd.DataFrame(
        {
            "session_date": [
                "2012-04-02",
                "2012-05-01",
            ],
            "tbill_3m_index": [1.0, 1.001],
            "cash_zero_index": [1.0, 1.0],
        }
    )

    period_calendar, asset_periods, cash_periods = build_monthly_periods(
        calendar,
        decisions,
        cash,
    )

    assert len(period_calendar) == 1
    assert len(asset_periods) == 1
    assert len(cash_periods) == 1

    assert math.isclose(
        asset_periods.iloc[0]["gross_total_return"],
        0.10,
        rel_tol=0,
        abs_tol=1e-15,
    )

    assert math.isclose(
        cash_periods.iloc[0]["tbill_3m_period_return"],
        0.001,
        rel_tol=0,
        abs_tol=1e-15,
    )

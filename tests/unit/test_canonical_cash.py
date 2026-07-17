from __future__ import annotations

import math

import pandas as pd
import pytest

from global_macro_trend.canonical.cash import (
    CashBuildError,
    assign_strictly_lagged_rates,
    build_cash_frames,
)


def _observation(
    observation_date: str,
    value: str,
) -> dict[str, str]:
    return {
        "date": observation_date,
        "value": value,
        "realtime_start": "2026-07-17",
        "realtime_end": "2026-07-17",
    }


def test_same_day_rate_is_never_used_at_open() -> None:
    sessions = pd.DataFrame(
        {
            "session_date": [
                "2006-02-06",
                "2006-02-07",
            ],
            "regular_open_utc": [
                "2006-02-06T14:30:00+00:00",
                "2006-02-07T14:30:00+00:00",
            ],
        }
    )

    observations = [
        _observation("2006-02-03", "4.00"),
        _observation("2006-02-06", "5.00"),
        _observation("2006-02-07", "6.00"),
    ]

    assigned = assign_strictly_lagged_rates(
        sessions,
        observations,
        maximum_staleness_days=10,
    )

    assert assigned.iloc[0]["source_observation_date"] == ("2006-02-03")
    assert assigned.iloc[0]["annual_rate_pct"] == 4.0

    assert assigned.iloc[1]["source_observation_date"] == ("2006-02-06")
    assert assigned.iloc[1]["annual_rate_pct"] == 5.0


def test_weekend_accrual_uses_elapsed_calendar_days() -> None:
    assignments = pd.DataFrame(
        {
            "session_date": [
                "2006-02-03",
                "2006-02-06",
            ],
            "regular_open_utc": [
                "2006-02-03T14:30:00+00:00",
                "2006-02-06T14:30:00+00:00",
            ],
            "source_observation_date": [
                "2006-02-02",
                "2006-02-03",
            ],
            "annual_rate_pct": [3.65, 3.65],
            "rate_staleness_calendar_days": [1, 3],
        }
    )

    open_index, intervals = build_cash_frames(assignments)

    expected_return = 0.0365 * 3.0 / 365.0

    assert len(open_index) == 2
    assert len(intervals) == 1

    assert math.isclose(
        intervals.iloc[0]["tbill_3m_interval_return"],
        expected_return,
        rel_tol=0,
        abs_tol=1e-15,
    )

    assert math.isclose(
        open_index.iloc[-1]["tbill_3m_index"],
        1.0 + expected_return,
        rel_tol=0,
        abs_tol=1e-15,
    )


def test_stale_rate_fails_closed() -> None:
    sessions = pd.DataFrame(
        {
            "session_date": [
                "2006-02-20",
                "2006-02-21",
            ],
            "regular_open_utc": [
                "2006-02-20T14:30:00+00:00",
                "2006-02-21T14:30:00+00:00",
            ],
        }
    )

    observations = [
        _observation("2006-02-01", "4.00"),
    ]

    with pytest.raises(
        CashBuildError,
        match="maximum staleness",
    ):
        assign_strictly_lagged_rates(
            sessions,
            observations,
            maximum_staleness_days=10,
        )


def test_expected_final_session_fails_closed() -> None:
    assignments = pd.DataFrame(
        {
            "session_date": [
                "2006-02-03",
                "2006-02-06",
            ],
            "regular_open_utc": [
                "2006-02-03T14:30:00+00:00",
                "2006-02-06T14:30:00+00:00",
            ],
            "source_observation_date": [
                "2006-02-02",
                "2006-02-03",
            ],
            "annual_rate_pct": [3.65, 3.65],
            "rate_staleness_calendar_days": [1, 3],
        }
    )

    with pytest.raises(
        CashBuildError,
        match="does not end at 2019-12-31",
    ):
        build_cash_frames(
            assignments,
            expected_final_session="2019-12-31",
            frozen_test_start="2020-01-01",
        )

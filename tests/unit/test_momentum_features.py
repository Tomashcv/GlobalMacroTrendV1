from __future__ import annotations

import math

import pandas as pd
import pytest

from global_macro_trend.features.momentum import (
    MomentumFeatureError,
    build_absolute_momentum_features,
)


def _decisions(
    prices: list[float],
    *,
    start: str = "2006-02",
) -> pd.DataFrame:
    months = pd.period_range(
        start=start,
        periods=len(prices),
        freq="M",
    )

    records = []

    for month, price in zip(months, prices, strict=True):
        signal_date = month.end_time.date().isoformat()
        execution_date = (month + 1).start_time.date().isoformat()

        records.append(
            {
                "decision_id": f"signal_{signal_date}",
                "signal_month": str(month),
                "signal_session_date": signal_date,
                "signal_close_utc": (f"{signal_date}T21:00:00+00:00"),
                "execution_session_date": execution_date,
                "execution_open_utc": (f"{execution_date}T14:30:00+00:00"),
                "execution_partition": "development",
                "symbol": "SPY",
                "signal_adj_close": price,
            }
        )

    return pd.DataFrame.from_records(records)


def test_exact_twelve_month_total_return_is_used() -> None:
    prices = [100.0] * 12 + [110.0]

    features, summary = build_absolute_momentum_features(
        _decisions(prices),
        lookback_months=12,
        threshold=0.0,
        slot_weight=1.0,
    )

    assert len(features) == 1
    assert len(summary) == 1

    row = features.iloc[0]

    assert row["signal_month"] == "2007-02"
    assert row["lookback_signal_month"] == "2006-02"

    assert math.isclose(
        row["momentum_total_return"],
        0.10,
        rel_tol=0,
        abs_tol=1e-15,
    )

    assert bool(row["is_eligible"]) is True
    assert row["risky_target_weight"] == 1.0
    assert row["tbill_3m_fallback_weight"] == 0.0


@pytest.mark.parametrize(
    ("final_price", "expected_eligible"),
    [
        (100.0, False),
        (90.0, False),
        (110.0, True),
    ],
)
def test_threshold_is_strictly_greater_than_zero(
    final_price: float,
    expected_eligible: bool,
) -> None:
    prices = [100.0] * 12 + [final_price]

    features, summary = build_absolute_momentum_features(
        _decisions(prices),
        lookback_months=12,
        threshold=0.0,
        slot_weight=1.0,
    )

    row = features.iloc[0]

    assert bool(row["is_eligible"]) is expected_eligible

    expected_risky = 1.0 if expected_eligible else 0.0
    expected_cash = 0.0 if expected_eligible else 1.0

    assert row["risky_target_weight"] == expected_risky
    assert row["tbill_3m_fallback_weight"] == expected_cash

    assert summary.iloc[0]["total_target_weight"] == 1.0


def test_missing_calendar_month_fails_closed() -> None:
    frame = _decisions(
        [100.0] * 14,
    )

    frame = frame.loc[frame["signal_month"] != "2006-08"].reset_index(drop=True)

    with pytest.raises(
        MomentumFeatureError,
        match="not exactly 12 calendar months",
    ):
        build_absolute_momentum_features(
            frame,
            lookback_months=12,
            threshold=0.0,
            slot_weight=1.0,
        )

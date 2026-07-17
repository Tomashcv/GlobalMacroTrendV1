from __future__ import annotations

import math

import pandas as pd

from global_macro_trend.backtest.absolute_momentum import (
    simulate_absolute_momentum,
)

SYMBOLS = ("A", "B")


def _periods(
    *,
    a_returns: list[float],
    b_returns: list[float] | None = None,
    cash_returns: list[float] | None = None,
) -> pd.DataFrame:
    if b_returns is None:
        b_returns = [0.0] * len(a_returns)

    if cash_returns is None:
        cash_returns = [0.0] * len(a_returns)

    records = []

    for index, a_return in enumerate(a_returns):
        records.append(
            {
                "period_id": f"period_{index}",
                "execution_partition": "development",
                "period_start_execution_session_date": (f"2007-0{index + 3}-01"),
                "period_end_execution_session_date": (f"2007-0{index + 4}-01"),
                "A": a_return,
                "B": b_returns[index],
                "tbill_3m_period_return": (cash_returns[index]),
            }
        )

    return pd.DataFrame.from_records(records)


def _targets(
    target_pairs: list[tuple[float, float]],
) -> pd.DataFrame:
    records = []

    for index, (a_weight, b_weight) in enumerate(target_pairs):
        for symbol, weight in (
            ("A", a_weight),
            ("B", b_weight),
        ):
            records.append(
                {
                    "period_id": f"period_{index}",
                    "symbol": symbol,
                    "is_eligible": weight > 0,
                    "risky_target_weight": weight,
                    "tbill_3m_fallback_weight": (0.5 - weight),
                }
            )

    return pd.DataFrame.from_records(records)


def test_cost_is_charged_on_actual_risky_turnover() -> None:
    ledger, _ = simulate_absolute_momentum(
        _periods(a_returns=[0.0]),
        _targets([(0.5, 0.0)]),
        cost_scenario="stress",
        one_way_bps=10.0,
        symbols=SYMBOLS,
    )

    row = ledger.iloc[0]

    assert math.isclose(
        row["risky_turnover"],
        0.5,
        rel_tol=0,
        abs_tol=1e-15,
    )

    assert math.isclose(
        row["net_period_return"],
        -0.0005,
        rel_tol=0,
        abs_tol=1e-15,
    )


def test_ineligible_sleeves_accrue_tbill_return() -> None:
    ledger, _ = simulate_absolute_momentum(
        _periods(
            a_returns=[0.25],
            cash_returns=[0.01],
        ),
        _targets([(0.0, 0.0)]),
        cost_scenario="severe",
        one_way_bps=25.0,
        symbols=SYMBOLS,
    )

    row = ledger.iloc[0]

    assert row["eligible_asset_count"] == 0
    assert row["risky_turnover"] == 0.0

    assert math.isclose(
        row["net_period_return"],
        0.01,
        rel_tol=0,
        abs_tol=1e-15,
    )


def test_rebalancing_turnover_uses_drifted_weights() -> None:
    ledger, _ = simulate_absolute_momentum(
        _periods(
            a_returns=[0.10, 0.0],
            cash_returns=[0.0, 0.0],
        ),
        _targets(
            [
                (0.5, 0.0),
                (0.5, 0.0),
            ]
        ),
        cost_scenario="zero",
        one_way_bps=0.0,
        symbols=SYMBOLS,
    )

    expected_end_weight = 0.55 / 1.05
    expected_second_turnover = abs(0.5 - expected_end_weight)

    assert math.isclose(
        ledger.iloc[1]["risky_turnover"],
        expected_second_turnover,
        rel_tol=0,
        abs_tol=1e-15,
    )

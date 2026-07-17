from __future__ import annotations

import math

import pandas as pd

from global_macro_trend.backtest.baselines import (
    BaselineSpec,
    simulate_baseline,
)
from global_macro_trend.data.research_window import (
    RESEARCH_UNIVERSE,
)


def _periods(
    *,
    spy_returns: list[float],
    ief_returns: list[float] | None = None,
) -> pd.DataFrame:
    if ief_returns is None:
        ief_returns = [0.0] * len(spy_returns)

    records = []

    for index, spy_return in enumerate(spy_returns):
        record = {
            "period_id": f"period_{index}",
            "execution_partition": "development",
            "period_start_execution_session_date": (f"2007-0{index + 3}-01"),
            "period_end_execution_session_date": (f"2007-0{index + 4}-01"),
            "tbill_3m_period_return": 0.0,
            "cash_zero_period_return": 0.0,
        }

        for symbol in RESEARCH_UNIVERSE:
            record[symbol] = 0.0

        record["SPY"] = spy_return
        record["IEF"] = ief_returns[index]
        records.append(record)

    return pd.DataFrame.from_records(records)


def test_spy_buy_and_hold_charges_only_initial_purchase() -> None:
    periods = _periods(
        spy_returns=[0.0, 0.0],
    )

    ledger, _ = simulate_baseline(
        periods,
        spec=BaselineSpec(
            baseline_id="SPY_BUY_AND_HOLD",
            etf_weights={"SPY": 1.0},
            cash_id="TBILL_3M",
        ),
        cost_scenario="primary_candidate",
        one_way_bps=5.0,
    )

    assert math.isclose(
        ledger.iloc[0]["risky_turnover"],
        1.0,
    )

    assert math.isclose(
        ledger.iloc[0]["net_period_return"],
        -0.0005,
        rel_tol=0,
        abs_tol=1e-15,
    )

    assert math.isclose(
        ledger.iloc[1]["risky_turnover"],
        0.0,
        rel_tol=0,
        abs_tol=1e-15,
    )

    assert math.isclose(
        ledger.iloc[1]["net_period_return"],
        0.0,
        rel_tol=0,
        abs_tol=1e-15,
    )


def test_monthly_sixty_forty_rebalances_after_drift() -> None:
    periods = _periods(
        spy_returns=[0.10, 0.0],
        ief_returns=[0.0, 0.0],
    )

    ledger, _ = simulate_baseline(
        periods,
        spec=BaselineSpec(
            baseline_id="SIXTY_FORTY_MONTHLY",
            etf_weights={
                "SPY": 0.60,
                "IEF": 0.40,
            },
            cash_id="TBILL_3M",
        ),
        cost_scenario="zero",
        one_way_bps=0.0,
    )

    expected_spy_end_weight = 0.66 / 1.06
    expected_ief_end_weight = 0.40 / 1.06

    expected_second_turnover = abs(0.60 - expected_spy_end_weight) + abs(
        0.40 - expected_ief_end_weight
    )

    assert math.isclose(
        ledger.iloc[1]["risky_turnover"],
        expected_second_turnover,
        rel_tol=0,
        abs_tol=1e-15,
    )


def test_cash_baseline_has_zero_risky_turnover_and_cost() -> None:
    periods = _periods(
        spy_returns=[0.25, -0.10],
    )

    periods["tbill_3m_period_return"] = [
        0.001,
        0.002,
    ]

    ledger, weights = simulate_baseline(
        periods,
        spec=BaselineSpec(
            baseline_id="TBILL_3M",
            etf_weights={},
            cash_id="TBILL_3M",
        ),
        cost_scenario="severe",
        one_way_bps=25.0,
    )

    assert (ledger["risky_turnover"] == 0.0).all()
    assert (ledger["transaction_cost_fraction"] == 0.0).all()

    assert math.isclose(
        ledger.iloc[0]["net_period_return"],
        0.001,
        rel_tol=0,
        abs_tol=1e-15,
    )

    cash_weights = weights.loc[weights["asset_type"] == "CASH"]

    assert (cash_weights["target_weight"] == 1.0).all()
    assert (cash_weights["end_weight"] == 1.0).all()

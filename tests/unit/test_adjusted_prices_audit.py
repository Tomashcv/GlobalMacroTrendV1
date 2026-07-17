from __future__ import annotations

from copy import deepcopy

from global_macro_trend.audits.adjusted_prices import (
    audit_tiingo_adjusted_prices,
)


def _row(
    date_value: str,
    *,
    raw_price: float,
    factor: float,
    dividend: float = 0.0,
) -> dict[str, object]:
    adjusted_price = raw_price * factor

    return {
        "date": date_value,
        "open": raw_price,
        "high": raw_price,
        "low": raw_price,
        "close": raw_price,
        "volume": 1000,
        "adjOpen": adjusted_price,
        "adjHigh": adjusted_price,
        "adjLow": adjusted_price,
        "adjClose": adjusted_price,
        "adjVolume": 1000,
        "divCash": dividend,
        "splitFactor": 1.0,
    }


def test_dividend_reconciles_to_adjusted_return() -> None:
    rows = [
        _row(
            "2012-03-15T00:00:00Z",
            raw_price=100.0,
            factor=0.5,
        ),
        _row(
            "2012-03-16T00:00:00Z",
            raw_price=100.0,
            factor=0.505,
            dividend=1.0,
        ),
        _row(
            "2012-03-19T00:00:00Z",
            raw_price=101.0,
            factor=0.505,
        ),
    ]

    audit = audit_tiingo_adjusted_prices(
        rows,
        symbol="SPY",
    )

    assert audit["status"] == "pass"
    assert audit["factor_regime_count"] == 2
    assert audit["dividend_event_count"] == 1
    assert audit["max_dividend_return_error"] < 1e-12


def test_inconsistent_ohlc_factor_fails() -> None:
    rows = [
        _row(
            "2012-03-15T00:00:00Z",
            raw_price=100.0,
            factor=0.5,
        ),
        _row(
            "2012-03-16T00:00:00Z",
            raw_price=100.0,
            factor=0.505,
            dividend=1.0,
        ),
    ]

    broken = deepcopy(rows)
    broken[1]["adjOpen"] = 49.0

    audit = audit_tiingo_adjusted_prices(
        broken,
        symbol="SPY",
    )

    assert audit["status"] == "fail"
    assert audit["max_ohlc_factor_spread"] > 0

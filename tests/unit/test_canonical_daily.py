from __future__ import annotations

from datetime import date

from global_macro_trend.canonical.daily import (
    build_xnys_sessions,
    canonicalize_symbol_rows,
)


def _row(
    session_date: str,
    *,
    raw_close: float,
    factor: float,
) -> dict[str, object]:
    raw_open = raw_close - 1.0
    raw_high = raw_close + 1.0
    raw_low = raw_close - 2.0

    return {
        "date": f"{session_date}T00:00:00.000Z",
        "open": raw_open,
        "high": raw_high,
        "low": raw_low,
        "close": raw_close,
        "volume": 1000,
        "adjOpen": raw_open * factor,
        "adjHigh": raw_high * factor,
        "adjLow": raw_low * factor,
        "adjClose": raw_close * factor,
        "adjVolume": 1000,
        "divCash": 0.0,
        "splitFactor": 1.0,
    }


def test_xnys_month_end_maps_to_next_session() -> None:
    sessions = build_xnys_sessions(
        start_date=date(2012, 3, 29),
        end_date=date(2012, 4, 2),
    )

    month_end = sessions[sessions["session_date"] == "2012-03-30"].iloc[0]

    assert bool(month_end["is_month_end_session"])
    assert month_end["next_session_date"] == "2012-04-02"
    assert month_end["next_regular_open_utc"] == ("2012-04-02T13:30:00+00:00")


def test_symbol_rows_preserve_prices_and_provenance() -> None:
    sessions = build_xnys_sessions(
        start_date=date(2012, 3, 29),
        end_date=date(2012, 3, 30),
    )

    rows = [
        _row("2012-03-29", raw_close=100.0, factor=0.5),
        _row("2012-03-30", raw_close=102.0, factor=0.5),
    ]

    frame = canonicalize_symbol_rows(
        rows,
        sessions,
        provenance={
            "symbol": "SPY",
            "retrieval_id": "synthetic",
            "prices_sha256": "abc123",
        },
    )

    assert len(frame) == 2
    assert frame["symbol"].unique().tolist() == ["SPY"]
    assert frame.iloc[0]["raw_close"] == 100.0
    assert frame.iloc[0]["adj_close"] == 50.0
    assert frame.iloc[0]["adjustment_factor"] == 0.5
    assert frame.iloc[0]["adjustment_factor_spread"] == 0.0
    assert frame.iloc[0]["source_retrieval_id"] == "synthetic"
    assert frame.iloc[0]["source_prices_sha256"] == "abc123"

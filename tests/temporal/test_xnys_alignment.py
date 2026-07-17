from __future__ import annotations

from global_macro_trend.audits.xnys_alignment import (
    audit_xnys_alignment,
)


def _row(session_date: str) -> dict[str, str]:
    return {"date": f"{session_date}T00:00:00.000Z"}


def test_month_end_executes_at_next_session_open() -> None:
    rows = [
        _row("2012-03-29"),
        _row("2012-03-30"),
        _row("2012-04-02"),
    ]

    audit = audit_xnys_alignment(
        rows,
        symbol="SPY",
    )

    assert audit["status"] == "pass"
    assert audit["month_end_rebalance_count"] == 1

    rebalance = audit["month_end_rebalances"][0]

    assert rebalance["signal_session"] == "2012-03-30"
    assert rebalance["signal_close_utc"] == ("2012-03-30T20:00:00+00:00")
    assert rebalance["execution_session"] == "2012-04-02"
    assert rebalance["execution_open_utc"] == ("2012-04-02T13:30:00+00:00")


def test_known_early_close_is_preserved() -> None:
    rows = [
        _row("2012-07-02"),
        _row("2012-07-03"),
        _row("2012-07-05"),
    ]

    audit = audit_xnys_alignment(
        rows,
        symbol="SPY",
    )

    assert audit["status"] == "pass"
    assert audit["early_close_count"] == 1

    early_close = audit["early_close_sessions"][0]

    assert early_close["session_date"] == "2012-07-03"
    assert early_close["regular_close_utc"] == ("2012-07-03T17:00:00+00:00")


def test_missing_exchange_session_fails_closed() -> None:
    rows = [
        _row("2012-03-29"),
        _row("2012-04-02"),
    ]

    audit = audit_xnys_alignment(
        rows,
        symbol="SPY",
    )

    assert audit["status"] == "fail"
    assert audit["missing_sessions"] == ["2012-03-30"]


def test_sessions_before_dynamic_default_bound_are_supported() -> None:
    rows = [
        _row("2006-02-06"),
        _row("2006-02-07"),
    ]

    audit = audit_xnys_alignment(
        rows,
        symbol="DBC",
    )

    assert audit["status"] == "pass"
    assert audit["provider_row_count"] == 2
    assert audit["expected_xnys_session_count"] == 2
    assert audit["missing_sessions"] == []
    assert audit["non_session_dates"] == []

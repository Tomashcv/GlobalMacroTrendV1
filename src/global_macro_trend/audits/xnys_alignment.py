from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import exchange_calendars as xcals

EXCHANGE_TIMEZONE = "America/New_York"


def _parse_provider_session_label(value: object) -> tuple[date, list[str]]:
    failures: list[str] = []

    if not isinstance(value, str):
        raise ValueError("provider date must be a string")

    try:
        timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"invalid provider date: {value!r}") from exc

    if timestamp.tzinfo is None:
        failures.append(f"{value}: provider date has no timezone")
    else:
        if timestamp.astimezone(UTC).utcoffset() != timedelta(0):
            failures.append(f"{value}: provider date is not representable in UTC")

    if timestamp.timetz().replace(tzinfo=None) != time(0, 0):
        failures.append(f"{value}: expected Tiingo session label at 00:00:00")

    return timestamp.date(), failures


def _timestamp_iso(value: Any) -> str:
    return value.isoformat()


def audit_xnys_alignment(
    rows: Sequence[dict[str, Any]],
    *,
    symbol: str,
) -> dict[str, Any]:
    if not rows:
        raise ValueError("at least one provider row is required")

    failures: list[str] = []
    provider_dates: list[date] = []

    for row_index, row in enumerate(rows):
        try:
            session_date, row_failures = _parse_provider_session_label(row["date"])
        except (KeyError, ValueError) as exc:
            failures.append(f"row {row_index}: {exc}")
            continue

        failures.extend(row_failures)
        provider_dates.append(session_date)

    if not provider_dates:
        raise ValueError("no valid provider dates were found")

    if provider_dates != sorted(provider_dates):
        failures.append("provider dates are not strictly increasing")

    duplicate_dates = sorted(
        {session_date for session_date in provider_dates if provider_dates.count(session_date) > 1}
    )

    if duplicate_dates:
        failures.append(
            "duplicate provider session dates: "
            + ", ".join(item.isoformat() for item in duplicate_dates)
        )

    first_date = min(provider_dates)
    last_date = max(provider_dates)

    extended_end = last_date + timedelta(days=31)

    # Explicit bounds prevent the available historical window from
    # changing according to the date on which the audit is executed.
    calendar = xcals.get_calendar(
        "XNYS",
        start=first_date.isoformat(),
        end=extended_end.isoformat(),
    )

    schedule = calendar.schedule.loc[first_date.isoformat() : extended_end.isoformat()]

    schedule_dates = [label.date() for label in schedule.index]
    schedule_position = {
        session_date: position for position, session_date in enumerate(schedule_dates)
    }

    expected_dates = [
        session_date for session_date in schedule_dates if first_date <= session_date <= last_date
    ]

    provider_date_set = set(provider_dates)
    expected_date_set = set(expected_dates)

    missing_sessions = sorted(expected_date_set - provider_date_set)
    non_session_dates = sorted(provider_date_set - expected_date_set)

    if missing_sessions:
        failures.append(
            "missing XNYS sessions: " + ", ".join(item.isoformat() for item in missing_sessions)
        )

    if non_session_dates:
        failures.append(
            "provider dates that are not XNYS sessions: "
            + ", ".join(item.isoformat() for item in non_session_dates)
        )

    session_records: list[dict[str, Any]] = []
    month_end_rebalances: list[dict[str, Any]] = []
    early_close_sessions: list[dict[str, Any]] = []
    abnormal_open_sessions: list[dict[str, Any]] = []

    for session_date in provider_dates:
        if session_date not in schedule_position:
            continue

        position = schedule_position[session_date]

        if position + 1 >= len(schedule_dates):
            failures.append(f"{session_date}: next XNYS session unavailable")
            continue

        session_label = schedule.index[position]
        next_session_label = schedule.index[position + 1]

        schedule_row = schedule.loc[session_label]
        next_schedule_row = schedule.loc[next_session_label]

        regular_open = schedule_row["open"]
        regular_close = schedule_row["close"]
        next_regular_open = next_schedule_row["open"]

        next_session_date = next_session_label.date()

        open_local = regular_open.tz_convert(EXCHANGE_TIMEZONE)
        close_local = regular_close.tz_convert(EXCHANGE_TIMEZONE)

        is_month_end = next_session_date.month != session_date.month
        is_early_close = close_local.time() < time(16, 0)
        is_abnormal_open = open_local.time() != time(9, 30)

        record = {
            "session_date": session_date.isoformat(),
            "provider_session_label_utc": (f"{session_date.isoformat()}T00:00:00+00:00"),
            "regular_open_utc": _timestamp_iso(regular_open),
            "regular_close_utc": _timestamp_iso(regular_close),
            "regular_open_local": _timestamp_iso(open_local),
            "regular_close_local": _timestamp_iso(close_local),
            "is_month_end_session": is_month_end,
            "is_early_close": is_early_close,
            "next_session_date": next_session_date.isoformat(),
            "next_regular_open_utc": _timestamp_iso(next_regular_open),
        }

        session_records.append(record)

        if is_month_end:
            month_end_rebalances.append(
                {
                    "signal_session": session_date.isoformat(),
                    "signal_close_utc": _timestamp_iso(regular_close),
                    "execution_session": next_session_date.isoformat(),
                    "execution_open_utc": _timestamp_iso(next_regular_open),
                }
            )

        if is_early_close:
            early_close_sessions.append(
                {
                    "session_date": session_date.isoformat(),
                    "regular_close_utc": _timestamp_iso(regular_close),
                    "regular_close_local": _timestamp_iso(close_local),
                }
            )

        if is_abnormal_open:
            abnormal_open_sessions.append(
                {
                    "session_date": session_date.isoformat(),
                    "regular_open_utc": _timestamp_iso(regular_open),
                    "regular_open_local": _timestamp_iso(open_local),
                }
            )

    return {
        "schema_version": 1,
        "mode": "research_only",
        "audit": "xnys_session_alignment",
        "calendar": "XNYS",
        "exchange_timezone": EXCHANGE_TIMEZONE,
        "symbol": symbol.strip().upper(),
        "status": "pass" if not failures else "fail",
        "provider_row_count": len(rows),
        "provider_unique_session_count": len(provider_date_set),
        "expected_xnys_session_count": len(expected_dates),
        "first_session_date": first_date.isoformat(),
        "last_session_date": last_date.isoformat(),
        "missing_sessions": [item.isoformat() for item in missing_sessions],
        "non_session_dates": [item.isoformat() for item in non_session_dates],
        "month_end_rebalance_count": len(month_end_rebalances),
        "early_close_count": len(early_close_sessions),
        "abnormal_open_count": len(abnormal_open_sessions),
        "month_end_rebalances": month_end_rebalances,
        "early_close_sessions": early_close_sessions,
        "abnormal_open_sessions": abnormal_open_sessions,
        "session_records": session_records,
        "failures": failures,
    }


def render_xnys_alignment_markdown(
    audit: dict[str, Any],
) -> str:
    lines = [
        "# XNYS session-alignment audit",
        "",
        f"- Symbol: `{audit['symbol']}`",
        f"- Status: **{str(audit['status']).upper()}**",
        f"- Calendar: `{audit['calendar']}`",
        f"- Exchange timezone: `{audit['exchange_timezone']}`",
        f"- Provider rows: {audit['provider_row_count']}",
        (f"- Expected XNYS sessions: {audit['expected_xnys_session_count']}"),
        (f"- Month-end rebalances: {audit['month_end_rebalance_count']}"),
        f"- Early closes: {audit['early_close_count']}",
        f"- Abnormal opens: {audit['abnormal_open_count']}",
        "",
        "## Month-end signal and execution mapping",
        "",
        "| Signal session | Signal close UTC | Execution session | Execution open UTC |",
        "|---|---|---|---|",
    ]

    for rebalance in audit["month_end_rebalances"]:
        lines.append(
            "| "
            f"{rebalance['signal_session']} | "
            f"{rebalance['signal_close_utc']} | "
            f"{rebalance['execution_session']} | "
            f"{rebalance['execution_open_utc']} |"
        )

    if audit["failures"]:
        lines.extend(["", "## Failures", ""])

        for failure in audit["failures"]:
            lines.append(f"- {failure}")

    return "\n".join(lines) + "\n"

from __future__ import annotations

from collections.abc import Sequence
from typing import Any


def _price_factor(
    row: dict[str, Any],
    *,
    raw_field: str,
    adjusted_field: str,
) -> float:
    raw_value = float(row[raw_field])
    adjusted_value = float(row[adjusted_field])

    if raw_value <= 0:
        raise ValueError(f"{raw_field} must be positive")

    return adjusted_value / raw_value


def audit_tiingo_adjusted_prices(
    rows: Sequence[dict[str, Any]],
    *,
    symbol: str,
    factor_tolerance: float = 1e-10,
    return_tolerance: float = 1e-10,
) -> dict[str, Any]:
    """Audit Tiingo adjusted OHLC and dividend-return consistency."""
    if len(rows) < 2:
        raise ValueError("at least two rows are required")

    failures: list[str] = []
    events: list[dict[str, Any]] = []
    regimes: list[dict[str, Any]] = []

    max_factor_spread = 0.0
    max_dividend_return_error = 0.0

    previous_row: dict[str, Any] | None = None
    previous_factor: float | None = None

    regime_start = str(rows[0]["date"])
    regime_factor: float | None = None

    for index, row in enumerate(rows):
        factors = {
            "open": _price_factor(
                row,
                raw_field="open",
                adjusted_field="adjOpen",
            ),
            "high": _price_factor(
                row,
                raw_field="high",
                adjusted_field="adjHigh",
            ),
            "low": _price_factor(
                row,
                raw_field="low",
                adjusted_field="adjLow",
            ),
            "close": _price_factor(
                row,
                raw_field="close",
                adjusted_field="adjClose",
            ),
        }

        factor_values = list(factors.values())
        factor_spread = max(factor_values) - min(factor_values)
        max_factor_spread = max(max_factor_spread, factor_spread)

        if factor_spread > factor_tolerance:
            failures.append(
                f"row {index} {row['date']}: OHLC adjustment-factor spread={factor_spread:.16g}"
            )

        close_factor = factors["close"]

        if regime_factor is None:
            regime_factor = close_factor

        dividend = float(row["divCash"])
        split_factor = float(row["splitFactor"])
        has_event = dividend != 0.0 or split_factor != 1.0

        if previous_row is not None and previous_factor is not None:
            factor_changed = abs(close_factor - previous_factor) > factor_tolerance

            if factor_changed:
                regimes.append(
                    {
                        "start_date": regime_start,
                        "end_date": str(previous_row["date"]),
                        "adjustment_factor": regime_factor,
                    }
                )

                regime_start = str(row["date"])
                regime_factor = close_factor

            if factor_changed and not has_event:
                failures.append(
                    f"{row['date']}: adjustment factor changed without a dividend or split event"
                )

            if has_event and not factor_changed:
                failures.append(
                    f"{row['date']}: corporate action did not change the adjustment factor"
                )

            event_record: dict[str, Any] | None = None

            if has_event:
                event_record = {
                    "date": str(row["date"]),
                    "dividend_cash": dividend,
                    "split_factor": split_factor,
                    "previous_adjustment_factor": previous_factor,
                    "current_adjustment_factor": close_factor,
                    "factor_ratio": (close_factor / previous_factor),
                }

            if dividend != 0.0 and split_factor == 1.0:
                raw_total_return = (float(row["close"]) + dividend) / float(
                    previous_row["close"]
                ) - 1.0

                adjusted_close_return = (
                    float(row["adjClose"]) / float(previous_row["adjClose"]) - 1.0
                )

                return_error = abs(raw_total_return - adjusted_close_return)

                max_dividend_return_error = max(
                    max_dividend_return_error,
                    return_error,
                )

                if return_error > return_tolerance:
                    failures.append(
                        f"{row['date']}: dividend total-return "
                        f"reconciliation error={return_error:.16g}"
                    )

                if event_record is not None:
                    event_record.update(
                        {
                            "raw_total_return": raw_total_return,
                            "adjusted_close_return": (adjusted_close_return),
                            "absolute_return_error": return_error,
                        }
                    )

            if event_record is not None:
                events.append(event_record)

        previous_row = row
        previous_factor = close_factor

    assert previous_row is not None
    assert regime_factor is not None

    regimes.append(
        {
            "start_date": regime_start,
            "end_date": str(previous_row["date"]),
            "adjustment_factor": regime_factor,
        }
    )

    dividend_event_count = sum(float(row["divCash"]) != 0.0 for row in rows)

    split_event_count = sum(float(row["splitFactor"]) != 1.0 for row in rows)

    return {
        "schema_version": 1,
        "mode": "research_only",
        "audit": "tiingo_adjusted_prices",
        "symbol": symbol.strip().upper(),
        "status": "pass" if not failures else "fail",
        "row_count": len(rows),
        "first_provider_date": str(rows[0]["date"]),
        "last_provider_date": str(rows[-1]["date"]),
        "factor_tolerance": factor_tolerance,
        "return_tolerance": return_tolerance,
        "max_ohlc_factor_spread": max_factor_spread,
        "max_dividend_return_error": (max_dividend_return_error),
        "factor_regime_count": len(regimes),
        "dividend_event_count": dividend_event_count,
        "split_event_count": split_event_count,
        "factor_regimes": regimes,
        "corporate_action_events": events,
        "failures": failures,
    }


def render_adjusted_prices_markdown(
    audit: dict[str, Any],
) -> str:
    """Render a compact human-readable audit report."""
    lines = [
        "# Tiingo adjusted-prices audit",
        "",
        f"- Symbol: `{audit['symbol']}`",
        f"- Status: **{str(audit['status']).upper()}**",
        f"- Rows: {audit['row_count']}",
        (f"- Provider dates: `{audit['first_provider_date']}` → `{audit['last_provider_date']}`"),
        (f"- Maximum OHLC factor spread: `{audit['max_ohlc_factor_spread']:.16g}`"),
        (f"- Maximum dividend return error: `{audit['max_dividend_return_error']:.16g}`"),
        (f"- Factor regimes: {audit['factor_regime_count']}"),
        (f"- Dividend events: {audit['dividend_event_count']}"),
        (f"- Split events: {audit['split_event_count']}"),
        "",
        "## Adjustment-factor regimes",
        "",
        "| Start | End | Factor |",
        "|---|---|---:|",
    ]

    for regime in audit["factor_regimes"]:
        lines.append(
            "| "
            f"{regime['start_date']} | "
            f"{regime['end_date']} | "
            f"{regime['adjustment_factor']:.12f} |"
        )

    lines.extend(
        [
            "",
            "## Corporate-action events",
            "",
            ("| Date | Dividend | Split factor | Adjusted-return error |"),
            "|---|---:|---:|---:|",
        ]
    )

    for event in audit["corporate_action_events"]:
        return_error = event.get(
            "absolute_return_error",
            0.0,
        )

        lines.append(
            "| "
            f"{event['date']} | "
            f"{event['dividend_cash']:.8f} | "
            f"{event['split_factor']:.8f} | "
            f"{return_error:.16g} |"
        )

    if audit["failures"]:
        lines.extend(
            [
                "",
                "## Failures",
                "",
            ]
        )

        for failure in audit["failures"]:
            lines.append(f"- {failure}")

    return "\n".join(lines) + "\n"

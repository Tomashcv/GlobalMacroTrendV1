from __future__ import annotations

from collections.abc import Sequence
from datetime import date

RESEARCH_HISTORY_START = date(2006, 2, 6)
RESEARCH_HISTORY_END = date(2019, 12, 31)
FROZEN_TEST_START = date(2020, 1, 1)

RESEARCH_UNIVERSE = (
    "SPY",
    "QQQ",
    "EFA",
    "EEM",
    "IEF",
    "TLT",
    "GLD",
    "DBC",
    "VNQ",
)


class ResearchWindowError(ValueError):
    """Raised when a request violates the frozen temporal protocol."""


def validate_research_history_window(
    start_date: date,
    end_date: date,
) -> None:
    """Require the exact preregistered pre-frozen-test history window."""
    if start_date != RESEARCH_HISTORY_START:
        raise ResearchWindowError(
            f"research history must begin exactly on {RESEARCH_HISTORY_START.isoformat()}"
        )

    if end_date != RESEARCH_HISTORY_END:
        raise ResearchWindowError(
            f"research history must end exactly on {RESEARCH_HISTORY_END.isoformat()}"
        )

    if end_date >= FROZEN_TEST_START:
        raise ResearchWindowError(
            "frozen-test access is prohibited: "
            f"end date must be before {FROZEN_TEST_START.isoformat()}"
        )


def normalize_research_symbols(
    symbols: Sequence[str] | None,
) -> list[str]:
    """Validate a requested subset against the frozen universe."""
    if symbols is None or len(symbols) == 0:
        return list(RESEARCH_UNIVERSE)

    normalized = [symbol.strip().upper() for symbol in symbols]

    if any(not symbol for symbol in normalized):
        raise ResearchWindowError("symbols must not be empty")

    if len(normalized) != len(set(normalized)):
        raise ResearchWindowError("duplicate symbols are not allowed")

    unknown = sorted(set(normalized) - set(RESEARCH_UNIVERSE))

    if unknown:
        raise ResearchWindowError(
            "symbols outside the frozen universe are prohibited: " + ", ".join(unknown)
        )

    return normalized

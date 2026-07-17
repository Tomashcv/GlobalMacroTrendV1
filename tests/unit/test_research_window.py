from __future__ import annotations

from datetime import date

import pytest

from global_macro_trend.data.research_window import (
    RESEARCH_HISTORY_END,
    RESEARCH_HISTORY_START,
    RESEARCH_UNIVERSE,
    ResearchWindowError,
    normalize_research_symbols,
    validate_research_history_window,
)


def test_exact_preregistered_window_is_allowed() -> None:
    validate_research_history_window(
        RESEARCH_HISTORY_START,
        RESEARCH_HISTORY_END,
    )


def test_frozen_test_date_is_rejected() -> None:
    with pytest.raises(
        ResearchWindowError,
        match="must end exactly",
    ):
        validate_research_history_window(
            RESEARCH_HISTORY_START,
            date(2020, 1, 1),
        )


def test_modified_start_date_is_rejected() -> None:
    with pytest.raises(
        ResearchWindowError,
        match="must begin exactly",
    ):
        validate_research_history_window(
            date(2006, 2, 7),
            RESEARCH_HISTORY_END,
        )


def test_default_symbols_equal_frozen_universe() -> None:
    assert normalize_research_symbols(None) == list(RESEARCH_UNIVERSE)


def test_valid_subset_is_normalized() -> None:
    assert normalize_research_symbols(["spy", " tlt "]) == ["SPY", "TLT"]


def test_unknown_symbol_is_rejected() -> None:
    with pytest.raises(
        ResearchWindowError,
        match="outside the frozen universe",
    ):
        normalize_research_symbols(["SPY", "ARKK"])


def test_duplicate_symbol_is_rejected() -> None:
    with pytest.raises(
        ResearchWindowError,
        match="duplicate symbols",
    ):
        normalize_research_symbols(["SPY", "spy"])

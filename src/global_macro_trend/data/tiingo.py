from __future__ import annotations

from datetime import date
from typing import Any

import requests

from global_macro_trend.data.contracts import (
    validate_tiingo_eod_rows,
)

TIINGO_BASE_URL = "https://api.tiingo.com"


class TiingoDownloadError(RuntimeError):
    """Raised when a Tiingo response cannot be used safely."""


def _request_json(
    path: str,
    *,
    api_key: str,
    params: dict[str, str] | None = None,
    timeout_seconds: float = 30.0,
) -> object:
    if not api_key.strip():
        raise TiingoDownloadError("TIINGO_API_KEY is empty")

    url = f"{TIINGO_BASE_URL}/{path.lstrip('/')}"

    headers = {
        "Authorization": f"Token {api_key}",
        "Accept": "application/json",
        "User-Agent": "GlobalMacroTrendV1/0.1 research_only",
    }

    try:
        response = requests.get(
            url,
            headers=headers,
            params=params,
            timeout=timeout_seconds,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        raise TiingoDownloadError(f"Tiingo request failed for {path}: {exc}") from exc

    try:
        return response.json()
    except ValueError as exc:
        raise TiingoDownloadError(f"Tiingo returned non-JSON content for {path}") from exc


def fetch_ticker_metadata(
    symbol: str,
    *,
    api_key: str,
) -> dict[str, Any]:
    normalized_symbol = symbol.strip().upper()

    payload = _request_json(
        f"tiingo/daily/{normalized_symbol}",
        api_key=api_key,
    )

    if not isinstance(payload, dict):
        raise TiingoDownloadError("Tiingo metadata response must be a JSON object")

    returned_symbol = str(payload.get("ticker", "")).upper()

    if returned_symbol != normalized_symbol:
        raise TiingoDownloadError(
            f"metadata ticker mismatch: requested {normalized_symbol}, received {returned_symbol!r}"
        )

    return dict(payload)


def fetch_eod_prices(
    symbol: str,
    *,
    start_date: date,
    end_date: date,
    api_key: str,
) -> list[dict[str, Any]]:
    if start_date > end_date:
        raise ValueError("start_date must not be after end_date")

    normalized_symbol = symbol.strip().upper()

    payload = _request_json(
        f"tiingo/daily/{normalized_symbol}/prices",
        api_key=api_key,
        params={
            "startDate": start_date.isoformat(),
            "endDate": end_date.isoformat(),
            "format": "json",
            "resampleFreq": "daily",
        },
    )

    return validate_tiingo_eod_rows(payload)

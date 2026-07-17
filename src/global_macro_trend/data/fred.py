from __future__ import annotations

import math
from datetime import date
from typing import Any

import requests

FRED_BASE_URL = "https://api.stlouisfed.org/fred"


class FredDownloadError(RuntimeError):
    """Raised when a FRED response cannot be used safely."""


class FredDataContractError(ValueError):
    """Raised when FRED data violates the expected raw contract."""


def _request_json(
    endpoint: str,
    *,
    api_key: str,
    params: dict[str, str],
    timeout_seconds: float = 30.0,
) -> dict[str, Any]:
    if not api_key.strip():
        raise FredDownloadError("FRED_API_KEY is empty")

    request_params = {
        **params,
        "api_key": api_key,
        "file_type": "json",
    }

    url = f"{FRED_BASE_URL}/{endpoint.lstrip('/')}"

    try:
        response = requests.get(
            url,
            params=request_params,
            headers={
                "Accept": "application/json",
                "User-Agent": "GlobalMacroTrendV1/0.1 research_only",
            },
            timeout=timeout_seconds,
        )
        response.raise_for_status()
    except requests.RequestException as exc:
        raise FredDownloadError(f"FRED request failed for {endpoint}: {exc}") from exc

    try:
        payload = response.json()
    except ValueError as exc:
        raise FredDownloadError(f"FRED returned non-JSON content for {endpoint}") from exc

    if not isinstance(payload, dict):
        raise FredDownloadError(f"FRED response for {endpoint} must be a JSON object")

    if "error_code" in payload or "error_message" in payload:
        raise FredDownloadError(f"FRED API error: {payload.get('error_message', payload)}")

    return payload


def fetch_series_metadata(
    series_id: str,
    *,
    api_key: str,
) -> dict[str, Any]:
    normalized_id = series_id.strip().upper()

    payload = _request_json(
        "series",
        api_key=api_key,
        params={"series_id": normalized_id},
    )

    series_records = payload.get("seriess")

    if not isinstance(series_records, list) or len(series_records) != 1:
        raise FredDownloadError(f"{normalized_id}: expected exactly one metadata record")

    metadata = series_records[0]

    if not isinstance(metadata, dict):
        raise FredDownloadError(f"{normalized_id}: metadata record must be an object")

    returned_id = str(metadata.get("id", "")).strip().upper()

    if returned_id != normalized_id:
        raise FredDownloadError(
            f"metadata series mismatch: requested {normalized_id}, received {returned_id!r}"
        )

    return dict(metadata)


def validate_fred_observations(
    observations: object,
    *,
    series_id: str,
    start_date: date,
    end_date: date,
) -> list[dict[str, Any]]:
    normalized_id = series_id.strip().upper()

    if not isinstance(observations, list):
        raise FredDataContractError(f"{normalized_id}: observations must be a JSON list")

    if not observations:
        raise FredDataContractError(f"{normalized_id}: observation list is empty")

    validated: list[dict[str, Any]] = []
    previous_date: date | None = None
    numeric_count = 0

    for row_index, raw_row in enumerate(observations):
        if not isinstance(raw_row, dict):
            raise FredDataContractError(f"{normalized_id} row {row_index}: expected an object")

        missing = sorted({"date", "value", "realtime_start", "realtime_end"} - set(raw_row))

        if missing:
            raise FredDataContractError(
                f"{normalized_id} row {row_index}: missing fields: " + ", ".join(missing)
            )

        try:
            observation_date = date.fromisoformat(str(raw_row["date"]))
        except ValueError as exc:
            raise FredDataContractError(
                f"{normalized_id} row {row_index}: invalid date {raw_row['date']!r}"
            ) from exc

        if not start_date <= observation_date <= end_date:
            raise FredDataContractError(
                f"{normalized_id} row {row_index}: date "
                f"{observation_date} is outside the requested window"
            )

        if previous_date is not None and observation_date <= previous_date:
            raise FredDataContractError(f"{normalized_id}: dates must be strictly increasing")

        value = raw_row["value"]

        if not isinstance(value, str):
            raise FredDataContractError(f"{normalized_id} row {row_index}: value must be a string")

        if value != ".":
            try:
                numeric_value = float(value)
            except ValueError as exc:
                raise FredDataContractError(
                    f"{normalized_id} row {row_index}: invalid value {value!r}"
                ) from exc

            if not math.isfinite(numeric_value):
                raise FredDataContractError(f"{normalized_id} row {row_index}: value is not finite")

            numeric_count += 1

        previous_date = observation_date
        validated.append(dict(raw_row))

    if numeric_count == 0:
        raise FredDataContractError(f"{normalized_id}: no numeric observations were returned")

    return validated


def fetch_series_observations(
    series_id: str,
    *,
    start_date: date,
    end_date: date,
    api_key: str,
) -> list[dict[str, Any]]:
    if start_date > end_date:
        raise ValueError("start_date must not be after end_date")

    normalized_id = series_id.strip().upper()

    payload = _request_json(
        "series/observations",
        api_key=api_key,
        params={
            "series_id": normalized_id,
            "observation_start": start_date.isoformat(),
            "observation_end": end_date.isoformat(),
            "sort_order": "asc",
        },
    )

    return validate_fred_observations(
        payload.get("observations"),
        series_id=normalized_id,
        start_date=start_date,
        end_date=end_date,
    )

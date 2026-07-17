from __future__ import annotations

import hashlib
import json
import os
import subprocess
from datetime import date, time, timedelta
from pathlib import Path
from typing import Any

import exchange_calendars as xcals
import pandas as pd

from global_macro_trend.data.contracts import validate_tiingo_eod_rows
from global_macro_trend.data.research_window import (
    FROZEN_TEST_START,
    RESEARCH_HISTORY_END,
    RESEARCH_HISTORY_START,
    RESEARCH_UNIVERSE,
)

EXCHANGE_TIMEZONE = "America/New_York"


class CanonicalBuildError(ValueError):
    """Raised when verified raw inputs cannot produce canonical data."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()

    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)

    return digest.hexdigest()


def git_state(project_root: Path) -> dict[str, Any]:
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=project_root,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

        status = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=project_root,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError) as exc:
        raise CanonicalBuildError(f"could not inspect Git state: {exc}") from exc

    return {
        "commit": commit,
        "dirty": bool(status),
    }


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CanonicalBuildError(f"could not read JSON file {path}: {exc}") from exc


def _provider_session_date(value: object) -> date:
    if not isinstance(value, str):
        raise CanonicalBuildError("provider date must be a string")

    try:
        return date.fromisoformat(value[:10])
    except ValueError as exc:
        raise CanonicalBuildError(f"invalid provider date: {value!r}") from exc


def load_verified_snapshot(
    project_root: Path,
    *,
    symbol: str,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    normalized_symbol = symbol.strip().upper()

    raw_root = project_root / "data" / "raw" / "tiingo" / "eod" / normalized_symbol

    filename = (
        f"prices_{RESEARCH_HISTORY_START.isoformat()}_{RESEARCH_HISTORY_END.isoformat()}.json"
    )

    candidates = sorted(raw_root.glob(f"*/{filename}"))

    if not candidates:
        raise CanonicalBuildError(f"{normalized_symbol}: full-history raw file is missing")

    prices_path = candidates[-1]
    retrieval_id = prices_path.parent.name

    manifest_path = (
        project_root
        / "storage"
        / "manifests"
        / "tiingo"
        / "eod"
        / normalized_symbol
        / f"{retrieval_id}.json"
    )

    if not manifest_path.is_file():
        raise CanonicalBuildError(f"{normalized_symbol}: snapshot manifest is missing")

    manifest = _load_json(manifest_path)

    if str(manifest.get("symbol", "")).upper() != normalized_symbol:
        raise CanonicalBuildError(f"{normalized_symbol}: manifest symbol mismatch")

    request = manifest.get("request", {})

    if request.get("start_date") != RESEARCH_HISTORY_START.isoformat():
        raise CanonicalBuildError(f"{normalized_symbol}: manifest start date mismatch")

    if request.get("end_date") != RESEARCH_HISTORY_END.isoformat():
        raise CanonicalBuildError(f"{normalized_symbol}: manifest end date mismatch")

    prices_entry = manifest.get("files", {}).get("prices", {})

    expected_relative_path = str(prices_path.relative_to(project_root))

    if prices_entry.get("path") != expected_relative_path:
        raise CanonicalBuildError(f"{normalized_symbol}: prices path differs from manifest")

    actual_hash = sha256_file(prices_path)

    if actual_hash != prices_entry.get("sha256"):
        raise CanonicalBuildError(f"{normalized_symbol}: raw prices SHA-256 mismatch")

    if prices_path.stat().st_size != prices_entry.get("bytes"):
        raise CanonicalBuildError(f"{normalized_symbol}: raw prices byte count mismatch")

    rows = validate_tiingo_eod_rows(_load_json(prices_path))

    if len(rows) != prices_entry.get("rows"):
        raise CanonicalBuildError(f"{normalized_symbol}: raw row count differs from manifest")

    first_date = _provider_session_date(rows[0]["date"])
    last_date = _provider_session_date(rows[-1]["date"])

    if first_date != RESEARCH_HISTORY_START:
        raise CanonicalBuildError(f"{normalized_symbol}: unexpected first date {first_date}")

    if last_date != RESEARCH_HISTORY_END:
        raise CanonicalBuildError(f"{normalized_symbol}: unexpected last date {last_date}")

    provenance = {
        "symbol": normalized_symbol,
        "retrieval_id": retrieval_id,
        "manifest_path": str(manifest_path.relative_to(project_root)),
        "prices_path": expected_relative_path,
        "prices_sha256": actual_hash,
        "rows": len(rows),
        "retrieved_at_utc": manifest.get("retrieved_at_utc"),
    }

    return rows, provenance


def build_xnys_sessions(
    *,
    start_date: date = RESEARCH_HISTORY_START,
    end_date: date = RESEARCH_HISTORY_END,
) -> pd.DataFrame:
    if start_date > end_date:
        raise CanonicalBuildError("session start is after session end")

    extended_end = end_date + timedelta(days=10)

    calendar = xcals.get_calendar(
        "XNYS",
        start=start_date.isoformat(),
        end=extended_end.isoformat(),
    )

    schedule = calendar.schedule.loc[start_date.isoformat() : extended_end.isoformat()]

    labels = list(schedule.index)
    records: list[dict[str, Any]] = []

    for position, label in enumerate(labels):
        session_date = label.date()

        if session_date > end_date:
            break

        if position + 1 >= len(labels):
            raise CanonicalBuildError(f"next XNYS session is unavailable after {session_date}")

        row = schedule.loc[label]
        next_label = labels[position + 1]
        next_row = schedule.loc[next_label]

        regular_open_utc = row["open"]
        regular_close_utc = row["close"]

        regular_open_local = regular_open_utc.tz_convert(EXCHANGE_TIMEZONE)
        regular_close_local = regular_close_utc.tz_convert(EXCHANGE_TIMEZONE)

        next_session_date = next_label.date()

        records.append(
            {
                "session_date": session_date.isoformat(),
                "regular_open_utc": regular_open_utc.isoformat(),
                "regular_close_utc": regular_close_utc.isoformat(),
                "regular_open_local": regular_open_local.isoformat(),
                "regular_close_local": regular_close_local.isoformat(),
                "is_early_close": (regular_close_local.time() < time(16, 0)),
                "is_month_end_session": (next_session_date.month != session_date.month),
                "next_session_date": next_session_date.isoformat(),
                "next_regular_open_utc": next_row["open"].isoformat(),
            }
        )

    frame = pd.DataFrame.from_records(records)

    if frame.empty:
        raise CanonicalBuildError("XNYS session frame is empty")

    if frame["session_date"].duplicated().any():
        raise CanonicalBuildError("duplicate XNYS session dates")

    return frame


def canonicalize_symbol_rows(
    rows: list[dict[str, Any]],
    sessions: pd.DataFrame,
    *,
    provenance: dict[str, Any],
) -> pd.DataFrame:
    symbol = str(provenance["symbol"]).upper()

    provider_dates = [_provider_session_date(row["date"]).isoformat() for row in rows]

    expected_dates = sessions["session_date"].tolist()

    if provider_dates != expected_dates:
        missing = sorted(set(expected_dates) - set(provider_dates))
        extra = sorted(set(provider_dates) - set(expected_dates))

        raise CanonicalBuildError(
            f"{symbol}: provider/XNYS date-grid mismatch; missing={missing[:5]} extra={extra[:5]}"
        )

    session_lookup = sessions.set_index("session_date").to_dict(orient="index")

    canonical_records: list[dict[str, Any]] = []

    for row, session_date in zip(rows, provider_dates, strict=True):
        session = session_lookup[session_date]

        raw_open = float(row["open"])
        raw_high = float(row["high"])
        raw_low = float(row["low"])
        raw_close = float(row["close"])

        adj_open = float(row["adjOpen"])
        adj_high = float(row["adjHigh"])
        adj_low = float(row["adjLow"])
        adj_close = float(row["adjClose"])

        factors = (
            adj_open / raw_open,
            adj_high / raw_high,
            adj_low / raw_low,
            adj_close / raw_close,
        )

        canonical_records.append(
            {
                "symbol": symbol,
                "session_date": session_date,
                "provider_session_label_utc": row["date"],
                "regular_open_utc": session["regular_open_utc"],
                "regular_close_utc": session["regular_close_utc"],
                "regular_open_local": session["regular_open_local"],
                "regular_close_local": session["regular_close_local"],
                "is_early_close": bool(session["is_early_close"]),
                "is_month_end_session": bool(session["is_month_end_session"]),
                "next_session_date": session["next_session_date"],
                "next_regular_open_utc": session["next_regular_open_utc"],
                "raw_open": raw_open,
                "raw_high": raw_high,
                "raw_low": raw_low,
                "raw_close": raw_close,
                "raw_volume": float(row["volume"]),
                "adj_open": adj_open,
                "adj_high": adj_high,
                "adj_low": adj_low,
                "adj_close": adj_close,
                "adj_volume": float(row["adjVolume"]),
                "dividend_cash": float(row["divCash"]),
                "split_factor": float(row["splitFactor"]),
                "adjustment_factor": factors[-1],
                "adjustment_factor_spread": (max(factors) - min(factors)),
                "source_provider": "tiingo",
                "source_retrieval_id": provenance["retrieval_id"],
                "source_prices_sha256": provenance["prices_sha256"],
            }
        )

    frame = pd.DataFrame.from_records(canonical_records)

    if frame.duplicated(["symbol", "session_date"]).any():
        raise CanonicalBuildError(f"{symbol}: duplicate canonical primary keys")

    return frame


def build_canonical_daily(
    project_root: Path,
) -> tuple[pd.DataFrame, pd.DataFrame, list[dict[str, Any]]]:
    sessions = build_xnys_sessions()
    symbol_frames: list[pd.DataFrame] = []
    provenance_records: list[dict[str, Any]] = []

    for symbol in RESEARCH_UNIVERSE:
        rows, provenance = load_verified_snapshot(
            project_root,
            symbol=symbol,
        )

        symbol_frame = canonicalize_symbol_rows(
            rows,
            sessions,
            provenance=provenance,
        )

        symbol_frames.append(symbol_frame)
        provenance_records.append(provenance)

    daily = pd.concat(symbol_frames, ignore_index=True)

    daily = daily.sort_values(
        ["session_date", "symbol"],
        kind="stable",
    ).reset_index(drop=True)

    expected_rows = len(sessions) * len(RESEARCH_UNIVERSE)

    if len(daily) != expected_rows:
        raise CanonicalBuildError(f"canonical rows={len(daily)}, expected={expected_rows}")

    counts = daily.groupby("symbol")["session_date"].nunique()

    if set(counts.index) != set(RESEARCH_UNIVERSE):
        raise CanonicalBuildError("canonical universe is incomplete")

    if counts.nunique() != 1 or counts.iloc[0] != len(sessions):
        raise CanonicalBuildError("symbols do not share the complete canonical date grid")

    forbidden = daily[daily["session_date"] >= FROZEN_TEST_START.isoformat()]

    if not forbidden.empty:
        raise CanonicalBuildError("canonical data contains frozen-test session dates")

    return daily, sessions, provenance_records


def _atomic_parquet(frame: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")

    frame.to_parquet(
        temporary,
        index=False,
        engine="pyarrow",
        compression="zstd",
    )

    os.replace(temporary, path)


def _atomic_json(payload: dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")

    content = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode()

    with temporary.open("wb") as handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())

    os.replace(temporary, path)


def write_canonical_daily(
    project_root: Path,
) -> dict[str, Any]:
    root = project_root.resolve()
    state = git_state(root)

    if state["dirty"]:
        raise CanonicalBuildError("Git working tree must be clean before building canonical data")

    daily, sessions, provenance = build_canonical_daily(root)

    canonical_root = root / "data" / "canonical"

    daily_path = canonical_root / "etf_daily_pre_frozen.parquet"
    sessions_path = canonical_root / "xnys_sessions_pre_frozen.parquet"

    _atomic_parquet(daily, daily_path)
    _atomic_parquet(sessions, sessions_path)

    manifest_path = root / "storage" / "manifests" / "canonical" / "etf_daily_pre_frozen.json"

    manifest = {
        "schema_version": 1,
        "mode": "research_only",
        "dataset": "etf_daily_pre_frozen",
        "git_commit": state["commit"],
        "git_dirty": False,
        "window": {
            "start": RESEARCH_HISTORY_START.isoformat(),
            "end": RESEARCH_HISTORY_END.isoformat(),
            "frozen_test_start": FROZEN_TEST_START.isoformat(),
            "frozen_test_accessed": False,
        },
        "symbols": list(RESEARCH_UNIVERSE),
        "symbol_count": len(RESEARCH_UNIVERSE),
        "session_count": len(sessions),
        "daily_row_count": len(daily),
        "month_end_session_count": int(sessions["is_month_end_session"].sum()),
        "early_close_count": int(sessions["is_early_close"].sum()),
        "files": {
            "daily": {
                "path": str(daily_path.relative_to(root)),
                "sha256": sha256_file(daily_path),
                "bytes": daily_path.stat().st_size,
                "rows": len(daily),
            },
            "sessions": {
                "path": str(sessions_path.relative_to(root)),
                "sha256": sha256_file(sessions_path),
                "bytes": sessions_path.stat().st_size,
                "rows": len(sessions),
            },
        },
        "input_snapshots": provenance,
    }

    _atomic_json(manifest, manifest_path)

    return {
        "daily_path": daily_path,
        "sessions_path": sessions_path,
        "manifest_path": manifest_path,
        "manifest": manifest,
    }

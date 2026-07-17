from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from global_macro_trend.audits.fred_cash_rates import (
    load_verified_fred_snapshot,
    observations_to_frame,
)
from global_macro_trend.canonical.daily import (
    git_state,
    sha256_file,
)
from global_macro_trend.data.research_window import (
    FROZEN_TEST_START,
    RESEARCH_HISTORY_END,
    RESEARCH_HISTORY_START,
)


class CashBuildError(ValueError):
    """Raised when a causal canonical cash index cannot be built."""


def _load_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CashBuildError(f"could not read JSON file {path}: {exc}") from exc

    if not isinstance(payload, dict):
        raise CashBuildError(f"{path} must contain a JSON object")

    return payload


def load_cash_config(project_root: Path) -> dict[str, Any]:
    path = project_root / "configs" / "cash_v1.yaml"

    try:
        payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise CashBuildError(f"could not read cash configuration: {exc}") from exc

    if not isinstance(payload, dict):
        raise CashBuildError("cash configuration must be a mapping")

    expected = {
        "series_id": "DGS3MO",
        "rate_selection": ("latest_numeric_observation_strictly_before_session_date"),
        "same_day_observation_allowed": False,
        "method": "simple_interest",
        "day_count": "ACT_365_FIXED",
    }

    actual = {
        "series_id": payload["primary_series"]["series_id"],
        "rate_selection": payload["temporal_policy"]["rate_selection"],
        "same_day_observation_allowed": payload["temporal_policy"]["same_day_observation_allowed"],
        "method": payload["accrual"]["method"],
        "day_count": payload["accrual"]["day_count"],
    }

    if actual != expected:
        raise CashBuildError(f"cash configuration differs from V1 policy: {actual}")

    return payload


def load_verified_sessions(
    project_root: Path,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    manifest_path = (
        project_root / "storage" / "manifests" / "canonical" / "etf_daily_pre_frozen.json"
    )

    manifest = _load_json(manifest_path)
    entry = manifest["files"]["sessions"]
    sessions_path = project_root / entry["path"]

    if not sessions_path.is_file():
        raise CashBuildError("canonical sessions file is missing")

    if sha256_file(sessions_path) != entry["sha256"]:
        raise CashBuildError("canonical sessions SHA-256 differs from manifest")

    if sessions_path.stat().st_size != entry["bytes"]:
        raise CashBuildError("canonical sessions byte count differs from manifest")

    sessions = pd.read_parquet(sessions_path)

    if len(sessions) != entry["rows"]:
        raise CashBuildError("canonical sessions row count differs from manifest")

    sessions = sessions.sort_values(
        "session_date",
        kind="stable",
    ).reset_index(drop=True)

    if sessions["session_date"].duplicated().any():
        raise CashBuildError("duplicate canonical session dates")

    if sessions.iloc[0]["session_date"] != (RESEARCH_HISTORY_START.isoformat()):
        raise CashBuildError("unexpected first canonical session")

    if sessions.iloc[-1]["session_date"] != (RESEARCH_HISTORY_END.isoformat()):
        raise CashBuildError("unexpected last canonical session")

    return sessions, {
        "manifest_path": str(manifest_path.relative_to(project_root)),
        "sessions_path": str(sessions_path.relative_to(project_root)),
        "sessions_sha256": entry["sha256"],
        "session_count": len(sessions),
        "source_git_commit": manifest["git_commit"],
    }


def assign_strictly_lagged_rates(
    sessions: pd.DataFrame,
    observations: list[dict[str, Any]],
    *,
    maximum_staleness_days: int,
) -> pd.DataFrame:
    if maximum_staleness_days < 1:
        raise CashBuildError("maximum staleness must be at least one day")

    session_frame = sessions[["session_date", "regular_open_utc"]].copy()

    session_frame["session_timestamp"] = pd.to_datetime(
        session_frame["session_date"],
        format="%Y-%m-%d",
    )

    rates = observations_to_frame(
        observations,
        series_id="DGS3MO",
    ).rename(columns={"value_pct": "annual_rate_pct"})

    rates = rates.dropna(subset=["annual_rate_pct"])[["observation_date", "annual_rate_pct"]].copy()

    assignments = pd.merge_asof(
        session_frame.sort_values("session_timestamp"),
        rates.sort_values("observation_date"),
        left_on="session_timestamp",
        right_on="observation_date",
        direction="backward",
        allow_exact_matches=False,
    )

    if assignments["annual_rate_pct"].isna().any():
        missing = assignments.loc[
            assignments["annual_rate_pct"].isna(),
            "session_date",
        ].tolist()

        raise CashBuildError(
            "no strictly prior DGS3MO observation for sessions: " + ", ".join(missing[:5])
        )

    assignments["rate_staleness_calendar_days"] = (
        assignments["session_timestamp"] - assignments["observation_date"]
    ).dt.days

    if (assignments["rate_staleness_calendar_days"] <= 0).any():
        raise CashBuildError("same-day or future rate observation was assigned")

    stale = assignments[assignments["rate_staleness_calendar_days"] > maximum_staleness_days]

    if not stale.empty:
        examples = stale[
            [
                "session_date",
                "observation_date",
                "rate_staleness_calendar_days",
            ]
        ].head()

        raise CashBuildError(
            "DGS3MO observation exceeded maximum staleness: "
            + examples.to_dict(orient="records").__repr__()
        )

    assignments["source_observation_date"] = assignments["observation_date"].dt.strftime("%Y-%m-%d")

    return assignments[
        [
            "session_date",
            "regular_open_utc",
            "source_observation_date",
            "annual_rate_pct",
            "rate_staleness_calendar_days",
        ]
    ].reset_index(drop=True)


def build_cash_frames(
    assignments: pd.DataFrame,
    *,
    expected_final_session: str | None = None,
    frozen_test_start: str | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    if len(assignments) < 2:
        raise CashBuildError("at least two session openings are required")

    frame = assignments.copy()

    frame["regular_open_timestamp"] = pd.to_datetime(
        frame["regular_open_utc"],
        utc=True,
    )

    if not frame["regular_open_timestamp"].is_monotonic_increasing:
        raise CashBuildError("regular-session openings are not increasing")

    index_values = [1.0]
    interval_records: list[dict[str, Any]] = []

    for position in range(len(frame) - 1):
        current = frame.iloc[position]
        following = frame.iloc[position + 1]

        start_open = current["regular_open_timestamp"]
        end_open = following["regular_open_timestamp"]

        elapsed_days = (end_open - start_open).total_seconds() / 86_400.0

        if elapsed_days <= 0:
            raise CashBuildError("cash accrual interval must be positive")

        annual_rate_decimal = float(current["annual_rate_pct"]) / 100.0

        interval_return = annual_rate_decimal * elapsed_days / 365.0

        if 1.0 + interval_return <= 0:
            raise CashBuildError("cash interval return would destroy the index")

        index_start = index_values[-1]
        index_end = index_start * (1.0 + interval_return)
        index_values.append(index_end)

        interval_records.append(
            {
                "interval_start_session_date": current["session_date"],
                "interval_end_session_date": following["session_date"],
                "interval_start_open_utc": (start_open.isoformat()),
                "interval_end_open_utc": (end_open.isoformat()),
                "elapsed_calendar_days": elapsed_days,
                "source_series_id": "DGS3MO",
                "source_observation_date": current["source_observation_date"],
                "annual_rate_pct": float(current["annual_rate_pct"]),
                "rate_staleness_calendar_days": int(current["rate_staleness_calendar_days"]),
                "year_fraction_act_365": (elapsed_days / 365.0),
                "tbill_3m_interval_return": interval_return,
                "cash_zero_interval_return": 0.0,
                "tbill_3m_index_start": index_start,
                "tbill_3m_index_end": index_end,
            }
        )

    open_index = frame[
        [
            "session_date",
            "regular_open_utc",
            "source_observation_date",
            "annual_rate_pct",
            "rate_staleness_calendar_days",
        ]
    ].copy()

    open_index["source_series_id"] = "DGS3MO"
    open_index["tbill_3m_index"] = index_values
    open_index["cash_zero_index"] = 1.0

    intervals = pd.DataFrame.from_records(interval_records)

    if (
        expected_final_session is not None
        and intervals.iloc[-1]["interval_end_session_date"] != expected_final_session
    ):
        raise CashBuildError(f"final cash interval does not end at {expected_final_session}")

    if (
        frozen_test_start is not None
        and (intervals["interval_end_session_date"] >= frozen_test_start).any()
    ):
        raise CashBuildError("cash intervals contain frozen-test dates")

    if open_index.isna().any().any():
        raise CashBuildError("cash open-index data contains nulls")

    if intervals.isna().any().any():
        raise CashBuildError("cash interval data contains nulls")

    return open_index, intervals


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


def write_canonical_cash(
    project_root: Path,
) -> dict[str, Any]:
    root = project_root.resolve()
    state = git_state(root)

    if state["dirty"]:
        raise CashBuildError("Git working tree must be clean before building cash data")

    config = load_cash_config(root)
    config_path = root / "configs" / "cash_v1.yaml"
    methodology_path = root / "docs" / "cash_methodology.md"

    sessions, sessions_provenance = load_verified_sessions(root)

    _, observations, fred_provenance = load_verified_fred_snapshot(
        root,
        series_id="DGS3MO",
    )

    maximum_staleness = int(config["temporal_policy"]["maximum_staleness_calendar_days"])

    assignments = assign_strictly_lagged_rates(
        sessions,
        observations,
        maximum_staleness_days=maximum_staleness,
    )

    open_index, intervals = build_cash_frames(
        assignments,
        expected_final_session=(RESEARCH_HISTORY_END.isoformat()),
        frozen_test_start=FROZEN_TEST_START.isoformat(),
    )

    canonical_root = root / "data" / "canonical"

    open_index_path = canonical_root / "cash_open_index_pre_frozen.parquet"

    intervals_path = canonical_root / "cash_intervals_pre_frozen.parquet"

    _atomic_parquet(open_index, open_index_path)
    _atomic_parquet(intervals, intervals_path)

    manifest_path = root / "storage" / "manifests" / "canonical" / "cash_pre_frozen.json"

    manifest = {
        "schema_version": 1,
        "mode": "research_only",
        "dataset": "cash_pre_frozen",
        "git_commit": state["commit"],
        "git_dirty": False,
        "frozen_test_accessed": False,
        "window": {
            "first_session": open_index.iloc[0]["session_date"],
            "last_session": open_index.iloc[-1]["session_date"],
            "interval_count": len(intervals),
        },
        "methodology": {
            "primary_series": "DGS3MO",
            "rate_selection": ("latest numeric observation strictly before session date"),
            "accrual": "simple ACT/365 Fixed",
            "maximum_staleness_calendar_days": (maximum_staleness),
        },
        "summary": {
            "session_count": len(open_index),
            "interval_count": len(intervals),
            "minimum_annual_rate_pct": float(open_index["annual_rate_pct"].min()),
            "maximum_annual_rate_pct": float(open_index["annual_rate_pct"].max()),
            "maximum_rate_staleness_days": int(open_index["rate_staleness_calendar_days"].max()),
            "final_tbill_3m_index": float(open_index.iloc[-1]["tbill_3m_index"]),
            "final_cash_zero_index": 1.0,
        },
        "policy_files": {
            "cash_config": {
                "path": str(config_path.relative_to(root)),
                "sha256": sha256_file(config_path),
            },
            "cash_methodology": {
                "path": str(methodology_path.relative_to(root)),
                "sha256": sha256_file(methodology_path),
            },
        },
        "input_sessions": sessions_provenance,
        "input_fred_snapshot": fred_provenance,
        "files": {
            "open_index": {
                "path": str(open_index_path.relative_to(root)),
                "sha256": sha256_file(open_index_path),
                "bytes": open_index_path.stat().st_size,
                "rows": len(open_index),
            },
            "intervals": {
                "path": str(intervals_path.relative_to(root)),
                "sha256": sha256_file(intervals_path),
                "bytes": intervals_path.stat().st_size,
                "rows": len(intervals),
            },
        },
    }

    _atomic_json(manifest, manifest_path)

    return {
        "open_index_path": open_index_path,
        "intervals_path": intervals_path,
        "manifest_path": manifest_path,
        "manifest": manifest,
    }

from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from global_macro_trend.canonical.cash import load_verified_sessions
from global_macro_trend.canonical.daily import git_state, sha256_file
from global_macro_trend.data.research_window import (
    FROZEN_TEST_START,
    RESEARCH_UNIVERSE,
)

EXPECTED_MONTHLY_DECISIONS = 166
EXPECTED_COMPLETE_PERIODS = 165


class MonthlyBuildError(ValueError):
    """Raised when canonical monthly data cannot be built safely."""


def _load_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MonthlyBuildError(f"could not read JSON file {path}: {exc}") from exc

    if not isinstance(payload, dict):
        raise MonthlyBuildError(f"{path} must contain a JSON object")

    return payload


def _verify_parquet(
    project_root: Path,
    *,
    manifest: dict[str, Any],
    file_key: str,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    entry = manifest["files"][file_key]
    path = project_root / entry["path"]

    if not path.is_file():
        raise MonthlyBuildError(f"verified input is missing: {path}")

    actual_hash = sha256_file(path)

    if actual_hash != entry["sha256"]:
        raise MonthlyBuildError(f"{file_key}: SHA-256 differs from manifest")

    if path.stat().st_size != entry["bytes"]:
        raise MonthlyBuildError(f"{file_key}: byte count differs from manifest")

    frame = pd.read_parquet(path)

    if len(frame) != entry["rows"]:
        raise MonthlyBuildError(f"{file_key}: row count differs from manifest")

    provenance = {
        "path": str(path.relative_to(project_root)),
        "sha256": actual_hash,
        "bytes": path.stat().st_size,
        "rows": len(frame),
    }

    return frame, provenance


def load_verified_daily(
    project_root: Path,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    manifest_path = (
        project_root / "storage" / "manifests" / "canonical" / "etf_daily_pre_frozen.json"
    )

    manifest = _load_json(manifest_path)

    if manifest.get("dataset") != "etf_daily_pre_frozen":
        raise MonthlyBuildError("unexpected canonical daily dataset")

    daily, provenance = _verify_parquet(
        project_root,
        manifest=manifest,
        file_key="daily",
    )

    provenance["manifest_path"] = str(manifest_path.relative_to(project_root))
    provenance["source_git_commit"] = manifest["git_commit"]

    return daily, provenance


def load_verified_cash_open_index(
    project_root: Path,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    manifest_path = project_root / "storage" / "manifests" / "canonical" / "cash_pre_frozen.json"

    manifest = _load_json(manifest_path)

    if manifest.get("dataset") != "cash_pre_frozen":
        raise MonthlyBuildError("unexpected canonical cash dataset")

    cash, provenance = _verify_parquet(
        project_root,
        manifest=manifest,
        file_key="open_index",
    )

    provenance["manifest_path"] = str(manifest_path.relative_to(project_root))
    provenance["source_git_commit"] = manifest["git_commit"]

    return cash, provenance


def load_split_config(
    project_root: Path,
) -> tuple[dict[str, Any], dict[str, Any]]:
    path = project_root / "configs" / "splits_v1.yaml"

    try:
        payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise MonthlyBuildError(f"could not read split configuration: {exc}") from exc

    if not isinstance(payload, dict):
        raise MonthlyBuildError("split configuration must be a mapping")

    return payload, {
        "path": str(path.relative_to(project_root)),
        "sha256": sha256_file(path),
    }


def execution_partition(
    execution_date: str,
    split_config: dict[str, Any],
) -> str:
    parsed = date.fromisoformat(execution_date)

    for partition in (
        "warmup",
        "development",
        "validation",
    ):
        section = split_config[partition]
        start = date.fromisoformat(str(section["start"]))
        end = date.fromisoformat(str(section["end"]))

        if start <= parsed <= end:
            return partition

    raise MonthlyBuildError(f"execution date {execution_date} is outside the pre-frozen partitions")


def build_monthly_calendar(
    sessions: pd.DataFrame,
    *,
    split_config: dict[str, Any],
    frozen_test_start: str = FROZEN_TEST_START.isoformat(),
) -> pd.DataFrame:
    required = {
        "session_date",
        "regular_close_utc",
        "is_month_end_session",
        "next_session_date",
        "next_regular_open_utc",
    }

    missing = sorted(required - set(sessions.columns))

    if missing:
        raise MonthlyBuildError("canonical sessions are missing columns: " + ", ".join(missing))

    maximum_available_session = str(sessions["session_date"].max())

    month_ends = sessions.loc[sessions["is_month_end_session"].astype(bool)].copy()

    calendar = pd.DataFrame(
        {
            "decision_id": ("signal_" + month_ends["session_date"].astype(str)),
            "signal_month": (
                pd.to_datetime(
                    month_ends["session_date"],
                    format="%Y-%m-%d",
                )
                .dt.to_period("M")
                .astype(str)
            ),
            "signal_session_date": (month_ends["session_date"].astype(str)),
            "signal_close_utc": (month_ends["regular_close_utc"].astype(str)),
            "execution_session_date": (month_ends["next_session_date"].astype(str)),
            "execution_open_utc": (month_ends["next_regular_open_utc"].astype(str)),
        }
    )

    calendar = calendar.loc[
        (calendar["execution_session_date"] <= maximum_available_session)
        & (calendar["execution_session_date"] < frozen_test_start)
    ].copy()

    calendar = calendar.sort_values(
        "execution_session_date",
        kind="stable",
    ).reset_index(drop=True)

    if calendar.empty:
        raise MonthlyBuildError("monthly decision calendar is empty")

    if calendar["decision_id"].duplicated().any():
        raise MonthlyBuildError("duplicate monthly decision IDs")

    if calendar["execution_session_date"].duplicated().any():
        raise MonthlyBuildError("duplicate monthly execution dates")

    invalid_order = calendar["execution_session_date"] <= calendar["signal_session_date"]

    if invalid_order.any():
        raise MonthlyBuildError("monthly execution must occur after signal close")

    calendar["execution_partition"] = [
        execution_partition(value, split_config) for value in calendar["execution_session_date"]
    ]

    calendar["has_next_pre_frozen_execution"] = True
    calendar.loc[
        calendar.index[-1],
        "has_next_pre_frozen_execution",
    ] = False

    return calendar


def build_monthly_asset_decisions(
    daily: pd.DataFrame,
    calendar: pd.DataFrame,
    *,
    expected_symbols: int | None = None,
) -> pd.DataFrame:
    required = {
        "symbol",
        "session_date",
        "adj_close",
        "adj_open",
    }

    missing = sorted(required - set(daily.columns))

    if missing:
        raise MonthlyBuildError("canonical daily data are missing columns: " + ", ".join(missing))

    signal_prices = daily[["symbol", "session_date", "adj_close"]].rename(
        columns={
            "session_date": "signal_session_date",
            "adj_close": "signal_adj_close",
        }
    )

    execution_prices = daily[["symbol", "session_date", "adj_open"]].rename(
        columns={
            "session_date": "execution_session_date",
            "adj_open": "execution_adj_open",
        }
    )

    decisions = calendar.merge(
        signal_prices,
        on="signal_session_date",
        how="left",
        validate="one_to_many",
    )

    decisions = decisions.merge(
        execution_prices,
        on=["symbol", "execution_session_date"],
        how="left",
        validate="many_to_one",
    )

    decisions = decisions.sort_values(
        ["execution_session_date", "symbol"],
        kind="stable",
    ).reset_index(drop=True)

    if expected_symbols is not None:
        expected_rows = len(calendar) * expected_symbols

        if len(decisions) != expected_rows:
            raise MonthlyBuildError(
                f"monthly asset decision rows={len(decisions)}, expected={expected_rows}"
            )

    if decisions[["signal_adj_close", "execution_adj_open"]].isna().any().any():
        raise MonthlyBuildError("monthly asset decisions contain missing prices")

    if (decisions["signal_adj_close"] <= 0).any() or (decisions["execution_adj_open"] <= 0).any():
        raise MonthlyBuildError("monthly adjusted prices must be positive")

    if decisions.duplicated(["decision_id", "symbol"]).any():
        raise MonthlyBuildError("duplicate monthly asset-decision keys")

    return decisions


def build_monthly_periods(
    calendar: pd.DataFrame,
    decisions: pd.DataFrame,
    cash_open_index: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    if len(calendar) < 2:
        raise MonthlyBuildError("at least two monthly decisions are required")

    start_rows = calendar.iloc[:-1].reset_index(drop=True)
    end_rows = calendar.iloc[1:].reset_index(drop=True)

    period_calendar = pd.DataFrame(
        {
            "period_id": start_rows["decision_id"],
            "start_decision_id": start_rows["decision_id"],
            "end_decision_id": end_rows["decision_id"],
            "signal_month": start_rows["signal_month"],
            "signal_session_date": (start_rows["signal_session_date"]),
            "period_start_execution_session_date": (start_rows["execution_session_date"]),
            "period_start_execution_open_utc": (start_rows["execution_open_utc"]),
            "period_end_execution_session_date": (end_rows["execution_session_date"]),
            "period_end_execution_open_utc": (end_rows["execution_open_utc"]),
            "execution_partition": (start_rows["execution_partition"]),
        }
    )

    invalid_periods = (
        period_calendar["period_end_execution_session_date"]
        <= period_calendar["period_start_execution_session_date"]
    )

    if invalid_periods.any():
        raise MonthlyBuildError("monthly period ends must follow starts")

    start_assets = decisions[["decision_id", "symbol", "execution_adj_open"]].rename(
        columns={
            "decision_id": "start_decision_id",
            "execution_adj_open": "period_start_adj_open",
        }
    )

    end_assets = decisions[["decision_id", "symbol", "execution_adj_open"]].rename(
        columns={
            "decision_id": "end_decision_id",
            "execution_adj_open": "period_end_adj_open",
        }
    )

    asset_periods = period_calendar.merge(
        start_assets,
        on="start_decision_id",
        how="left",
        validate="one_to_many",
    )

    asset_periods = asset_periods.merge(
        end_assets,
        on=["end_decision_id", "symbol"],
        how="left",
        validate="many_to_one",
    )

    if asset_periods[["period_start_adj_open", "period_end_adj_open"]].isna().any().any():
        raise MonthlyBuildError("monthly asset periods contain missing prices")

    asset_periods["gross_total_return"] = (
        asset_periods["period_end_adj_open"] / asset_periods["period_start_adj_open"] - 1.0
    )

    if asset_periods.duplicated(["period_id", "symbol"]).any():
        raise MonthlyBuildError("duplicate monthly asset-period keys")

    cash_lookup = cash_open_index[
        [
            "session_date",
            "tbill_3m_index",
            "cash_zero_index",
        ]
    ].copy()

    start_cash = cash_lookup.rename(
        columns={
            "session_date": ("period_start_execution_session_date"),
            "tbill_3m_index": "tbill_3m_index_start",
            "cash_zero_index": "cash_zero_index_start",
        }
    )

    end_cash = cash_lookup.rename(
        columns={
            "session_date": ("period_end_execution_session_date"),
            "tbill_3m_index": "tbill_3m_index_end",
            "cash_zero_index": "cash_zero_index_end",
        }
    )

    cash_periods = period_calendar.merge(
        start_cash,
        on="period_start_execution_session_date",
        how="left",
        validate="one_to_one",
    )

    cash_periods = cash_periods.merge(
        end_cash,
        on="period_end_execution_session_date",
        how="left",
        validate="one_to_one",
    )

    cash_columns = [
        "tbill_3m_index_start",
        "tbill_3m_index_end",
        "cash_zero_index_start",
        "cash_zero_index_end",
    ]

    if cash_periods[cash_columns].isna().any().any():
        raise MonthlyBuildError("monthly cash periods contain missing index values")

    cash_periods["tbill_3m_period_return"] = (
        cash_periods["tbill_3m_index_end"] / cash_periods["tbill_3m_index_start"] - 1.0
    )

    cash_periods["cash_zero_period_return"] = 0.0

    return period_calendar, asset_periods, cash_periods


def _atomic_parquet(
    frame: pd.DataFrame,
    path: Path,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")

    frame.to_parquet(
        temporary,
        index=False,
        engine="pyarrow",
        compression="zstd",
    )

    os.replace(temporary, path)


def _atomic_json(
    payload: dict[str, Any],
    path: Path,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")

    content = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode()

    with temporary.open("wb") as handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())

    os.replace(temporary, path)


def write_canonical_monthly(
    project_root: Path,
) -> dict[str, Any]:
    root = project_root.resolve()
    state = git_state(root)

    if state["dirty"]:
        raise MonthlyBuildError(
            "Git working tree must be clean before building monthly canonical data"
        )

    sessions, sessions_provenance = load_verified_sessions(root)
    daily, daily_provenance = load_verified_daily(root)
    cash, cash_provenance = load_verified_cash_open_index(root)
    split_config, split_provenance = load_split_config(root)

    calendar = build_monthly_calendar(
        sessions,
        split_config=split_config,
    )

    decisions = build_monthly_asset_decisions(
        daily,
        calendar,
        expected_symbols=len(RESEARCH_UNIVERSE),
    )

    (
        period_calendar,
        asset_periods,
        cash_periods,
    ) = build_monthly_periods(
        calendar,
        decisions,
        cash,
    )

    if len(calendar) != EXPECTED_MONTHLY_DECISIONS:
        raise MonthlyBuildError(
            f"monthly decisions={len(calendar)}, expected={EXPECTED_MONTHLY_DECISIONS}"
        )

    if len(period_calendar) != EXPECTED_COMPLETE_PERIODS:
        raise MonthlyBuildError(
            f"complete periods={len(period_calendar)}, expected={EXPECTED_COMPLETE_PERIODS}"
        )

    expected_decision_rows = EXPECTED_MONTHLY_DECISIONS * len(RESEARCH_UNIVERSE)

    expected_asset_period_rows = EXPECTED_COMPLETE_PERIODS * len(RESEARCH_UNIVERSE)

    if len(decisions) != expected_decision_rows:
        raise MonthlyBuildError("unexpected monthly asset-decision count")

    if len(asset_periods) != expected_asset_period_rows:
        raise MonthlyBuildError("unexpected monthly asset-period count")

    if (calendar["execution_session_date"] >= FROZEN_TEST_START.isoformat()).any():
        raise MonthlyBuildError("monthly decisions contain frozen-test executions")

    canonical_root = root / "data" / "canonical"

    calendar_path = canonical_root / "monthly_calendar_pre_frozen.parquet"

    decisions_path = canonical_root / "monthly_asset_decisions_pre_frozen.parquet"

    asset_periods_path = canonical_root / "monthly_asset_periods_pre_frozen.parquet"

    cash_periods_path = canonical_root / "monthly_cash_periods_pre_frozen.parquet"

    _atomic_parquet(calendar, calendar_path)
    _atomic_parquet(decisions, decisions_path)
    _atomic_parquet(asset_periods, asset_periods_path)
    _atomic_parquet(cash_periods, cash_periods_path)

    manifest_path = root / "storage" / "manifests" / "canonical" / "monthly_pre_frozen.json"

    files = {
        "calendar": {
            "path": str(calendar_path.relative_to(root)),
            "sha256": sha256_file(calendar_path),
            "bytes": calendar_path.stat().st_size,
            "rows": len(calendar),
        },
        "asset_decisions": {
            "path": str(decisions_path.relative_to(root)),
            "sha256": sha256_file(decisions_path),
            "bytes": decisions_path.stat().st_size,
            "rows": len(decisions),
        },
        "asset_periods": {
            "path": str(asset_periods_path.relative_to(root)),
            "sha256": sha256_file(asset_periods_path),
            "bytes": asset_periods_path.stat().st_size,
            "rows": len(asset_periods),
        },
        "cash_periods": {
            "path": str(cash_periods_path.relative_to(root)),
            "sha256": sha256_file(cash_periods_path),
            "bytes": cash_periods_path.stat().st_size,
            "rows": len(cash_periods),
        },
    }

    manifest = {
        "schema_version": 1,
        "mode": "research_only",
        "dataset": "monthly_pre_frozen",
        "git_commit": state["commit"],
        "git_dirty": False,
        "frozen_test_accessed": False,
        "counts": {
            "monthly_decisions": len(calendar),
            "asset_decision_rows": len(decisions),
            "complete_periods": len(period_calendar),
            "asset_period_rows": len(asset_periods),
            "cash_period_rows": len(cash_periods),
            "terminal_incomplete_decisions": int(
                (~calendar["has_next_pre_frozen_execution"]).sum()
            ),
        },
        "boundaries": {
            "first_signal_session": (calendar.iloc[0]["signal_session_date"]),
            "last_signal_session": (calendar.iloc[-1]["signal_session_date"]),
            "first_execution_session": (calendar.iloc[0]["execution_session_date"]),
            "last_execution_session": (calendar.iloc[-1]["execution_session_date"]),
            "last_complete_period_end": (
                period_calendar.iloc[-1]["period_end_execution_session_date"]
            ),
        },
        "partition_decision_counts": {
            str(key): int(value)
            for key, value in calendar["execution_partition"].value_counts().sort_index().items()
        },
        "partition_complete_period_counts": {
            str(key): int(value)
            for key, value in period_calendar["execution_partition"]
            .value_counts()
            .sort_index()
            .items()
        },
        "inputs": {
            "sessions": sessions_provenance,
            "daily": daily_provenance,
            "cash": cash_provenance,
            "splits": split_provenance,
        },
        "files": files,
    }

    _atomic_json(manifest, manifest_path)

    return {
        "calendar_path": calendar_path,
        "decisions_path": decisions_path,
        "asset_periods_path": asset_periods_path,
        "cash_periods_path": cash_periods_path,
        "manifest_path": manifest_path,
        "manifest": manifest,
    }

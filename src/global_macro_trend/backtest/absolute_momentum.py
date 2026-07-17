from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from global_macro_trend.backtest.baselines import (
    load_cost_scenarios,
    load_verified_monthly_inputs,
    prepare_period_returns,
)
from global_macro_trend.canonical.daily import git_state, sha256_file
from global_macro_trend.data.research_window import (
    FROZEN_TEST_START,
    RESEARCH_UNIVERSE,
)
from global_macro_trend.features.momentum import RULE_ID

EXPECTED_PERIODS = 153
EXPECTED_DEVELOPMENT_PERIODS = 94
EXPECTED_VALIDATION_PERIODS = 59
EXPECTED_COST_SCENARIOS = 4


class AbsoluteMomentumBacktestError(ValueError):
    """Raised when the primary strategy ledger cannot be built safely."""


def _load_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise AbsoluteMomentumBacktestError(f"could not read JSON file {path}: {exc}") from exc

    if not isinstance(payload, dict):
        raise AbsoluteMomentumBacktestError(f"{path} must contain a JSON object")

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
        raise AbsoluteMomentumBacktestError(f"verified input is missing: {path}")

    actual_hash = sha256_file(path)

    if actual_hash != entry["sha256"]:
        raise AbsoluteMomentumBacktestError(f"{file_key}: SHA-256 differs from manifest")

    if path.stat().st_size != entry["bytes"]:
        raise AbsoluteMomentumBacktestError(f"{file_key}: byte count differs from manifest")

    frame = pd.read_parquet(path)

    if len(frame) != entry["rows"]:
        raise AbsoluteMomentumBacktestError(f"{file_key}: row count differs from manifest")

    provenance = {
        "path": str(path.relative_to(project_root)),
        "sha256": actual_hash,
        "bytes": path.stat().st_size,
        "rows": len(frame),
    }

    return frame, provenance


def load_verified_momentum_features(
    project_root: Path,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    manifest_path = (
        project_root
        / "storage"
        / "manifests"
        / "canonical"
        / "absolute_momentum_12m_features_pre_frozen.json"
    )

    manifest = _load_json(manifest_path)

    if manifest.get("dataset") != "absolute_momentum_12m_features_pre_frozen":
        raise AbsoluteMomentumBacktestError("unexpected momentum feature dataset")

    if manifest.get("rule_id") != RULE_ID:
        raise AbsoluteMomentumBacktestError("momentum feature rule ID differs from primary rule")

    if manifest.get("frozen_test_accessed") is not False:
        raise AbsoluteMomentumBacktestError("momentum feature manifest broke the frozen seal")

    features, feature_provenance = _verify_parquet(
        project_root,
        manifest=manifest,
        file_key="asset_features",
    )

    targets, target_provenance = _verify_parquet(
        project_root,
        manifest=manifest,
        file_key="decision_targets",
    )

    provenance = {
        "manifest_path": str(manifest_path.relative_to(project_root)),
        "source_git_commit": manifest["git_commit"],
        "asset_features": feature_provenance,
        "decision_targets": target_provenance,
    }

    return features, targets, provenance


def prepare_strategy_targets(
    features: pd.DataFrame,
    decision_targets: pd.DataFrame,
    periods: pd.DataFrame,
    *,
    symbols: tuple[str, ...],
) -> pd.DataFrame:
    required_features = {
        "decision_id",
        "execution_session_date",
        "execution_partition",
        "symbol",
        "is_eligible",
        "risky_target_weight",
        "tbill_3m_fallback_weight",
    }

    missing = sorted(required_features - set(features.columns))

    if missing:
        raise AbsoluteMomentumBacktestError(
            "momentum features are missing columns: " + ", ".join(missing)
        )

    if features.duplicated(["decision_id", "symbol"]).any():
        raise AbsoluteMomentumBacktestError("duplicate momentum decision-symbol keys")

    period_ids = set(periods["period_id"].astype(str))

    terminal_decisions = set(features["decision_id"].astype(str)) - period_ids

    if len(terminal_decisions) != 1:
        raise AbsoluteMomentumBacktestError(
            "expected exactly one terminal decision without a return period"
        )

    prepared = features.loc[features["decision_id"].isin(period_ids)].copy()

    prepared = prepared.rename(columns={"decision_id": "period_id"})

    expected_rows = len(periods) * len(symbols)

    if len(prepared) != expected_rows:
        raise AbsoluteMomentumBacktestError(
            f"strategy target rows={len(prepared)}, expected={expected_rows}"
        )

    observed_symbols = set(prepared["symbol"].astype(str))

    if observed_symbols != set(symbols):
        raise AbsoluteMomentumBacktestError(
            "strategy target symbols differ from the frozen universe"
        )

    counts = prepared.groupby("period_id")["symbol"].nunique()

    if not (counts == len(symbols)).all():
        raise AbsoluteMomentumBacktestError("not every strategy period contains the full universe")

    period_metadata = periods[
        [
            "period_id",
            "execution_partition",
            "period_start_execution_session_date",
        ]
    ].rename(
        columns={
            "execution_partition": "period_partition",
        }
    )

    prepared = prepared.merge(
        period_metadata,
        on="period_id",
        how="left",
        validate="many_to_one",
    )

    if prepared["period_partition"].isna().any():
        raise AbsoluteMomentumBacktestError(
            "strategy targets could not be matched to return periods"
        )

    if not (prepared["execution_partition"] == prepared["period_partition"]).all():
        raise AbsoluteMomentumBacktestError("feature and return-period partitions differ")

    if not (
        prepared["execution_session_date"] == prepared["period_start_execution_session_date"]
    ).all():
        raise AbsoluteMomentumBacktestError(
            "strategy signal targets do not align with execution periods"
        )

    prepared["slot_total_weight"] = (
        prepared["risky_target_weight"] + prepared["tbill_3m_fallback_weight"]
    )

    expected_slot_weight = 1.0 / len(symbols)

    if not np.allclose(
        prepared["slot_total_weight"],
        expected_slot_weight,
        rtol=0,
        atol=1e-12,
    ):
        raise AbsoluteMomentumBacktestError("fixed sleeve weights do not reconcile")

    grouped = (
        prepared.groupby("period_id")
        .agg(
            eligible_asset_count=("is_eligible", "sum"),
            risky_target_weight=("risky_target_weight", "sum"),
            tbill_3m_target_weight=(
                "tbill_3m_fallback_weight",
                "sum",
            ),
        )
        .reset_index()
    )

    grouped["total_target_weight"] = (
        grouped["risky_target_weight"] + grouped["tbill_3m_target_weight"]
    )

    if not np.allclose(
        grouped["total_target_weight"],
        1.0,
        rtol=0,
        atol=1e-12,
    ):
        raise AbsoluteMomentumBacktestError("strategy target weights do not sum to one")

    summary = decision_targets.rename(columns={"decision_id": "period_id"})

    summary = summary.loc[
        summary["period_id"].isin(period_ids),
        [
            "period_id",
            "eligible_asset_count",
            "risky_target_weight",
            "tbill_3m_target_weight",
        ],
    ]

    comparison = grouped.merge(
        summary,
        on="period_id",
        how="left",
        validate="one_to_one",
        suffixes=("_built", "_manifest"),
    )

    if comparison.isna().any().any():
        raise AbsoluteMomentumBacktestError("strategy target summaries could not be reconciled")

    if not (
        comparison["eligible_asset_count_built"] == comparison["eligible_asset_count_manifest"]
    ).all():
        raise AbsoluteMomentumBacktestError("eligible asset counts differ from decision summaries")

    for column in (
        "risky_target_weight",
        "tbill_3m_target_weight",
    ):
        if not np.allclose(
            comparison[f"{column}_built"],
            comparison[f"{column}_manifest"],
            rtol=0,
            atol=1e-12,
        ):
            raise AbsoluteMomentumBacktestError(f"{column} differs from decision summaries")

    prepared = prepared.sort_values(
        ["period_start_execution_session_date", "symbol"],
        kind="stable",
    ).reset_index(drop=True)

    return prepared


def simulate_absolute_momentum(
    periods: pd.DataFrame,
    targets: pd.DataFrame,
    *,
    cost_scenario: str,
    one_way_bps: float,
    symbols: tuple[str, ...],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    if one_way_bps < 0:
        raise AbsoluteMomentumBacktestError("transaction cost cannot be negative")

    ordered_periods = periods.sort_values(
        "period_start_execution_session_date",
        kind="stable",
    ).reset_index(drop=True)

    target_groups = {
        str(period_id): group.set_index("symbol")
        for period_id, group in targets.groupby(
            "period_id",
            sort=False,
        )
    }

    pretrade_etf_weights = {symbol: 0.0 for symbol in symbols}

    wealth = 1.0
    ledger_records: list[dict[str, Any]] = []
    weight_records: list[dict[str, Any]] = []

    for position, period in ordered_periods.iterrows():
        period_id = str(period["period_id"])

        if period_id not in target_groups:
            raise AbsoluteMomentumBacktestError(f"missing strategy targets for {period_id}")

        group = target_groups[period_id]

        target_etf_weights = {
            symbol: float(group.loc[symbol, "risky_target_weight"]) for symbol in symbols
        }

        target_cash_weight = float(group["tbill_3m_fallback_weight"].sum())

        total_target_weight = sum(target_etf_weights.values()) + target_cash_weight

        if not np.isclose(
            total_target_weight,
            1.0,
            rtol=0,
            atol=1e-12,
        ):
            raise AbsoluteMomentumBacktestError(f"{period_id}: target weights do not sum to one")

        pretrade_cash_weight = 1.0 - sum(pretrade_etf_weights.values())

        risky_turnover = sum(
            abs(target_etf_weights[symbol] - pretrade_etf_weights[symbol]) for symbol in symbols
        )

        transaction_cost_fraction = risky_turnover * one_way_bps / 10_000.0

        if transaction_cost_fraction >= 1.0:
            raise AbsoluteMomentumBacktestError("transaction costs consume all portfolio wealth")

        cash_return = float(period["tbill_3m_period_return"])

        gross_period_return = (
            sum(target_etf_weights[symbol] * float(period[symbol]) for symbol in symbols)
            + target_cash_weight * cash_return
        )

        if 1.0 + gross_period_return <= 0:
            raise AbsoluteMomentumBacktestError(f"{period_id}: non-positive gross return factor")

        wealth_start = wealth
        transaction_cost_wealth = wealth_start * transaction_cost_fraction
        wealth_after_cost = wealth_start - transaction_cost_wealth
        wealth_end = wealth_after_cost * (1.0 + gross_period_return)

        net_period_return = wealth_end / wealth_start - 1.0

        end_etf_values = {
            symbol: (target_etf_weights[symbol] * (1.0 + float(period[symbol])))
            for symbol in symbols
        }

        cash_end_value = target_cash_weight * (1.0 + cash_return)

        gross_factor = sum(end_etf_values.values()) + cash_end_value

        end_etf_weights = {symbol: (end_etf_values[symbol] / gross_factor) for symbol in symbols}

        end_cash_weight = cash_end_value / gross_factor

        eligible_asset_count = int(group["is_eligible"].sum())

        ledger_records.append(
            {
                "strategy_id": RULE_ID,
                "cost_scenario": cost_scenario,
                "one_way_bps": one_way_bps,
                "period_id": period_id,
                "execution_partition": (period["execution_partition"]),
                "period_start_execution_session_date": (
                    period["period_start_execution_session_date"]
                ),
                "period_end_execution_session_date": (period["period_end_execution_session_date"]),
                "is_initial_allocation": position == 0,
                "eligible_asset_count": eligible_asset_count,
                "target_risky_weight": sum(target_etf_weights.values()),
                "target_tbill_3m_weight": (target_cash_weight),
                "risky_turnover": risky_turnover,
                "transaction_cost_fraction": (transaction_cost_fraction),
                "transaction_cost_wealth": (transaction_cost_wealth),
                "gross_period_return": gross_period_return,
                "net_period_return": net_period_return,
                "wealth_start": wealth_start,
                "wealth_after_cost": wealth_after_cost,
                "wealth_end": wealth_end,
            }
        )

        for symbol in symbols:
            weight_records.append(
                {
                    "strategy_id": RULE_ID,
                    "cost_scenario": cost_scenario,
                    "period_id": period_id,
                    "asset_id": symbol,
                    "asset_type": "ETF",
                    "pretrade_weight": (pretrade_etf_weights[symbol]),
                    "target_weight": (target_etf_weights[symbol]),
                    "end_weight": end_etf_weights[symbol],
                }
            )

        weight_records.append(
            {
                "strategy_id": RULE_ID,
                "cost_scenario": cost_scenario,
                "period_id": period_id,
                "asset_id": "TBILL_3M",
                "asset_type": "CASH",
                "pretrade_weight": pretrade_cash_weight,
                "target_weight": target_cash_weight,
                "end_weight": end_cash_weight,
            }
        )

        pretrade_etf_weights = end_etf_weights
        wealth = wealth_end

    ledger = pd.DataFrame.from_records(ledger_records)
    weights = pd.DataFrame.from_records(weight_records)

    if ledger.isna().any().any():
        raise AbsoluteMomentumBacktestError("strategy ledger contains nulls")

    if weights.isna().any().any():
        raise AbsoluteMomentumBacktestError("strategy weights contain nulls")

    weight_sums = weights.groupby(["strategy_id", "cost_scenario", "period_id"])[
        [
            "pretrade_weight",
            "target_weight",
            "end_weight",
        ]
    ].sum()

    for column in weight_sums.columns:
        if not np.allclose(
            weight_sums[column],
            1.0,
            rtol=0,
            atol=1e-10,
        ):
            raise AbsoluteMomentumBacktestError(f"{column} does not sum to one")

    return ledger, weights


def build_all_cost_scenarios(
    periods: pd.DataFrame,
    targets: pd.DataFrame,
    *,
    cost_scenarios: list[tuple[str, float]],
    symbols: tuple[str, ...],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    ledgers: list[pd.DataFrame] = []
    weights: list[pd.DataFrame] = []

    for scenario_id, one_way_bps in cost_scenarios:
        ledger, weight_frame = simulate_absolute_momentum(
            periods,
            targets,
            cost_scenario=scenario_id,
            one_way_bps=one_way_bps,
            symbols=symbols,
        )

        ledgers.append(ledger)
        weights.append(weight_frame)

    all_ledgers = pd.concat(
        ledgers,
        ignore_index=True,
    )

    all_weights = pd.concat(
        weights,
        ignore_index=True,
    )

    expected_ledger_rows = len(periods) * len(cost_scenarios)

    expected_weight_rows = expected_ledger_rows * (len(symbols) + 1)

    if len(all_ledgers) != expected_ledger_rows:
        raise AbsoluteMomentumBacktestError("unexpected strategy ledger row count")

    if len(all_weights) != expected_weight_rows:
        raise AbsoluteMomentumBacktestError("unexpected strategy weight row count")

    if all_ledgers.duplicated(["strategy_id", "cost_scenario", "period_id"]).any():
        raise AbsoluteMomentumBacktestError("duplicate strategy-period keys")

    return all_ledgers, all_weights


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


def write_absolute_momentum_ledgers(
    project_root: Path,
) -> dict[str, Any]:
    root = project_root.resolve()
    state = git_state(root)

    if state["dirty"]:
        raise AbsoluteMomentumBacktestError(
            "Git working tree must be clean before building the primary strategy ledger"
        )

    (
        features,
        decision_targets,
        feature_provenance,
    ) = load_verified_momentum_features(root)

    asset_periods, cash_periods, monthly_provenance = load_verified_monthly_inputs(root)

    periods = prepare_period_returns(
        asset_periods,
        cash_periods,
    )

    cost_scenarios, cost_provenance = load_cost_scenarios(root)

    targets = prepare_strategy_targets(
        features,
        decision_targets,
        periods,
        symbols=RESEARCH_UNIVERSE,
    )

    ledgers, weights = build_all_cost_scenarios(
        periods,
        targets,
        cost_scenarios=cost_scenarios,
        symbols=RESEARCH_UNIVERSE,
    )

    if len(periods) != EXPECTED_PERIODS:
        raise AbsoluteMomentumBacktestError(f"periods={len(periods)}, expected={EXPECTED_PERIODS}")

    partition_counts = periods["execution_partition"].value_counts().to_dict()

    if int(partition_counts.get("development", 0)) != EXPECTED_DEVELOPMENT_PERIODS:
        raise AbsoluteMomentumBacktestError("unexpected development period count")

    if int(partition_counts.get("validation", 0)) != EXPECTED_VALIDATION_PERIODS:
        raise AbsoluteMomentumBacktestError("unexpected validation period count")

    if len(cost_scenarios) != EXPECTED_COST_SCENARIOS:
        raise AbsoluteMomentumBacktestError("unexpected cost-scenario count")

    if (ledgers["period_end_execution_session_date"] >= FROZEN_TEST_START.isoformat()).any():
        raise AbsoluteMomentumBacktestError("strategy ledger contains frozen-test dates")

    canonical_root = root / "data" / "canonical"

    ledger_path = canonical_root / "absolute_momentum_12m_periods_pre_frozen.parquet"

    weights_path = canonical_root / "absolute_momentum_12m_weights_pre_frozen.parquet"

    _atomic_parquet(ledgers, ledger_path)
    _atomic_parquet(weights, weights_path)

    manifest_path = (
        root
        / "storage"
        / "manifests"
        / "canonical"
        / "absolute_momentum_12m_backtest_pre_frozen.json"
    )

    manifest = {
        "schema_version": 1,
        "mode": "research_only",
        "dataset": ("absolute_momentum_12m_backtest_pre_frozen"),
        "strategy_id": RULE_ID,
        "git_commit": state["commit"],
        "git_dirty": False,
        "frozen_test_accessed": False,
        "cost_scenarios": {scenario_id: bps for scenario_id, bps in cost_scenarios},
        "counts": {
            "evaluated_periods": len(periods),
            "development_periods": int(partition_counts["development"]),
            "validation_periods": int(partition_counts["validation"]),
            "terminal_decisions_excluded": 1,
            "strategy_period_rows": len(ledgers),
            "strategy_weight_rows": len(weights),
        },
        "boundaries": {
            "first_period_start": periods.iloc[0]["period_start_execution_session_date"],
            "last_period_end": periods.iloc[-1]["period_end_execution_session_date"],
        },
        "inputs": {
            "momentum_features": feature_provenance,
            "monthly": monthly_provenance,
            "costs": cost_provenance,
        },
        "files": {
            "periods": {
                "path": str(ledger_path.relative_to(root)),
                "sha256": sha256_file(ledger_path),
                "bytes": ledger_path.stat().st_size,
                "rows": len(ledgers),
            },
            "weights": {
                "path": str(weights_path.relative_to(root)),
                "sha256": sha256_file(weights_path),
                "bytes": weights_path.stat().st_size,
                "rows": len(weights),
            },
        },
    }

    _atomic_json(manifest, manifest_path)

    return {
        "ledger_path": ledger_path,
        "weights_path": weights_path,
        "manifest_path": manifest_path,
        "manifest": manifest,
    }

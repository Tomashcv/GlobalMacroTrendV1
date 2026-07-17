from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from global_macro_trend.canonical.daily import (
    git_state,
    sha256_file,
)
from global_macro_trend.data.research_window import (
    FROZEN_TEST_START,
    RESEARCH_UNIVERSE,
)

EXPECTED_BASELINES = (
    "CASH_ZERO",
    "TBILL_3M",
    "SPY_BUY_AND_HOLD",
    "SIXTY_FORTY_MONTHLY",
    "EQUAL_WEIGHT_MONTHLY",
)

EXPECTED_DEVELOPMENT_PERIODS = 94
EXPECTED_VALIDATION_PERIODS = 59
EXPECTED_EVALUATED_PERIODS = EXPECTED_DEVELOPMENT_PERIODS + EXPECTED_VALIDATION_PERIODS


class BaselineBuildError(ValueError):
    """Raised when baseline ledgers cannot be built safely."""


@dataclass(frozen=True)
class BaselineSpec:
    baseline_id: str
    etf_weights: dict[str, float]
    cash_id: str


def _load_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BaselineBuildError(f"could not read JSON file {path}: {exc}") from exc

    if not isinstance(payload, dict):
        raise BaselineBuildError(f"{path} must contain a JSON object")

    return payload


def _load_yaml(path: Path) -> dict[str, Any]:
    try:
        payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise BaselineBuildError(f"could not read YAML file {path}: {exc}") from exc

    if not isinstance(payload, dict):
        raise BaselineBuildError(f"{path} must contain a YAML mapping")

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
        raise BaselineBuildError(f"verified input is missing: {path}")

    actual_hash = sha256_file(path)

    if actual_hash != entry["sha256"]:
        raise BaselineBuildError(f"{file_key}: SHA-256 differs from manifest")

    if path.stat().st_size != entry["bytes"]:
        raise BaselineBuildError(f"{file_key}: byte count differs from manifest")

    frame = pd.read_parquet(path)

    if len(frame) != entry["rows"]:
        raise BaselineBuildError(f"{file_key}: row count differs from manifest")

    return frame, {
        "path": str(path.relative_to(project_root)),
        "sha256": actual_hash,
        "bytes": path.stat().st_size,
        "rows": len(frame),
    }


def load_verified_monthly_inputs(
    project_root: Path,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    manifest_path = project_root / "storage" / "manifests" / "canonical" / "monthly_pre_frozen.json"

    manifest = _load_json(manifest_path)

    if manifest.get("dataset") != "monthly_pre_frozen":
        raise BaselineBuildError("unexpected monthly canonical dataset")

    if manifest.get("frozen_test_accessed") is not False:
        raise BaselineBuildError("monthly manifest does not preserve frozen-test seal")

    asset_periods, asset_provenance = _verify_parquet(
        project_root,
        manifest=manifest,
        file_key="asset_periods",
    )

    cash_periods, cash_provenance = _verify_parquet(
        project_root,
        manifest=manifest,
        file_key="cash_periods",
    )

    provenance = {
        "manifest_path": str(manifest_path.relative_to(project_root)),
        "source_git_commit": manifest["git_commit"],
        "asset_periods": asset_provenance,
        "cash_periods": cash_provenance,
    }

    return asset_periods, cash_periods, provenance


def load_baseline_specs(
    project_root: Path,
) -> tuple[list[BaselineSpec], dict[str, Any]]:
    path = project_root / "configs" / "experiments_v1.yaml"
    config = _load_yaml(path)

    records = config.get("baselines")

    if not isinstance(records, list):
        raise BaselineBuildError("experiments baseline section must be a list")

    by_id = {str(record["id"]): record for record in records}

    if tuple(by_id) != EXPECTED_BASELINES:
        raise BaselineBuildError("baseline IDs or ordering differ from frozen V1 design")

    sixty_forty = by_id["SIXTY_FORTY_MONTHLY"]["weights"]

    expected_sixty_forty = {
        "SPY": 0.60,
        "IEF": 0.40,
    }

    if sixty_forty != expected_sixty_forty:
        raise BaselineBuildError("60/40 weights differ from frozen V1 design")

    equal_count = int(by_id["EQUAL_WEIGHT_MONTHLY"]["number_of_assets"])

    if equal_count != len(RESEARCH_UNIVERSE):
        raise BaselineBuildError("equal-weight asset count differs from universe")

    equal_weight = 1.0 / equal_count

    specs = [
        BaselineSpec(
            baseline_id="CASH_ZERO",
            etf_weights={},
            cash_id="CASH_ZERO",
        ),
        BaselineSpec(
            baseline_id="TBILL_3M",
            etf_weights={},
            cash_id="TBILL_3M",
        ),
        BaselineSpec(
            baseline_id="SPY_BUY_AND_HOLD",
            etf_weights={"SPY": 1.0},
            cash_id="TBILL_3M",
        ),
        BaselineSpec(
            baseline_id="SIXTY_FORTY_MONTHLY",
            etf_weights={
                "SPY": 0.60,
                "IEF": 0.40,
            },
            cash_id="TBILL_3M",
        ),
        BaselineSpec(
            baseline_id="EQUAL_WEIGHT_MONTHLY",
            etf_weights={symbol: equal_weight for symbol in RESEARCH_UNIVERSE},
            cash_id="TBILL_3M",
        ),
    ]

    for spec in specs:
        total_weight = sum(spec.etf_weights.values())

        if total_weight > 1.0 + 1e-12:
            raise BaselineBuildError(f"{spec.baseline_id}: ETF weights exceed one")

        unknown = set(spec.etf_weights) - set(RESEARCH_UNIVERSE)

        if unknown:
            raise BaselineBuildError(
                f"{spec.baseline_id}: unknown ETFs: " + ", ".join(sorted(unknown))
            )

    return specs, {
        "path": str(path.relative_to(project_root)),
        "sha256": sha256_file(path),
    }


def load_cost_scenarios(
    project_root: Path,
) -> tuple[list[tuple[str, float]], dict[str, Any]]:
    path = project_root / "configs" / "costs_v1.yaml"
    config = _load_yaml(path)

    if config.get("cost_basis") != "actual_traded_notional":
        raise BaselineBuildError("cost basis differs from frozen design")

    if config.get("rates_are_one_way_bps") is not True:
        raise BaselineBuildError("cost rates must be one-way basis points")

    if config.get("cash_leg_charged_separately") is not False:
        raise BaselineBuildError("cash leg must not be charged separately")

    scenarios = config.get("scenarios")

    if not isinstance(scenarios, dict):
        raise BaselineBuildError("cost scenarios must be a mapping")

    result: list[tuple[str, float]] = []

    for scenario_id, record in scenarios.items():
        bps = float(record["one_way_bps"])

        if bps < 0:
            raise BaselineBuildError(f"{scenario_id}: cost cannot be negative")

        result.append((str(scenario_id), bps))

    expected = {
        "zero": 0.0,
        "primary_candidate": 5.0,
        "stress": 10.0,
        "severe": 25.0,
    }

    if dict(result) != expected:
        raise BaselineBuildError("cost scenarios differ from frozen V1 design")

    return result, {
        "path": str(path.relative_to(project_root)),
        "sha256": sha256_file(path),
    }


def prepare_period_returns(
    asset_periods: pd.DataFrame,
    cash_periods: pd.DataFrame,
) -> pd.DataFrame:
    required_asset = {
        "period_id",
        "symbol",
        "execution_partition",
        "period_start_execution_session_date",
        "period_end_execution_session_date",
        "gross_total_return",
    }

    required_cash = {
        "period_id",
        "execution_partition",
        "period_start_execution_session_date",
        "period_end_execution_session_date",
        "tbill_3m_period_return",
        "cash_zero_period_return",
    }

    missing_asset = sorted(required_asset - set(asset_periods.columns))
    missing_cash = sorted(required_cash - set(cash_periods.columns))

    if missing_asset or missing_cash:
        raise BaselineBuildError("monthly inputs are missing required columns")

    evaluated_assets = asset_periods.loc[
        asset_periods["execution_partition"].isin(["development", "validation"])
    ].copy()

    evaluated_cash = cash_periods.loc[
        cash_periods["execution_partition"].isin(["development", "validation"])
    ].copy()

    metadata_columns = [
        "period_id",
        "execution_partition",
        "period_start_execution_session_date",
        "period_end_execution_session_date",
    ]

    metadata = evaluated_cash[metadata_columns].drop_duplicates("period_id")

    if len(metadata) != EXPECTED_EVALUATED_PERIODS:
        raise BaselineBuildError(
            f"evaluated periods={len(metadata)}, expected={EXPECTED_EVALUATED_PERIODS}"
        )

    asset_wide = evaluated_assets.pivot(
        index="period_id",
        columns="symbol",
        values="gross_total_return",
    )

    missing_symbols = sorted(set(RESEARCH_UNIVERSE) - set(asset_wide.columns))

    if missing_symbols:
        raise BaselineBuildError(
            "period returns are missing symbols: " + ", ".join(missing_symbols)
        )

    asset_wide = asset_wide[list(RESEARCH_UNIVERSE)].reset_index()

    cash_values = evaluated_cash[
        [
            "period_id",
            "tbill_3m_period_return",
            "cash_zero_period_return",
        ]
    ]

    periods = metadata.merge(
        asset_wide,
        on="period_id",
        how="left",
        validate="one_to_one",
    )

    periods = periods.merge(
        cash_values,
        on="period_id",
        how="left",
        validate="one_to_one",
    )

    periods = periods.sort_values(
        "period_start_execution_session_date",
        kind="stable",
    ).reset_index(drop=True)

    if periods.isna().any().any():
        raise BaselineBuildError("prepared period-return table contains nulls")

    if periods.iloc[0]["period_start_execution_session_date"] != "2007-03-01":
        raise BaselineBuildError("baseline evaluation must begin on 2007-03-01")

    if periods.iloc[-1]["period_end_execution_session_date"] != "2019-12-02":
        raise BaselineBuildError("unexpected final evaluated period")

    if (periods["period_end_execution_session_date"] >= FROZEN_TEST_START.isoformat()).any():
        raise BaselineBuildError("baseline periods contain frozen-test dates")

    return periods


def simulate_baseline(
    periods: pd.DataFrame,
    *,
    spec: BaselineSpec,
    cost_scenario: str,
    one_way_bps: float,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    pretrade_etf_weights = {symbol: 0.0 for symbol in RESEARCH_UNIVERSE}

    wealth = 1.0
    period_records: list[dict[str, Any]] = []
    weight_records: list[dict[str, Any]] = []

    target_etf_weights = {
        symbol: float(spec.etf_weights.get(symbol, 0.0)) for symbol in RESEARCH_UNIVERSE
    }

    target_cash_weight = 1.0 - sum(target_etf_weights.values())

    if target_cash_weight < -1e-12:
        raise BaselineBuildError(f"{spec.baseline_id}: negative cash weight")

    target_cash_weight = max(target_cash_weight, 0.0)

    for position, period in periods.iterrows():
        pretrade_cash_weight = 1.0 - sum(pretrade_etf_weights.values())

        risky_turnover = sum(
            abs(target_etf_weights[symbol] - pretrade_etf_weights[symbol])
            for symbol in RESEARCH_UNIVERSE
        )

        cost_fraction = risky_turnover * one_way_bps / 10_000.0

        if cost_fraction >= 1.0:
            raise BaselineBuildError("transaction costs consume all portfolio wealth")

        cash_return_column = (
            "tbill_3m_period_return" if spec.cash_id == "TBILL_3M" else "cash_zero_period_return"
        )

        cash_return = float(period[cash_return_column])

        gross_period_return = (
            sum(target_etf_weights[symbol] * float(period[symbol]) for symbol in RESEARCH_UNIVERSE)
            + target_cash_weight * cash_return
        )

        if 1.0 + gross_period_return <= 0:
            raise BaselineBuildError(f"{spec.baseline_id}: non-positive gross factor")

        wealth_start = wealth
        transaction_cost_wealth = wealth_start * cost_fraction
        wealth_after_cost = wealth_start - transaction_cost_wealth
        wealth_end = wealth_after_cost * (1.0 + gross_period_return)

        net_period_return = wealth_end / wealth_start - 1.0

        end_value_weights: dict[str, float] = {}

        for symbol in RESEARCH_UNIVERSE:
            end_value_weights[symbol] = target_etf_weights[symbol] * (1.0 + float(period[symbol]))

        cash_end_value_weight = target_cash_weight * (1.0 + cash_return)

        gross_factor = sum(end_value_weights.values()) + cash_end_value_weight

        end_etf_weights = {
            symbol: (end_value_weights[symbol] / gross_factor) for symbol in RESEARCH_UNIVERSE
        }

        end_cash_weight = cash_end_value_weight / gross_factor

        period_records.append(
            {
                "baseline_id": spec.baseline_id,
                "cost_scenario": cost_scenario,
                "one_way_bps": one_way_bps,
                "period_id": period["period_id"],
                "execution_partition": (period["execution_partition"]),
                "period_start_execution_session_date": (
                    period["period_start_execution_session_date"]
                ),
                "period_end_execution_session_date": (period["period_end_execution_session_date"]),
                "is_initial_allocation": position == 0,
                "target_cash_id": spec.cash_id,
                "target_cash_weight": target_cash_weight,
                "risky_turnover": risky_turnover,
                "transaction_cost_fraction": cost_fraction,
                "transaction_cost_wealth": (transaction_cost_wealth),
                "gross_period_return": gross_period_return,
                "net_period_return": net_period_return,
                "wealth_start": wealth_start,
                "wealth_after_cost": wealth_after_cost,
                "wealth_end": wealth_end,
            }
        )

        for symbol in RESEARCH_UNIVERSE:
            weight_records.append(
                {
                    "baseline_id": spec.baseline_id,
                    "cost_scenario": cost_scenario,
                    "period_id": period["period_id"],
                    "asset_id": symbol,
                    "asset_type": "ETF",
                    "pretrade_weight": (pretrade_etf_weights[symbol]),
                    "target_weight": (target_etf_weights[symbol]),
                    "end_weight": end_etf_weights[symbol],
                }
            )

        weight_records.append(
            {
                "baseline_id": spec.baseline_id,
                "cost_scenario": cost_scenario,
                "period_id": period["period_id"],
                "asset_id": spec.cash_id,
                "asset_type": "CASH",
                "pretrade_weight": pretrade_cash_weight,
                "target_weight": target_cash_weight,
                "end_weight": end_cash_weight,
            }
        )

        pretrade_etf_weights = end_etf_weights
        wealth = wealth_end

    ledger = pd.DataFrame.from_records(period_records)
    weights = pd.DataFrame.from_records(weight_records)

    if ledger.isna().any().any():
        raise BaselineBuildError(f"{spec.baseline_id}: ledger contains nulls")

    if weights.isna().any().any():
        raise BaselineBuildError(f"{spec.baseline_id}: weights contain nulls")

    weight_sums = weights.groupby(
        [
            "baseline_id",
            "cost_scenario",
            "period_id",
        ]
    )[
        [
            "pretrade_weight",
            "target_weight",
            "end_weight",
        ]
    ].sum()

    for column in weight_sums.columns:
        if not (weight_sums[column] - 1.0).abs().le(1e-10).all():
            raise BaselineBuildError(f"{spec.baseline_id}: {column} does not sum to one")

    return ledger, weights


def build_all_baselines(
    periods: pd.DataFrame,
    *,
    specs: list[BaselineSpec],
    cost_scenarios: list[tuple[str, float]],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    ledgers: list[pd.DataFrame] = []
    weights: list[pd.DataFrame] = []

    for spec in specs:
        for scenario_id, one_way_bps in cost_scenarios:
            ledger, weight_frame = simulate_baseline(
                periods,
                spec=spec,
                cost_scenario=scenario_id,
                one_way_bps=one_way_bps,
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

    expected_ledger_rows = len(specs) * len(cost_scenarios) * len(periods)

    expected_weight_rows = expected_ledger_rows * (len(RESEARCH_UNIVERSE) + 1)

    if len(all_ledgers) != expected_ledger_rows:
        raise BaselineBuildError("unexpected baseline ledger row count")

    if len(all_weights) != expected_weight_rows:
        raise BaselineBuildError("unexpected baseline weight row count")

    if all_ledgers.duplicated(["baseline_id", "cost_scenario", "period_id"]).any():
        raise BaselineBuildError("duplicate baseline-period keys")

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


def write_baseline_ledgers(
    project_root: Path,
) -> dict[str, Any]:
    root = project_root.resolve()
    state = git_state(root)

    if state["dirty"]:
        raise BaselineBuildError("Git working tree must be clean before building baselines")

    asset_periods, cash_periods, monthly_provenance = load_verified_monthly_inputs(root)

    specs, experiment_provenance = load_baseline_specs(root)
    costs, cost_provenance = load_cost_scenarios(root)

    periods = prepare_period_returns(
        asset_periods,
        cash_periods,
    )

    ledgers, weights = build_all_baselines(
        periods,
        specs=specs,
        cost_scenarios=costs,
    )

    canonical_root = root / "data" / "canonical"

    ledger_path = canonical_root / "baseline_periods_pre_frozen.parquet"

    weights_path = canonical_root / "baseline_weights_pre_frozen.parquet"

    _atomic_parquet(ledgers, ledger_path)
    _atomic_parquet(weights, weights_path)

    manifest_path = root / "storage" / "manifests" / "canonical" / "baselines_pre_frozen.json"

    manifest = {
        "schema_version": 1,
        "mode": "research_only",
        "dataset": "baselines_pre_frozen",
        "git_commit": state["commit"],
        "git_dirty": False,
        "frozen_test_accessed": False,
        "baseline_ids": [spec.baseline_id for spec in specs],
        "cost_scenarios": {scenario_id: bps for scenario_id, bps in costs},
        "counts": {
            "evaluated_periods": len(periods),
            "baseline_period_rows": len(ledgers),
            "baseline_weight_rows": len(weights),
            "development_periods": int((periods["execution_partition"] == "development").sum()),
            "validation_periods": int((periods["execution_partition"] == "validation").sum()),
        },
        "boundaries": {
            "first_period_start": periods.iloc[0]["period_start_execution_session_date"],
            "last_period_end": periods.iloc[-1]["period_end_execution_session_date"],
        },
        "inputs": {
            "monthly": monthly_provenance,
            "experiments": experiment_provenance,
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

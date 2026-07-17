from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

import numpy as np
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

RULE_ID = "absolute_momentum_12m_fixed_sleeves"

EXPECTED_LOOKBACK_MONTHS = 12
EXPECTED_THRESHOLD = 0.0
EXPECTED_SLOT_WEIGHT = 1.0 / 9.0
EXPECTED_CASH_DESTINATION = "TBILL_3M"

EXPECTED_FEATURE_DECISIONS = 154
EXPECTED_FEATURE_ROWS = EXPECTED_FEATURE_DECISIONS * len(RESEARCH_UNIVERSE)
EXPECTED_WARMUP_DECISIONS = 12
EXPECTED_WARMUP_ROWS = EXPECTED_WARMUP_DECISIONS * len(RESEARCH_UNIVERSE)


class MomentumFeatureError(ValueError):
    """Raised when momentum features cannot be built safely."""


def _load_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MomentumFeatureError(f"could not read JSON file {path}: {exc}") from exc

    if not isinstance(payload, dict):
        raise MomentumFeatureError(f"{path} must contain a JSON object")

    return payload


def _load_yaml(path: Path) -> dict[str, Any]:
    try:
        payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise MomentumFeatureError(f"could not read YAML file {path}: {exc}") from exc

    if not isinstance(payload, dict):
        raise MomentumFeatureError(f"{path} must contain a YAML mapping")

    return payload


def load_verified_monthly_decisions(
    project_root: Path,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    manifest_path = project_root / "storage" / "manifests" / "canonical" / "monthly_pre_frozen.json"

    manifest = _load_json(manifest_path)

    if manifest.get("dataset") != "monthly_pre_frozen":
        raise MomentumFeatureError("unexpected monthly canonical dataset")

    if manifest.get("frozen_test_accessed") is not False:
        raise MomentumFeatureError("monthly manifest does not preserve frozen-test seal")

    entry = manifest["files"]["asset_decisions"]
    path = project_root / entry["path"]

    if not path.is_file():
        raise MomentumFeatureError(f"monthly decision file is missing: {path}")

    actual_hash = sha256_file(path)

    if actual_hash != entry["sha256"]:
        raise MomentumFeatureError("monthly asset-decision SHA-256 mismatch")

    if path.stat().st_size != entry["bytes"]:
        raise MomentumFeatureError("monthly asset-decision byte-count mismatch")

    decisions = pd.read_parquet(path)

    if len(decisions) != entry["rows"]:
        raise MomentumFeatureError("monthly asset-decision row-count mismatch")

    provenance = {
        "manifest_path": str(manifest_path.relative_to(project_root)),
        "source_git_commit": manifest["git_commit"],
        "path": str(path.relative_to(project_root)),
        "sha256": actual_hash,
        "bytes": path.stat().st_size,
        "rows": len(decisions),
    }

    return decisions, provenance


def load_frozen_primary_rule(
    project_root: Path,
) -> tuple[dict[str, Any], dict[str, Any]]:
    path = project_root / "configs" / "experiments_v1.yaml"
    config = _load_yaml(path)

    candidates = config.get("candidate_rules")

    if not isinstance(candidates, list):
        raise MomentumFeatureError("candidate_rules must be a list")

    matching = [rule for rule in candidates if rule.get("id") == RULE_ID]

    if len(matching) != 1:
        raise MomentumFeatureError(f"expected exactly one frozen rule {RULE_ID}")

    rule = matching[0]

    if rule.get("role") != "primary":
        raise MomentumFeatureError("absolute momentum rule is not marked primary")

    lookback = int(rule["lookback_months"])
    threshold = float(rule["trend_threshold"])
    slot_weight = float(rule["asset_weight_when_eligible"])
    destination = str(rule["ineligible_weight_destination"])

    if lookback != EXPECTED_LOOKBACK_MONTHS:
        raise MomentumFeatureError("primary lookback differs from frozen design")

    if not math.isclose(
        threshold,
        EXPECTED_THRESHOLD,
        rel_tol=0,
        abs_tol=1e-15,
    ):
        raise MomentumFeatureError("primary threshold differs from frozen design")

    if not math.isclose(
        slot_weight,
        EXPECTED_SLOT_WEIGHT,
        rel_tol=0,
        abs_tol=1e-15,
    ):
        raise MomentumFeatureError("fixed sleeve weight differs from frozen design")

    if destination != EXPECTED_CASH_DESTINATION:
        raise MomentumFeatureError("fallback destination differs from frozen design")

    normalized = {
        "id": RULE_ID,
        "lookback_months": lookback,
        "trend_threshold": threshold,
        "asset_weight_when_eligible": slot_weight,
        "ineligible_weight_destination": destination,
    }

    provenance = {
        "path": str(path.relative_to(project_root)),
        "sha256": sha256_file(path),
    }

    return normalized, provenance


def build_absolute_momentum_features(
    decisions: pd.DataFrame,
    *,
    lookback_months: int,
    threshold: float,
    slot_weight: float,
    expected_symbols: tuple[str, ...] | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    required = {
        "decision_id",
        "signal_month",
        "signal_session_date",
        "signal_close_utc",
        "execution_session_date",
        "execution_open_utc",
        "execution_partition",
        "symbol",
        "signal_adj_close",
    }

    missing = sorted(required - set(decisions.columns))

    if missing:
        raise MomentumFeatureError("monthly decisions are missing columns: " + ", ".join(missing))

    if lookback_months <= 0:
        raise MomentumFeatureError("lookback_months must be positive")

    if slot_weight <= 0 or slot_weight > 1:
        raise MomentumFeatureError("slot_weight must be in (0, 1]")

    frame = decisions[
        [
            "decision_id",
            "signal_month",
            "signal_session_date",
            "signal_close_utc",
            "execution_session_date",
            "execution_open_utc",
            "execution_partition",
            "symbol",
            "signal_adj_close",
        ]
    ].copy()

    if frame.duplicated(["decision_id", "symbol"]).any():
        raise MomentumFeatureError("duplicate monthly decision-symbol keys")

    if frame["signal_adj_close"].isna().any():
        raise MomentumFeatureError("signal adjusted closes contain nulls")

    if (frame["signal_adj_close"] <= 0).any():
        raise MomentumFeatureError("signal adjusted closes must be positive")

    frame = frame.sort_values(
        ["symbol", "signal_session_date"],
        kind="stable",
    ).reset_index(drop=True)

    lag_columns = {
        "decision_id": "lookback_decision_id",
        "signal_month": "lookback_signal_month",
        "signal_session_date": ("lookback_signal_session_date"),
        "signal_adj_close": ("lookback_signal_adj_close"),
    }

    grouped = frame.groupby(
        "symbol",
        sort=False,
        group_keys=False,
    )

    for source, destination in lag_columns.items():
        frame[destination] = grouped[source].shift(lookback_months)

    available = frame.loc[frame["lookback_signal_adj_close"].notna()].copy()

    if available.empty:
        raise MomentumFeatureError("no rows have sufficient momentum history")

    current_periods = pd.PeriodIndex(
        available["signal_month"],
        freq="M",
    )

    lookback_periods = pd.PeriodIndex(
        available["lookback_signal_month"],
        freq="M",
    )

    month_gaps = current_periods.astype("int64") - lookback_periods.astype("int64")

    if not np.all(month_gaps == lookback_months):
        observed = sorted(set(int(value) for value in month_gaps))

        raise MomentumFeatureError(
            "momentum lag is not exactly "
            f"{lookback_months} calendar months; "
            f"observed gaps={observed}"
        )

    available["lookback_months"] = lookback_months

    available["momentum_total_return"] = (
        available["signal_adj_close"] / available["lookback_signal_adj_close"] - 1.0
    )

    if not np.isfinite(available["momentum_total_return"]).all():
        raise MomentumFeatureError("momentum contains non-finite values")

    available["trend_threshold"] = threshold

    available["is_eligible"] = available["momentum_total_return"] > threshold

    available["fixed_sleeve_weight"] = slot_weight

    available["risky_target_weight"] = np.where(
        available["is_eligible"],
        slot_weight,
        0.0,
    )

    available["tbill_3m_fallback_weight"] = np.where(
        available["is_eligible"],
        0.0,
        slot_weight,
    )

    available["total_slot_target_weight"] = (
        available["risky_target_weight"] + available["tbill_3m_fallback_weight"]
    )

    if not np.allclose(
        available["total_slot_target_weight"],
        slot_weight,
        rtol=0,
        atol=1e-15,
    ):
        raise MomentumFeatureError("fixed sleeve weights do not reconcile")

    if (available["execution_session_date"] >= FROZEN_TEST_START.isoformat()).any():
        raise MomentumFeatureError("momentum features contain frozen-test executions")

    if expected_symbols is not None:
        observed_symbols = set(available["symbol"].astype(str))
        expected_symbol_set = set(expected_symbols)

        if observed_symbols != expected_symbol_set:
            raise MomentumFeatureError("feature symbols differ from frozen universe")

        decision_counts = available.groupby("decision_id")["symbol"].nunique()

        if not (decision_counts == len(expected_symbols)).all():
            raise MomentumFeatureError("not every decision contains the full universe")

    available = available.sort_values(
        ["execution_session_date", "symbol"],
        kind="stable",
    ).reset_index(drop=True)

    summary = available.groupby(
        [
            "decision_id",
            "signal_month",
            "signal_session_date",
            "signal_close_utc",
            "execution_session_date",
            "execution_open_utc",
            "execution_partition",
        ],
        sort=False,
        as_index=False,
    ).agg(
        eligible_asset_count=(
            "is_eligible",
            "sum",
        ),
        risky_target_weight=(
            "risky_target_weight",
            "sum",
        ),
        tbill_3m_target_weight=(
            "tbill_3m_fallback_weight",
            "sum",
        ),
    )

    summary["eligible_asset_count"] = summary["eligible_asset_count"].astype(int)

    summary["total_target_weight"] = (
        summary["risky_target_weight"] + summary["tbill_3m_target_weight"]
    )

    if not np.allclose(
        summary["total_target_weight"],
        1.0,
        rtol=0,
        atol=1e-12,
    ):
        raise MomentumFeatureError("decision target weights do not sum to one")

    if available.isna().any().any():
        raise MomentumFeatureError("available momentum features contain nulls")

    if summary.isna().any().any():
        raise MomentumFeatureError("momentum decision summaries contain nulls")

    return available, summary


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


def write_absolute_momentum_features(
    project_root: Path,
) -> dict[str, Any]:
    root = project_root.resolve()
    state = git_state(root)

    if state["dirty"]:
        raise MomentumFeatureError(
            "Git working tree must be clean before building momentum features"
        )

    decisions, monthly_provenance = load_verified_monthly_decisions(root)

    rule, rule_provenance = load_frozen_primary_rule(root)

    features, decision_targets = build_absolute_momentum_features(
        decisions,
        lookback_months=rule["lookback_months"],
        threshold=rule["trend_threshold"],
        slot_weight=rule["asset_weight_when_eligible"],
        expected_symbols=RESEARCH_UNIVERSE,
    )

    if len(features) != EXPECTED_FEATURE_ROWS:
        raise MomentumFeatureError(
            f"feature rows={len(features)}, expected={EXPECTED_FEATURE_ROWS}"
        )

    if len(decision_targets) != EXPECTED_FEATURE_DECISIONS:
        raise MomentumFeatureError(
            f"feature decisions={len(decision_targets)}, expected={EXPECTED_FEATURE_DECISIONS}"
        )

    warmup_rows = len(decisions) - len(features)

    if warmup_rows != EXPECTED_WARMUP_ROWS:
        raise MomentumFeatureError(f"warmup rows={warmup_rows}, expected={EXPECTED_WARMUP_ROWS}")

    partition_counts = decision_targets["execution_partition"].value_counts().to_dict()

    if int(partition_counts.get("development", 0)) != 94:
        raise MomentumFeatureError("expected 94 development feature decisions")

    if int(partition_counts.get("validation", 0)) != 60:
        raise MomentumFeatureError("expected 60 validation feature decisions")

    if "warmup" in partition_counts:
        raise MomentumFeatureError("warmup decisions leaked into available features")

    canonical_root = root / "data" / "canonical"

    features_path = canonical_root / "absolute_momentum_12m_asset_features_pre_frozen.parquet"

    targets_path = canonical_root / "absolute_momentum_12m_decision_targets_pre_frozen.parquet"

    _atomic_parquet(features, features_path)
    _atomic_parquet(decision_targets, targets_path)

    manifest_path = (
        root
        / "storage"
        / "manifests"
        / "canonical"
        / "absolute_momentum_12m_features_pre_frozen.json"
    )

    manifest = {
        "schema_version": 1,
        "mode": "research_only",
        "dataset": ("absolute_momentum_12m_features_pre_frozen"),
        "rule_id": RULE_ID,
        "git_commit": state["commit"],
        "git_dirty": False,
        "frozen_test_accessed": False,
        "methodology": {
            "signal_price": "adjusted_month_end_close",
            "lookback_months": rule["lookback_months"],
            "trend_operator": ">",
            "trend_threshold": rule["trend_threshold"],
            "fixed_sleeve_weight": rule["asset_weight_when_eligible"],
            "ineligible_weight_destination": rule["ineligible_weight_destination"],
        },
        "counts": {
            "feature_decisions": len(decision_targets),
            "feature_rows": len(features),
            "development_decisions": int(partition_counts["development"]),
            "validation_decisions": int(partition_counts["validation"]),
            "warmup_decisions_excluded": (EXPECTED_WARMUP_DECISIONS),
            "warmup_rows_excluded": warmup_rows,
            "eligible_asset_rows": int(features["is_eligible"].sum()),
            "ineligible_asset_rows": int((~features["is_eligible"]).sum()),
        },
        "boundaries": {
            "first_signal_session": (decision_targets.iloc[0]["signal_session_date"]),
            "first_execution_session": (decision_targets.iloc[0]["execution_session_date"]),
            "last_signal_session": (decision_targets.iloc[-1]["signal_session_date"]),
            "last_execution_session": (decision_targets.iloc[-1]["execution_session_date"]),
        },
        "inputs": {
            "monthly_decisions": monthly_provenance,
            "experiments": rule_provenance,
        },
        "files": {
            "asset_features": {
                "path": str(features_path.relative_to(root)),
                "sha256": sha256_file(features_path),
                "bytes": features_path.stat().st_size,
                "rows": len(features),
            },
            "decision_targets": {
                "path": str(targets_path.relative_to(root)),
                "sha256": sha256_file(targets_path),
                "bytes": targets_path.stat().st_size,
                "rows": len(decision_targets),
            },
        },
    }

    _atomic_json(manifest, manifest_path)

    return {
        "features_path": features_path,
        "targets_path": targets_path,
        "manifest_path": manifest_path,
        "manifest": manifest,
    }

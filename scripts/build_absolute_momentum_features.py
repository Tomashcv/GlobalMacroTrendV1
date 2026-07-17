from __future__ import annotations

from pathlib import Path

from global_macro_trend.features.momentum import (
    MomentumFeatureError,
    write_absolute_momentum_features,
)


def main() -> None:
    project_root = Path(__file__).resolve().parents[1]

    result = write_absolute_momentum_features(project_root)

    manifest = result["manifest"]
    counts = manifest["counts"]
    boundaries = manifest["boundaries"]

    print("=== ABSOLUTE MOMENTUM 12M FEATURES ===")
    print("Status: PASS")
    print(f"Feature decisions: {counts['feature_decisions']}")
    print(f"Feature rows: {counts['feature_rows']}")
    print(f"Development decisions: {counts['development_decisions']}")
    print(f"Validation decisions: {counts['validation_decisions']}")
    print(f"Warm-up decisions excluded: {counts['warmup_decisions_excluded']}")
    print(f"Eligible asset rows: {counts['eligible_asset_rows']}")
    print(f"Ineligible asset rows: {counts['ineligible_asset_rows']}")
    print(f"First signal: {boundaries['first_signal_session']}")
    print(f"First execution: {boundaries['first_execution_session']}")
    print(f"Last signal: {boundaries['last_signal_session']}")
    print(f"Last execution: {boundaries['last_execution_session']}")
    print(f"Frozen-test accessed: {manifest['frozen_test_accessed']}")
    print(f"Manifest: {result['manifest_path']}")


if __name__ == "__main__":
    try:
        main()
    except MomentumFeatureError as exc:
        raise SystemExit(f"ERROR: {exc}") from None

from __future__ import annotations

from pathlib import Path

from global_macro_trend.backtest.baselines import (
    BaselineBuildError,
    write_baseline_ledgers,
)


def main() -> None:
    project_root = Path(__file__).resolve().parents[1]
    result = write_baseline_ledgers(project_root)
    manifest = result["manifest"]

    print("=== BASELINE LEDGER BUILD ===")
    print("Status: PASS")
    print(f"Baselines: {len(manifest['baseline_ids'])}")
    print(f"Cost scenarios: {len(manifest['cost_scenarios'])}")
    print(f"Evaluated periods: {manifest['counts']['evaluated_periods']}")
    print(f"Development periods: {manifest['counts']['development_periods']}")
    print(f"Validation periods: {manifest['counts']['validation_periods']}")
    print(f"Ledger rows: {manifest['counts']['baseline_period_rows']}")
    print(f"Weight rows: {manifest['counts']['baseline_weight_rows']}")
    print(f"First period: {manifest['boundaries']['first_period_start']}")
    print(f"Last period end: {manifest['boundaries']['last_period_end']}")
    print(f"Frozen-test accessed: {manifest['frozen_test_accessed']}")
    print(f"Manifest: {result['manifest_path']}")


if __name__ == "__main__":
    try:
        main()
    except BaselineBuildError as exc:
        raise SystemExit(f"ERROR: {exc}") from None

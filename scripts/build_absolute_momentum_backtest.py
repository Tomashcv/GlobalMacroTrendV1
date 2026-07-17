from __future__ import annotations

from pathlib import Path

from global_macro_trend.backtest.absolute_momentum import (
    AbsoluteMomentumBacktestError,
    write_absolute_momentum_ledgers,
)


def main() -> None:
    project_root = Path(__file__).resolve().parents[1]

    result = write_absolute_momentum_ledgers(project_root)

    manifest = result["manifest"]
    counts = manifest["counts"]

    print("=== ABSOLUTE MOMENTUM 12M BACKTEST ===")
    print("Status: PASS")
    print(f"Evaluated periods: {counts['evaluated_periods']}")
    print(f"Development periods: {counts['development_periods']}")
    print(f"Validation periods: {counts['validation_periods']}")
    print(f"Cost scenarios: {len(manifest['cost_scenarios'])}")
    print(f"Ledger rows: {counts['strategy_period_rows']}")
    print(f"Weight rows: {counts['strategy_weight_rows']}")
    print(f"Terminal decisions excluded: {counts['terminal_decisions_excluded']}")
    print(f"First period: {manifest['boundaries']['first_period_start']}")
    print(f"Last period end: {manifest['boundaries']['last_period_end']}")
    print(f"Frozen-test accessed: {manifest['frozen_test_accessed']}")
    print(f"Manifest: {result['manifest_path']}")


if __name__ == "__main__":
    try:
        main()
    except AbsoluteMomentumBacktestError as exc:
        raise SystemExit(f"ERROR: {exc}") from None

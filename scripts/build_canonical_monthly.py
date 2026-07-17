from __future__ import annotations

from pathlib import Path

from global_macro_trend.canonical.monthly import (
    MonthlyBuildError,
    write_canonical_monthly,
)


def main() -> None:
    project_root = Path(__file__).resolve().parents[1]
    result = write_canonical_monthly(project_root)
    manifest = result["manifest"]

    print("=== CANONICAL MONTHLY BUILD ===")
    print("Status: PASS")
    print(f"Monthly decisions: {manifest['counts']['monthly_decisions']}")
    print(f"Asset decision rows: {manifest['counts']['asset_decision_rows']}")
    print(f"Complete periods: {manifest['counts']['complete_periods']}")
    print(f"Asset period rows: {manifest['counts']['asset_period_rows']}")
    print(f"Terminal incomplete decisions: {manifest['counts']['terminal_incomplete_decisions']}")
    print(f"First signal: {manifest['boundaries']['first_signal_session']}")
    print(f"Last signal included: {manifest['boundaries']['last_signal_session']}")
    print(f"Last execution included: {manifest['boundaries']['last_execution_session']}")
    print(f"Last complete period end: {manifest['boundaries']['last_complete_period_end']}")
    print(f"Frozen-test accessed: {manifest['frozen_test_accessed']}")
    print(f"Manifest: {result['manifest_path']}")


if __name__ == "__main__":
    try:
        main()
    except MonthlyBuildError as exc:
        raise SystemExit(f"ERROR: {exc}") from None

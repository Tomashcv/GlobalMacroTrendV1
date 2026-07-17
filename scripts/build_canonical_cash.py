from __future__ import annotations

from pathlib import Path

from global_macro_trend.canonical.cash import (
    CashBuildError,
    write_canonical_cash,
)


def main() -> None:
    project_root = Path(__file__).resolve().parents[1]
    result = write_canonical_cash(project_root)
    manifest = result["manifest"]
    summary = manifest["summary"]

    print("=== CANONICAL CASH BUILD ===")
    print("Status: PASS")
    print(f"Sessions: {summary['session_count']}")
    print(f"Intervals: {summary['interval_count']}")
    print(
        "Rate range: "
        f"{summary['minimum_annual_rate_pct']:.4f}% -> "
        f"{summary['maximum_annual_rate_pct']:.4f}%"
    )
    print(f"Maximum staleness: {summary['maximum_rate_staleness_days']} days")
    print(f"Final TBILL_3M index: {summary['final_tbill_3m_index']:.8f}")
    print(f"Frozen-test accessed: {manifest['frozen_test_accessed']}")
    print(f"Open index: {result['open_index_path']}")
    print(f"Intervals: {result['intervals_path']}")
    print(f"Manifest: {result['manifest_path']}")


if __name__ == "__main__":
    try:
        main()
    except CashBuildError as exc:
        raise SystemExit(f"ERROR: {exc}") from None

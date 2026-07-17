from __future__ import annotations

from pathlib import Path

from global_macro_trend.canonical.daily import (
    CanonicalBuildError,
    write_canonical_daily,
)


def main() -> None:
    project_root = Path(__file__).resolve().parents[1]

    result = write_canonical_daily(project_root)
    manifest = result["manifest"]

    print("=== CANONICAL DAILY BUILD ===")
    print("Status: PASS")
    print(f"Symbols: {manifest['symbol_count']}")
    print(f"Sessions: {manifest['session_count']}")
    print(f"Daily rows: {manifest['daily_row_count']}")
    print(f"Month-end sessions: {manifest['month_end_session_count']}")
    print(f"Early closes: {manifest['early_close_count']}")
    print(f"Frozen-test accessed: {manifest['window']['frozen_test_accessed']}")
    print(f"Git commit: {manifest['git_commit']}")
    print(f"Daily file: {result['daily_path']}")
    print(f"Sessions file: {result['sessions_path']}")
    print(f"Manifest: {result['manifest_path']}")


if __name__ == "__main__":
    try:
        main()
    except CanonicalBuildError as exc:
        raise SystemExit(f"ERROR: {exc}") from None

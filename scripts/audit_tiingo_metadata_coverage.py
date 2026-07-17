from __future__ import annotations

import json
from pathlib import Path

from global_macro_trend.audits.metadata_coverage import (
    audit_tiingo_metadata_coverage,
    render_metadata_coverage_markdown,
)

SYMBOLS = [
    "SPY",
    "QQQ",
    "EFA",
    "EEM",
    "IEF",
    "TLT",
    "GLD",
    "DBC",
    "VNQ",
]


def main() -> None:
    project_root = Path(__file__).resolve().parents[1]

    audit = audit_tiingo_metadata_coverage(
        project_root,
        symbols=SYMBOLS,
        lookback_months=12,
    )

    output_directory = project_root / "storage" / "audits" / "tiingo" / "metadata_coverage"

    output_directory.mkdir(parents=True, exist_ok=True)

    json_path = output_directory / "metadata_coverage_v1.json"
    markdown_path = output_directory / "metadata_coverage_v1.md"

    json_path.write_text(
        json.dumps(audit, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    markdown_path.write_text(
        render_metadata_coverage_markdown(audit),
        encoding="utf-8",
    )

    print("=== TIINGO METADATA-COVERAGE AUDIT ===")
    print(f"Status: {str(audit['status']).upper()}")
    print(f"Symbols: {audit['symbol_count_valid']}/{audit['symbol_count_requested']}")
    print(f"Common start: {audit['common_start_date']}")
    print(f"Common end:   {audit['common_end_date']}")
    print("Limiting start symbols: " + ", ".join(audit["limiting_start_symbols"]))
    print(f"First eligible signal: {audit['first_eligible_signal_date']}")
    print(f"First eligible execution: {audit['first_eligible_execution_date']}")
    print(f"JSON report: {json_path}")
    print(f"Markdown report: {markdown_path}")

    if audit["status"] != "pass":
        print()
        print("Failures:")

        for failure in audit["failures"]:
            print(f"- {failure}")

        raise SystemExit(1)


if __name__ == "__main__":
    main()

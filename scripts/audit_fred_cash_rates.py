from __future__ import annotations

import json
from pathlib import Path

from global_macro_trend.audits.fred_cash_rates import (
    FredCashAuditError,
    audit_fred_cash_rate_rows,
    load_verified_fred_snapshot,
    render_fred_cash_rate_markdown,
)


def main() -> None:
    project_root = Path(__file__).resolve().parents[1]

    dgs_metadata, dgs_rows, dgs_provenance = load_verified_fred_snapshot(
        project_root,
        series_id="DGS3MO",
    )

    dtb_metadata, dtb_rows, dtb_provenance = load_verified_fred_snapshot(
        project_root,
        series_id="DTB3",
    )

    audit = audit_fred_cash_rate_rows(
        dgs_rows,
        dtb_rows,
    )

    metadata_failures: list[str] = []

    for series_id, metadata in (
        ("DGS3MO", dgs_metadata),
        ("DTB3", dtb_metadata),
    ):
        if metadata.get("units") != "Percent":
            metadata_failures.append(f"{series_id}: units={metadata.get('units')!r}")

        if metadata.get("frequency") != "Daily":
            metadata_failures.append(f"{series_id}: frequency={metadata.get('frequency')!r}")

    audit["metadata"] = {
        "DGS3MO": {
            "title": dgs_metadata.get("title"),
            "units": dgs_metadata.get("units"),
            "frequency": dgs_metadata.get("frequency"),
            "seasonal_adjustment": dgs_metadata.get("seasonal_adjustment"),
        },
        "DTB3": {
            "title": dtb_metadata.get("title"),
            "units": dtb_metadata.get("units"),
            "frequency": dtb_metadata.get("frequency"),
            "seasonal_adjustment": dtb_metadata.get("seasonal_adjustment"),
        },
    }

    audit["input_snapshots"] = [
        dgs_provenance,
        dtb_provenance,
    ]

    audit["failures"].extend(metadata_failures)

    if audit["failures"]:
        audit["status"] = "fail"

    output_directory = project_root / "storage" / "audits" / "fred" / "cash_rates"

    output_directory.mkdir(parents=True, exist_ok=True)

    json_path = output_directory / "cash_rate_audit_v1.json"
    markdown_path = output_directory / "cash_rate_audit_v1.md"

    json_path.write_text(
        json.dumps(audit, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    markdown_path.write_text(
        render_fred_cash_rate_markdown(audit),
        encoding="utf-8",
    )

    print("=== FRED CASH-RATE CROSS-CHECK ===")
    print(f"Status: {str(audit['status']).upper()}")
    print(f"Date grids equal: {audit['date_grid_equal']}")
    print(f"Missing masks equal: {audit['missing_mask_equal']}")
    print(f"Paired numeric rows: {audit['paired_numeric_count']}")
    print(f"Correlation: {audit['correlation']:.8f}")
    print(f"Median absolute spread: {audit['median_absolute_spread_pct_points']:.6f}")
    print(f"P99 absolute spread: {audit['p99_absolute_spread_pct_points']:.6f}")
    print(f"Maximum absolute spread: {audit['maximum_absolute_spread_pct_points']:.6f}")
    print(f"JSON report: {json_path}")
    print(f"Markdown report: {markdown_path}")

    if audit["status"] != "pass":
        print()
        print("Failures:")

        for failure in audit["failures"]:
            print(f"- {failure}")

        raise SystemExit(1)


if __name__ == "__main__":
    try:
        main()
    except FredCashAuditError as exc:
        raise SystemExit(f"ERROR: {exc}") from None

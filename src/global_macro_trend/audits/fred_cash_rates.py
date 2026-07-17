from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pandas as pd

EXPECTED_START = "2006-01-01"
EXPECTED_END = "2019-12-31"


class FredCashAuditError(ValueError):
    """Raised when verified FRED inputs cannot be audited safely."""


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()

    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)

    return digest.hexdigest()


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise FredCashAuditError(f"could not read JSON file {path}: {exc}") from exc


def load_verified_fred_snapshot(
    project_root: Path,
    *,
    series_id: str,
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    root = project_root.resolve()
    normalized_id = series_id.strip().upper()

    manifest_directory = root / "storage" / "manifests" / "fred" / normalized_id

    candidates = sorted(manifest_directory.glob("*.json"))

    if not candidates:
        raise FredCashAuditError(f"{normalized_id}: no FRED manifest was found")

    manifest_path = candidates[-1]
    manifest = _load_json(manifest_path)

    if str(manifest.get("series_id", "")).upper() != normalized_id:
        raise FredCashAuditError(f"{normalized_id}: manifest series mismatch")

    request = manifest.get("request", {})

    if request.get("observation_start") != EXPECTED_START:
        raise FredCashAuditError(f"{normalized_id}: unexpected observation start")

    if request.get("observation_end") != EXPECTED_END:
        raise FredCashAuditError(f"{normalized_id}: unexpected observation end")

    files = manifest.get("files", {})

    metadata_entry = files.get("metadata", {})
    observations_entry = files.get("observations", {})

    metadata_path = root / str(metadata_entry.get("path", ""))
    observations_path = root / str(observations_entry.get("path", ""))

    for label, path, entry in (
        ("metadata", metadata_path, metadata_entry),
        ("observations", observations_path, observations_entry),
    ):
        if not path.is_file():
            raise FredCashAuditError(f"{normalized_id}: {label} file is missing")

        actual_hash = _sha256_file(path)

        if actual_hash != entry.get("sha256"):
            raise FredCashAuditError(f"{normalized_id}: {label} SHA-256 mismatch")

        if path.stat().st_size != entry.get("bytes"):
            raise FredCashAuditError(f"{normalized_id}: {label} byte-count mismatch")

    metadata = _load_json(metadata_path)
    observations = _load_json(observations_path)

    if not isinstance(metadata, dict):
        raise FredCashAuditError(f"{normalized_id}: metadata must be an object")

    if not isinstance(observations, list):
        raise FredCashAuditError(f"{normalized_id}: observations must be a list")

    if len(observations) != observations_entry.get("rows"):
        raise FredCashAuditError(f"{normalized_id}: observation row-count mismatch")

    provenance = {
        "series_id": normalized_id,
        "manifest_path": str(manifest_path.relative_to(root)),
        "metadata_path": str(metadata_path.relative_to(root)),
        "observations_path": str(observations_path.relative_to(root)),
        "observations_sha256": observations_entry["sha256"],
        "retrieved_at_utc": manifest.get("retrieved_at_utc"),
    }

    return metadata, observations, provenance


def observations_to_frame(
    observations: list[dict[str, Any]],
    *,
    series_id: str,
) -> pd.DataFrame:
    records: list[dict[str, Any]] = []

    for row in observations:
        raw_value = str(row["value"])

        records.append(
            {
                "observation_date": str(row["date"]),
                "value_pct": (float(raw_value) if raw_value != "." else float("nan")),
                "is_missing": raw_value == ".",
            }
        )

    frame = pd.DataFrame.from_records(records)

    if frame.empty:
        raise FredCashAuditError(f"{series_id}: observation frame is empty")

    frame["observation_date"] = pd.to_datetime(
        frame["observation_date"],
        format="%Y-%m-%d",
    )

    if frame["observation_date"].duplicated().any():
        raise FredCashAuditError(f"{series_id}: duplicate observation dates")

    if not frame["observation_date"].is_monotonic_increasing:
        raise FredCashAuditError(f"{series_id}: observation dates are not sorted")

    return frame


def discount_to_investment_yield_pct(
    discount_yield_pct: pd.Series,
    *,
    maturity_days: int = 91,
) -> pd.Series:
    """Convert a T-bill bank-discount quote to an investment-yield proxy."""
    if maturity_days <= 0:
        raise ValueError("maturity_days must be positive")

    discount_decimal = discount_yield_pct / 100.0

    price_per_dollar = 1.0 - discount_decimal * maturity_days / 360.0

    if (price_per_dollar <= 0).any():
        raise FredCashAuditError("DTB3 conversion produced a non-positive bill price")

    investment_decimal = (1.0 / price_per_dollar - 1.0) * 365.0 / maturity_days

    return investment_decimal * 100.0


def audit_fred_cash_rate_rows(
    dgs3mo_observations: list[dict[str, Any]],
    dtb3_observations: list[dict[str, Any]],
    *,
    minimum_overlap: int = 3000,
    minimum_correlation: float = 0.98,
    maximum_median_absolute_spread: float = 0.25,
    maximum_p99_absolute_spread: float = 0.75,
    maximum_absolute_spread: float = 1.50,
) -> dict[str, Any]:
    failures: list[str] = []

    dgs = observations_to_frame(
        dgs3mo_observations,
        series_id="DGS3MO",
    ).rename(
        columns={
            "value_pct": "dgs3mo_pct",
            "is_missing": "dgs3mo_missing",
        }
    )

    dtb = observations_to_frame(
        dtb3_observations,
        series_id="DTB3",
    ).rename(
        columns={
            "value_pct": "dtb3_discount_pct",
            "is_missing": "dtb3_missing",
        }
    )

    dgs_dates = dgs["observation_date"].tolist()
    dtb_dates = dtb["observation_date"].tolist()

    date_grid_equal = dgs_dates == dtb_dates

    if not date_grid_equal:
        failures.append("DGS3MO and DTB3 observation-date grids differ")

    merged = dgs.merge(
        dtb,
        on="observation_date",
        how="outer",
        validate="one_to_one",
    ).sort_values("observation_date")

    missing_mask_equal = bool((merged["dgs3mo_missing"] == merged["dtb3_missing"]).all())

    if not missing_mask_equal:
        failures.append("DGS3MO and DTB3 missing-value masks differ")

    paired = merged.dropna(subset=["dgs3mo_pct", "dtb3_discount_pct"]).copy()

    overlap_count = len(paired)

    if overlap_count < minimum_overlap:
        failures.append(f"numeric overlap={overlap_count}, minimum required={minimum_overlap}")

    correlation: float | None = None
    median_absolute_spread: float | None = None
    p99_absolute_spread: float | None = None
    maximum_observed_spread: float | None = None
    mean_signed_spread: float | None = None

    if overlap_count >= 2:
        paired["dtb3_investment_proxy_pct"] = discount_to_investment_yield_pct(
            paired["dtb3_discount_pct"]
        )

        paired["spread_pct_points"] = paired["dgs3mo_pct"] - paired["dtb3_investment_proxy_pct"]

        absolute_spread = paired["spread_pct_points"].abs()

        correlation = float(paired["dgs3mo_pct"].corr(paired["dtb3_investment_proxy_pct"]))

        median_absolute_spread = float(absolute_spread.median())

        p99_absolute_spread = float(absolute_spread.quantile(0.99))

        maximum_observed_spread = float(absolute_spread.max())

        mean_signed_spread = float(paired["spread_pct_points"].mean())

        if correlation < minimum_correlation:
            failures.append(f"correlation={correlation:.6f}, minimum={minimum_correlation:.6f}")

        if median_absolute_spread > maximum_median_absolute_spread:
            failures.append(
                f"median absolute spread={median_absolute_spread:.6f} percentage points"
            )

        if p99_absolute_spread > maximum_p99_absolute_spread:
            failures.append(f"p99 absolute spread={p99_absolute_spread:.6f} percentage points")

        if maximum_observed_spread > maximum_absolute_spread:
            failures.append(
                f"maximum absolute spread={maximum_observed_spread:.6f} percentage points"
            )

    negative_dgs_rows = int((dgs["dgs3mo_pct"].dropna() < 0).sum())

    negative_dtb_rows = int((dtb["dtb3_discount_pct"].dropna() < 0).sum())

    return {
        "schema_version": 1,
        "mode": "research_only",
        "audit": "fred_cash_rate_cross_check",
        "status": "pass" if not failures else "fail",
        "date_grid_equal": date_grid_equal,
        "missing_mask_equal": missing_mask_equal,
        "dgs3mo_row_count": len(dgs),
        "dtb3_row_count": len(dtb),
        "dgs3mo_numeric_count": int(dgs["dgs3mo_pct"].notna().sum()),
        "dtb3_numeric_count": int(dtb["dtb3_discount_pct"].notna().sum()),
        "dgs3mo_missing_count": int(dgs["dgs3mo_pct"].isna().sum()),
        "dtb3_missing_count": int(dtb["dtb3_discount_pct"].isna().sum()),
        "paired_numeric_count": overlap_count,
        "negative_dgs3mo_rows": negative_dgs_rows,
        "negative_dtb3_rows": negative_dtb_rows,
        "dtb3_conversion": {
            "method": "bank_discount_to_investment_yield_proxy",
            "maturity_days": 91,
            "discount_day_count": 360,
            "investment_day_count": 365,
        },
        "correlation": correlation,
        "mean_signed_spread_pct_points": mean_signed_spread,
        "median_absolute_spread_pct_points": (median_absolute_spread),
        "p99_absolute_spread_pct_points": p99_absolute_spread,
        "maximum_absolute_spread_pct_points": (maximum_observed_spread),
        "thresholds": {
            "minimum_overlap": minimum_overlap,
            "minimum_correlation": minimum_correlation,
            "maximum_median_absolute_spread": (maximum_median_absolute_spread),
            "maximum_p99_absolute_spread": (maximum_p99_absolute_spread),
            "maximum_absolute_spread": maximum_absolute_spread,
        },
        "failures": failures,
    }


def render_fred_cash_rate_markdown(
    audit: dict[str, Any],
) -> str:
    def number(value: object, digits: int = 6) -> str:
        if value is None:
            return "n/a"
        return f"{float(value):.{digits}f}"

    lines = [
        "# FRED cash-rate cross-check",
        "",
        f"- Status: **{str(audit['status']).upper()}**",
        f"- Date grids equal: `{audit['date_grid_equal']}`",
        f"- Missing masks equal: `{audit['missing_mask_equal']}`",
        (
            "- DGS3MO rows/numeric/missing: "
            f"{audit['dgs3mo_row_count']} / "
            f"{audit['dgs3mo_numeric_count']} / "
            f"{audit['dgs3mo_missing_count']}"
        ),
        (
            "- DTB3 rows/numeric/missing: "
            f"{audit['dtb3_row_count']} / "
            f"{audit['dtb3_numeric_count']} / "
            f"{audit['dtb3_missing_count']}"
        ),
        (f"- Paired numeric observations: {audit['paired_numeric_count']}"),
        (f"- Correlation: `{number(audit['correlation'])}`"),
        (
            "- Mean signed spread: "
            f"`{number(audit['mean_signed_spread_pct_points'])}` "
            "percentage points"
        ),
        (
            "- Median absolute spread: "
            f"`{number(audit['median_absolute_spread_pct_points'])}` "
            "percentage points"
        ),
        (
            "- P99 absolute spread: "
            f"`{number(audit['p99_absolute_spread_pct_points'])}` "
            "percentage points"
        ),
        (
            "- Maximum absolute spread: "
            f"`{number(audit['maximum_absolute_spread_pct_points'])}` "
            "percentage points"
        ),
        "",
        "DTB3 is converted from bank-discount basis to a 91-day "
        "investment-yield proxy solely for an independent cross-check.",
    ]

    if audit["failures"]:
        lines.extend(["", "## Failures", ""])

        for failure in audit["failures"]:
            lines.append(f"- {failure}")

    return "\n".join(lines) + "\n"

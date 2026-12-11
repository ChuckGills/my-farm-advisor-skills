#!/usr/bin/env python3
# ruff: noqa: E402
"""Download USDA NASS state crop condition and production statistics.

Two Quick Stats pulls, both state-level:

1. Weekly crop condition (percent excellent/good/fair/poor/very poor) for
   corn, soybeans, and wheat, 2021 onward. This is the official US supply
   read that a trader compares against the board.
2. Annual yield, production, area planted, and area harvested for the same
   crops, so the dashboard can weight states by real production.

The API key is read from ``NASS_API_KEY`` (never committed) or ``--key``.

Outputs (under ``shared/nass/`` in the runtime):

    nass_condition_weekly.csv   state, commodity, week_ending, rating, pct
    nass_state_annual.csv       state, commodity, year, statistic, value, unit
    metadata.json               query record, key source, pull timestamp
    manifest.json               row counts and coverage

Usage:
    export NASS_API_KEY=...
    python scripts/ingest/download_nass_stats.py --start-year 2021 --end-year 2026
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import pandas as pd  # noqa: E402
import requests  # noqa: E402

from paths import SHARED_ROOT  # noqa: E402

API_URL = "https://quickstats.nass.usda.gov/api/api_GET/"
COMMODITIES = ("CORN", "SOYBEANS", "WHEAT")
CONDITION_RATINGS = (
    "PCT EXCELLENT",
    "PCT GOOD",
    "PCT FAIR",
    "PCT POOR",
    "PCT VERY POOR",
)
ANNUAL_STATS = ("YIELD", "PRODUCTION", "AREA PLANTED", "AREA HARVESTED")


def _clean_value(raw: Any) -> float | None:
    """NASS returns numbers as comma strings plus suppression markers."""
    if raw is None:
        return None
    text = str(raw).strip().replace(",", "")
    if not text or text.startswith("(") or text.upper() in {"NA", "NAN"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _query(params: dict[str, Any], *, key: str, retries: int = 4) -> list[dict[str, Any]]:
    payload = {"key": key, "format": "JSON", **params}
    last: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            response = requests.get(API_URL, params=payload, timeout=90)
            if response.status_code == 401:
                raise SystemExit(
                    "NASS rejected the API key (401). Set NASS_API_KEY to a valid "
                    "Quick Stats key from https://quickstats.nass.usda.gov/api"
                )
            response.raise_for_status()
            body = response.json()
            return body.get("data", []) or []
        except SystemExit:
            raise
        except Exception as exc:  # noqa: BLE001 - retry transport and 5xx errors
            last = exc
            if attempt < retries:
                time.sleep(3.0 * attempt)
    raise RuntimeError(f"NASS query failed: {last}")


def fetch_condition(*, key: str, start_year: int, end_year: int) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for commodity in COMMODITIES:
        for year in range(start_year, end_year + 1):
            records = _query(
                {
                    "commodity_desc": commodity,
                    "statisticcat_desc": "CONDITION",
                    "agg_level_desc": "STATE",
                    "year": year,
                },
                key=key,
            )
            for record in records:
                rating = str(record.get("unit_desc", "")).strip().upper()
                if rating not in CONDITION_RATINGS:
                    continue
                rows.append(
                    {
                        "commodity": commodity.lower(),
                        "state": str(record.get("state_alpha", "")).strip(),
                        "state_name": str(record.get("state_name", "")).strip(),
                        "week_ending": record.get("week_ending") or "",
                        "reference_period": record.get("reference_period_desc", ""),
                        "rating": rating.replace("PCT ", "").title(),
                        "pct": _clean_value(record.get("Value")),
                    }
                )
            print(f"  condition {commodity:<9} {year}: {len(records)} records")
    frame = pd.DataFrame(rows)
    if frame.empty:
        return frame
    frame["week_ending"] = pd.to_datetime(frame["week_ending"], errors="coerce")
    frame = frame.dropna(subset=["week_ending", "pct"])
    return frame.sort_values(["commodity", "state", "week_ending", "rating"]).reset_index(drop=True)


def fetch_annual(*, key: str, start_year: int, end_year: int) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for commodity in COMMODITIES:
        for statistic in ANNUAL_STATS:
            records = _query(
                {
                    "commodity_desc": commodity,
                    "statisticcat_desc": statistic,
                    "agg_level_desc": "STATE",
                    "year__GE": start_year,
                    "year__LE": end_year,
                },
                key=key,
            )
            for record in records:
                rows.append(
                    {
                        "commodity": commodity.lower(),
                        "state": str(record.get("state_alpha", "")).strip(),
                        "state_name": str(record.get("state_name", "")).strip(),
                        "year": int(record.get("year") or 0),
                        "statistic": statistic.lower(),
                        "unit": str(record.get("unit_desc", "")).strip(),
                        "value": _clean_value(record.get("Value")),
                        "reference_period": record.get("reference_period_desc", ""),
                    }
                )
            print(f"  annual    {commodity:<9} {statistic:<14}: {len(records)} records")
    frame = pd.DataFrame(rows)
    if frame.empty:
        return frame
    frame = frame.dropna(subset=["value"])
    frame = frame[frame["state"].str.len() == 2]
    return frame.sort_values(["commodity", "state", "year", "statistic"]).reset_index(drop=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Download USDA NASS state crop statistics")
    parser.add_argument("--key", default=None, help="NASS Quick Stats API key")
    parser.add_argument("--start-year", type=int, default=2021)
    parser.add_argument("--end-year", type=int, default=2026)
    parser.add_argument("--out-dir", default=None)
    args = parser.parse_args(argv)

    key = args.key or os.environ.get("NASS_API_KEY", "").strip()
    if not key:
        raise SystemExit(
            "NASS_API_KEY is required. Get a free key at "
            "https://quickstats.nass.usda.gov/api and export NASS_API_KEY=..."
        )

    out_dir = Path(args.out_dir) if args.out_dir else SHARED_ROOT / "nass"
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"NASS condition, {args.start_year}-{args.end_year}")
    condition = fetch_condition(key=key, start_year=args.start_year, end_year=args.end_year)
    condition_path = out_dir / "nass_condition_weekly.csv"
    condition.to_csv(condition_path, index=False)

    print(f"NASS annual statistics, {args.start_year}-{args.end_year}")
    annual = fetch_annual(key=key, start_year=args.start_year, end_year=args.end_year)
    annual_path = out_dir / "nass_state_annual.csv"
    annual.to_csv(annual_path, index=False)

    pulled_at = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    metadata = {
        "source": "USDA National Agricultural Statistics Service, Quick Stats API",
        "source_url": "https://quickstats.nass.usda.gov/api",
        "key_source": "argument" if args.key else "NASS_API_KEY environment variable",
        "pulled_at": pulled_at,
        "year_window": [args.start_year, args.end_year],
        "condition_ratings": list(CONDITION_RATINGS),
        "annual_statistics": list(ANNUAL_STATS),
        "notes": [
            "State-level only; county estimates are not pulled here.",
            "Values flagged (D) or (Z) by NASS are stored as blank.",
            "Condition ratings are weekly in-season survey percentages.",
        ],
    }
    (out_dir / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    manifest = {
        "condition_csv": str(condition_path),
        "condition_rows": int(len(condition)),
        "condition_states": int(condition["state"].nunique()) if not condition.empty else 0,
        "condition_weeks": int(condition["week_ending"].nunique()) if not condition.empty else 0,
        "annual_csv": str(annual_path),
        "annual_rows": int(len(annual)),
        "pulled_at": pulled_at,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"\ncondition: {len(condition)} rows -> {condition_path}")
    print(f"annual:    {len(annual)} rows -> {annual_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

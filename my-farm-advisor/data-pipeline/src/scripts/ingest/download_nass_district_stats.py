#!/usr/bin/env python3
# ruff: noqa: E402
"""Download USDA NASS agricultural-district and county crop statistics.

Two Quick Stats pulls per commodity and state:

1. ``AGRICULTURAL DISTRICT`` rows for area planted and production. Quick Stats
   only carries the district geography for the Census of Agriculture years, so
   the district table is pinned to 2019 (the last census vintage) and those
   shares weight the panel design.
2. ``COUNTY`` area-planted rows for the current season. Those rows carry
   ``asd_code`` / ``asd_desc``, which is the county-to-district map the sampler
   needs, plus the county weights it uses to pick a representative county per
   district.

Both pulls land in the runtime, never in Git:

    shared/nass/nass_district_annual.csv
    shared/nass/nass_county_annual.csv
    shared/nass/district_metadata.json
    shared/nass/district_manifest.json

Usage:
    export NASS_API_KEY=...
    python scripts/ingest/download_nass_district_stats.py --district-year 2019 --county-year 2025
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
STATES = ("IA", "IL", "IN", "MN", "MO", "NE", "OH", "SD", "WI")
COMMODITIES = {"CORN": "corn", "SOYBEANS": "soybeans"}
STATISTICS = ("AREA PLANTED", "PRODUCTION")


def _clean_value(raw: Any) -> float | None:
    text = str(raw or "").strip().replace(",", "")
    if not text or text.startswith("("):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _get(params: dict[str, Any], *, key: str, retries: int = 4) -> list[dict[str, Any]]:
    last: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            response = requests.get(
                API_URL, params={"key": key, "format": "JSON", **params}, timeout=120
            )
            if response.status_code == 401:
                raise SystemExit("NASS rejected the API key (401).")
            if response.status_code == 400:
                # Quick Stats answers 400 for combinations with no records.
                return []
            response.raise_for_status()
            return response.json().get("data", []) or []
        except SystemExit:
            raise
        except Exception as exc:  # noqa: BLE001 - retry transport/5xx
            last = exc
            if attempt < retries:
                time.sleep(3.0 * attempt)
    raise RuntimeError(f"NASS query failed: {last}")


def district_rows(*, key: str, commodity: str, state: str, year: int) -> pd.DataFrame:
    """Ag-district production and planted acres for one state and commodity."""
    records = []
    for statistic in STATISTICS:
        rows = _get(
            {
                "commodity_desc": commodity,
                "statisticcat_desc": statistic,
                "agg_level_desc": "AGRICULTURAL DISTRICT",
                "state_alpha": state,
            },
            key=key,
        )
        for record in rows:
            if str(record.get("year")) != str(year):
                continue
            if record.get("domain_desc") not in ("TOTAL", ""):
                continue
            if record.get("prodn_practice_desc") not in ("ALL PRODUCTION PRACTICES", ""):
                continue
            value = _clean_value(record.get("Value"))
            if value is None:
                continue
            records.append(
                {
                    "commodity": COMMODITIES[commodity],
                    "state": state,
                    "district_code": str(record.get("asd_code", "")).strip(),
                    "district": str(record.get("asd_desc", "")).strip().upper(),
                    "year": int(record["year"]),
                    "statistic": statistic.lower(),
                    "unit": str(record.get("unit_desc", "")).strip().upper(),
                    "value": value,
                    "reference_period": str(record.get("reference_period_desc", "")).strip().upper(),
                }
            )
    return pd.DataFrame(records)


def county_rows(*, key: str, commodity: str, state: str, year: int) -> pd.DataFrame:
    """County planted acres with the agricultural district each county belongs to."""
    rows = _get(
        {
            "commodity_desc": commodity,
            "statisticcat_desc": "AREA PLANTED",
            "agg_level_desc": "COUNTY",
            "year": year,
            "state_alpha": state,
        },
        key=key,
    )
    records = []
    for record in rows:
        if record.get("domain_desc") not in ("TOTAL", ""):
            continue
        value = _clean_value(record.get("Value"))
        if value is None:
            continue
        county = str(record.get("county_name", "")).strip()
        if not county:
            continue
        records.append(
            {
                "commodity": COMMODITIES[commodity],
                "state": state,
                "county": county,
                "county_code": str(record.get("county_code", "")).strip(),
                "district_code": str(record.get("asd_code", "")).strip(),
                "district": str(record.get("asd_desc", "")).strip().upper(),
                "year": int(record["year"]),
                "statistic": "area planted",
                "unit": str(record.get("unit_desc", "")).strip().upper(),
                "value": value,
            }
        )
    return pd.DataFrame(records)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Download NASS ag-district and county crop stats")
    parser.add_argument("--states", default=",".join(STATES))
    parser.add_argument("--district-year", type=int, default=2019)
    parser.add_argument("--county-year", type=int, default=2025)
    parser.add_argument("--key", default=None, help="NASS Quick Stats key (defaults to NASS_API_KEY)")
    args = parser.parse_args(argv)

    key = (args.key or os.environ.get("NASS_API_KEY", "")).strip()
    if not key:
        raise SystemExit(
            "NASS_API_KEY is required. Get a free key at "
            "https://quickstats.nass.usda.gov/api and export NASS_API_KEY=..."
        )

    states = [s.strip().upper() for s in args.states.split(",") if s.strip()]
    unknown = [s for s in states if s not in STATES]
    if unknown:
        raise SystemExit(f"unsupported states: {unknown}")

    district_frames = []
    county_frames = []
    for commodity in COMMODITIES:
        for state in states:
            dist = district_rows(
                key=key, commodity=commodity, state=state, year=args.district_year
            )
            cty = county_rows(key=key, commodity=commodity, state=state, year=args.county_year)
            district_frames.append(dist)
            county_frames.append(cty)
            print(
                f"  {commodity:8s} {state}: {len(dist):3d} district rows, {len(cty):3d} county rows"
            )

    districts = pd.concat(district_frames, ignore_index=True)
    counties = pd.concat(county_frames, ignore_index=True)
    if districts.empty or counties.empty:
        raise SystemExit("NASS returned no district or county rows; check the key and years")

    out_dir = SHARED_ROOT / "nass"
    out_dir.mkdir(parents=True, exist_ok=True)
    districts.sort_values(["commodity", "state", "district_code", "statistic"]).to_csv(
        out_dir / "nass_district_annual.csv", index=False
    )
    counties.sort_values(["commodity", "state", "district_code", "county"]).to_csv(
        out_dir / "nass_county_annual.csv", index=False
    )

    metadata = {
        "source": "USDA NASS Quick Stats API",
        "endpoint": API_URL,
        "pulled_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "district_year": args.district_year,
        "county_year": args.county_year,
        "states": states,
        "commodities": list(COMMODITIES.values()),
        "district_level": "AGRICULTURAL DISTRICT",
        "county_level": "COUNTY",
        "note": (
            "Quick Stats only publishes the agricultural-district geography for "
            "Census of Agriculture years, so district shares come from the last "
            "census vintage while county district membership and county weights "
            "come from the current season."
        ),
    }
    (out_dir / "district_metadata.json").write_text(
        json.dumps(metadata, indent=2), encoding="utf-8"
    )
    manifest = {
        "district_rows": int(len(districts)),
        "county_rows": int(len(counties)),
        "district_coverage": {
            f"{commodity}:{state}": int(count)
            for (commodity, state), count in districts.groupby(["commodity", "state"])[
                "district"
            ].nunique().items()
        },
        "county_coverage": {
            f"{commodity}:{state}": int(count)
            for (commodity, state), count in counties.groupby(["commodity", "state"])[
                "county"
            ].nunique().items()
        },
    }
    (out_dir / "district_manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    print(
        f"\nWrote {len(districts)} district rows and {len(counties)} county rows to {out_dir}"
    )
    for commodity in ("corn", "soybeans"):
        counts = manifest["district_coverage"]
        print(
            f"  {commodity}: "
            f"{sum(v for k, v in counts.items() if k.startswith(commodity + ':'))} districts"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

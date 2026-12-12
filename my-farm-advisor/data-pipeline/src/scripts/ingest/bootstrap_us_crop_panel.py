#!/usr/bin/env python3
# ruff: noqa: E402
# pyright: reportMissingImports=false, reportAttributeAccessIssue=false, reportArgumentType=false, reportCallIssue=false
"""Bootstrap a stratified US crop-belt field panel (soybeans or corn).

Samples real field polygons from USDA Crop Sequence Boundaries (CSB) across the
main Midwest belt states, so the grower-level dashboard has a national panel
instead of three demo farms. The design is documented and reproducible:

1. State allocation is proportional to NASS planted acres for the crop.
2. Within a state, the top counties for that crop (NASS county area planted)
   form the sampling frame; allocation across those counties is again
   proportional.
3. Candidate fields are CSB polygons labelled for that crop with 40-1000 acres.
4. Fields are drawn with a seeded RNG, so reruns reproduce the same panel.

Two crops share this sampler:

    --crop soybean   grower us-soy-panel    CSB label contains "soybean"
    --crop corn      grower us-corn-panel   CSB label is exactly "Corn"

Corn requires an exact label match so popcorn and sweet corn are not sampled as
field corn. Soybeans keeps the substring match so double-cropped
``Dbl Crop WinWht/Soybeans`` ground still counts.

State allocation prefers the cached NASS annual table written by
``download_nass_stats.py`` (no API call). County allocation uses Quick Stats and
therefore needs ``NASS_API_KEY``; if no key is available the sampler can fall
back to the county frame of an existing panel (``--county-source panel``),
which keeps the county geography paired with that panel.

Outputs a grower with one farm per state:

    growers/<grower>/grower.json
    growers/<grower>/farms/<grower>-<state>/farm.json
    growers/<grower>/farms/<grower>-<state>/boundary/field_boundaries.geojson
    growers/<grower>/farms/<grower>-<state>/manifests/field-inventory.csv
    growers/<grower>/manifests/panel_sample.json

Usage:
    export DATA_PIPELINE_DATA_ROOT=/path/to/runtime
    export NASS_API_KEY=...
    cd "$DATA_PIPELINE_DATA_ROOT/data-pipeline/src"
    python scripts/ingest/bootstrap_us_crop_panel.py --crop soybean --field-count 100
    python scripts/ingest/bootstrap_us_crop_panel.py --crop corn --field-count 100 --run-pipeline
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ingest"))

import geopandas as gpd  # noqa: E402
import pandas as pd  # noqa: E402
import requests  # noqa: E402

from paths import DATA_ROOT, SHARED_ROOT  # noqa: E402

from download_csb_fields import open_source, read_fields_in_bbox  # noqa: E402

NASS_URL = "https://quickstats.nass.usda.gov/api/api_GET/"

STATES: dict[str, str] = {
    "IA": "Iowa",
    "IL": "Illinois",
    "IN": "Indiana",
    "MN": "Minnesota",
    "MO": "Missouri",
    "NE": "Nebraska",
    "OH": "Ohio",
    "SD": "South Dakota",
    "WI": "Wisconsin",
}

STATE_FIPS: dict[str, str] = {
    "IA": "19",
    "IL": "17",
    "IN": "18",
    "MN": "27",
    "MO": "29",
    "NE": "31",
    "OH": "39",
    "SD": "46",
    "WI": "55",
}

ACRES_PER_HA = 2.4710538


@dataclass(frozen=True)
class CropProfile:
    """Everything that differs between the soybean and corn panels."""

    key: str
    label: str
    csb_token: str
    nass_commodity: str
    grower_slug: str
    display_name: str
    county_acres_column: str

    def label_matches(self, label: Any) -> bool:
        text = str(label or "").strip().lower()
        if self.key == "corn":
            # Field corn only: "Popcorn" and "Sweet Corn" are different crops.
            return text == "corn"
        return self.csb_token in text


CROPS: dict[str, CropProfile] = {
    "soybean": CropProfile(
        key="soybean",
        label="Soybean",
        csb_token="soybean",
        nass_commodity="SOYBEANS",
        grower_slug="us-soy-panel",
        display_name="US Soybean Belt Panel",
        county_acres_column="soy_acres",
    ),
    "corn": CropProfile(
        key="corn",
        label="Corn",
        csb_token="corn",
        nass_commodity="CORN",
        grower_slug="us-corn-panel",
        display_name="US Corn Belt Panel",
        county_acres_column="corn_acres",
    ),
}


def _county_key(name: str) -> str:
    text = str(name).strip().lower().replace(" county", "").replace(".", "")
    return " ".join(text.split())


def _largest_remainder(total: int, weights: dict[str, float]) -> dict[str, int]:
    """Allocate ``total`` whole units across keys proportional to weights."""
    clean = {k: max(float(v), 0.0) for k, v in weights.items()}
    weight_sum = sum(clean.values())
    if weight_sum <= 0:
        return {k: 0 for k in clean}
    raw = {k: total * v / weight_sum for k, v in clean.items()}
    base = {k: int(math.floor(v)) for k, v in raw.items()}
    remainder = total - sum(base.values())
    order = sorted(raw, key=lambda k: (raw[k] - base[k], clean[k]), reverse=True)
    for key in order[:remainder]:
        base[key] += 1
    return base


def _nass_key(explicit: str | None) -> str:
    key = (explicit or os.environ.get("NASS_API_KEY", "")).strip()
    if not key:
        raise SystemExit(
            "NASS_API_KEY is required for county sampling. Get a free key at "
            "https://quickstats.nass.usda.gov/api, or pass --county-source panel "
            "to reuse an existing panel's counties."
        )
    return key


def _nass_get(params: dict[str, Any], *, key: str, retries: int = 4) -> list[dict[str, Any]]:
    last: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            response = requests.get(
                NASS_URL, params={"key": key, "format": "JSON", **params}, timeout=90
            )
            if response.status_code == 401:
                raise SystemExit("NASS rejected the API key (401).")
            response.raise_for_status()
            return response.json().get("data", []) or []
        except SystemExit:
            raise
        except Exception as exc:  # noqa: BLE001 - retry transport/5xx
            last = exc
            if attempt < retries:
                time.sleep(3.0 * attempt)
    raise RuntimeError(f"NASS query failed: {last}")


def _clean_number(raw: Any) -> float | None:
    text = str(raw or "").strip().replace(",", "")
    if not text or text.startswith("("):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def state_area_planted_cached(*, commodity: str, year: int) -> dict[str, float]:
    """State planted acres from the cached NASS annual table (no API call).

    The cached table also carries forecast vintages and ``PCT BY SIZE GROUP``
    rows, so the filter pins the unit and the annual reference period before
    taking the maximum per state.
    """
    path = SHARED_ROOT / "nass" / "nass_state_annual.csv"
    if not path.exists():
        return {}
    frame = pd.read_csv(path)
    sel = frame[
        (frame["commodity"].astype(str).str.lower() == commodity.lower())
        & (frame["statistic"] == "area planted")
        & (frame["unit"] == "ACRES")
        & (frame["reference_period"] == "YEAR")
        & (frame["year"] == year)
    ]
    if sel.empty:
        return {}
    return sel.groupby("state")["value"].max().to_dict()


def state_area_planted_api(*, key: str, commodity: str, year: int) -> dict[str, float]:
    records = _nass_get(
        {
            "commodity_desc": commodity,
            "statisticcat_desc": "AREA PLANTED",
            "agg_level_desc": "STATE",
            "year": year,
        },
        key=key,
    )
    best: dict[str, float] = {}
    for record in records:
        state = str(record.get("state_alpha", "")).strip().upper()
        if state not in STATES:
            continue
        value = _clean_number(record.get("Value"))
        if value is None:
            continue
        best[state] = max(best.get(state, 0.0), value)
    return best


def county_area_planted_api(
    *, key: str, commodity: str, state: str, year: int, value_column: str
) -> pd.DataFrame:
    records = _nass_get(
        {
            "commodity_desc": commodity,
            "statisticcat_desc": "AREA PLANTED",
            "agg_level_desc": "COUNTY",
            "year": year,
            "state_alpha": state,
        },
        key=key,
    )
    rows = []
    for record in records:
        value = _clean_number(record.get("Value"))
        if value is None:
            continue
        rows.append(
            {
                "county_name": str(record.get("county_name", "")).strip(),
                "county_key": _county_key(record.get("county_name", "")),
                value_column: value,
                "year": year,
            }
        )
    frame = pd.DataFrame(rows)
    if frame.empty:
        return frame
    return (
        frame.groupby(["county_key", "county_name"], as_index=False)[value_column].max()
        .sort_values(value_column, ascending=False)
        .reset_index(drop=True)
    )


def county_frame_from_panel(
    *, reference_grower: str, state: str, value_column: str
) -> pd.DataFrame:
    """Reuse another panel's county frame when no NASS key is available.

    Weights come from the reference panel's county acreage, so the counties are
    identical across panels and a soy-vs-corn comparison is geographically
    paired rather than two independent draws.
    """
    path = DATA_ROOT / "growers" / reference_grower / "manifests" / "panel_sample.json"
    if not path.exists():
        raise SystemExit(
            f"no reference panel manifest at {path}; pass NASS_API_KEY instead"
        )
    payload = json.loads(path.read_text(encoding="utf-8"))
    design = payload.get("state_design", {}).get(state, {})
    rows = []
    for county in design.get("counties", []):
        name = str(county.get("county", "")).strip()
        if not name:
            continue
        weight = county.get("soy_acres") or county.get("corn_acres") or 1.0
        rows.append(
            {
                "county_name": name,
                "county_key": _county_key(name),
                "county_fips": str(county.get("county_fips", "")).zfill(3),
                value_column: float(weight),
                "year": 0,
            }
        )
    frame = pd.DataFrame(rows)
    if frame.empty:
        raise SystemExit(f"{reference_grower} has no county design for {state}")
    return frame.sort_values(value_column, ascending=False).reset_index(drop=True)


def _cache_path(crop: CropProfile, state: str, county_fips: str) -> Path:
    cache_dir = SHARED_ROOT / "panel_cache"
    current = cache_dir / f"csb_{crop.key}_{state}_{county_fips}.geojson"
    if current.exists():
        return current
    legacy = cache_dir / f"csb_{state}_{county_fips}.geojson"
    # County reads are 162 MB for a panel, so a soybean run reuses the original
    # crop-agnostic cache instead of re-scanning the same parquet row groups.
    if crop.key == "soybean" and legacy.exists():
        return legacy
    return current


def _candidates_for_county(
    *,
    crop: CropProfile,
    state: str,
    county_row: pd.Series,
    bbox: tuple[float, float, float, float],
    min_acres: float,
    max_acres: float,
    refresh: bool,
) -> pd.DataFrame:
    cache_path = _cache_path(crop, state, str(county_row["county_fips"]).zfill(3))
    if cache_path.exists() and not refresh:
        frame = gpd.read_file(cache_path)
    else:
        pf, crs = open_source()
        rows = read_fields_in_bbox(
            pf,
            bbox,
            min_area_ha=min_acres / ACRES_PER_HA,
            crop_contains=crop.csb_token,
        )
        records = []
        for fid, label, county, hectares, polygon in rows:
            if not crop.label_matches(label):
                continue
            acres = hectares * ACRES_PER_HA
            if acres < min_acres or acres > max_acres:
                continue
            records.append(
                {
                    "field_id": f"csb-{fid}",
                    "csb_id": str(fid),
                    "crop": label,
                    "county": county,
                    "area_acres": round(acres, 1),
                    "geometry": polygon,
                }
            )
        frame = gpd.GeoDataFrame(records, geometry="geometry", crs=crs).to_crs("EPSG:4326")
        frame.to_file(cache_path, driver="GeoJSON")
    frame["state"] = state
    frame["county_key"] = county_row["county_key"]
    return frame


def _safe_candidates(**kwargs: Any) -> pd.DataFrame:
    """Cached county read that degrades to an empty frame on a transient error."""
    try:
        return _candidates_for_county(**kwargs)
    except Exception as exc:  # noqa: BLE001 - keep the rest of the sweep alive
        print(f"    {kwargs.get('state')} read failed: {type(exc).__name__}: {exc}")
        return pd.DataFrame()


def main(argv: list[str] | None = None, *, default_crop: str = "soybean") -> int:
    parser = argparse.ArgumentParser(description="Bootstrap a US crop-belt field panel")
    parser.add_argument("--crop", default=default_crop, choices=sorted(CROPS))
    parser.add_argument("--states", default=",".join(STATES))
    parser.add_argument("--field-count", type=int, default=100)
    parser.add_argument("--counties-per-state", type=int, default=5)
    parser.add_argument("--min-acres", type=float, default=40.0)
    parser.add_argument("--max-acres", type=float, default=1000.0)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--grower-slug", default=None, help="Defaults to the crop's panel grower")
    parser.add_argument("--nass-year", type=int, default=2025)
    parser.add_argument("--key", default=None, help="NASS Quick Stats API key")
    parser.add_argument(
        "--county-source",
        choices=["auto", "nass", "panel"],
        default="auto",
        help=(
            "Where county planting weights come from. 'auto' uses NASS when a key is "
            "configured and falls back to --county-reference-grower otherwise."
        ),
    )
    parser.add_argument(
        "--county-reference-grower",
        default="us-soy-panel",
        help="Panel whose county frame is reused when --county-source is panel",
    )
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--refresh", action="store_true", help="Ignore cached county candidates")
    parser.add_argument(
        "--run-pipeline",
        action="store_true",
        help="Run the core farm pipeline for each state farm after writing boundaries",
    )
    parser.add_argument("--force", action="store_true", help="Pass --force to the pipeline")
    args = parser.parse_args(argv)

    crop = CROPS[args.crop]
    grower_slug = args.grower_slug or crop.grower_slug
    states = [s.strip().upper() for s in args.states.split(",") if s.strip()]
    unknown = [s for s in states if s not in STATES]
    if unknown:
        raise SystemExit(f"unsupported states: {unknown}")

    env_key = (args.key or os.environ.get("NASS_API_KEY", "")).strip()
    county_source = args.county_source
    if county_source == "auto":
        county_source = "nass" if env_key else "panel"
    key = _nass_key(args.key) if county_source == "nass" else ""

    counties_path = SHARED_ROOT / "geoadmin" / "l2_counties" / "counties_usa.geojson"
    if not counties_path.exists():
        raise SystemExit(f"county layer missing: {counties_path} (run init_shared_data.py)")
    counties = gpd.read_file(counties_path)

    value_column = crop.county_acres_column
    print(f"State allocation from NASS {args.nass_year} {crop.label.lower()} area planted")
    state_acres = state_area_planted_cached(
        commodity=crop.nass_commodity, year=args.nass_year
    )
    if not state_acres and county_source == "nass":
        state_acres = state_area_planted_api(
            key=key, commodity=crop.nass_commodity, year=args.nass_year
        )
    missing = [s for s in states if s not in state_acres]
    if missing and county_source == "nass":
        print(f"  no cached NASS state record for {missing}; querying {args.nass_year - 1}")
        fallback = state_area_planted_api(
            key=key, commodity=crop.nass_commodity, year=args.nass_year - 1
        )
        for state in missing:
            state_acres[state] = fallback.get(state, 0.0)
    if missing and county_source != "nass":
        raise SystemExit(
            f"cached NASS table has no {crop.label.lower()} state record for {missing}; "
            "run scripts/ingest/download_nass_stats.py or supply NASS_API_KEY"
        )
    allocation = _largest_remainder(args.field_count, {s: state_acres.get(s, 0.0) for s in states})
    print(f"  county source: {county_source}")
    for state in states:
        print(f"  {state}: {state_acres.get(state, 0):>12,.0f} ac -> {allocation[state]:>3} fields")

    # Plan counties per state first, then warm the CSB cache in parallel: each
    # county read is an independent remote parquet scan, so threads overlap the
    # network and decode work.
    plans: dict[str, pd.DataFrame] = {}
    for state in states:
        if allocation[state] <= 0:
            continue
        if county_source == "nass":
            county_frame = county_area_planted_api(
                key=key,
                commodity=crop.nass_commodity,
                state=state,
                year=args.nass_year,
                value_column=value_column,
            )
        else:
            county_frame = county_frame_from_panel(
                reference_grower=args.county_reference_grower,
                state=state,
                value_column=value_column,
            )
        if county_frame.empty:
            print(f"  {state}: no county NASS records, skipping")
            continue
        state_counties = counties[
            counties["state_fips"].astype(str).str.zfill(2) == STATE_FIPS[state]
        ]
        state_counties = state_counties.assign(
            county_key=state_counties["county_name"].map(_county_key)
        )
        merged = county_frame.merge(
            state_counties[["county_key", "county_fips", "county_name", "geometry"]],
            on="county_key",
            how="inner",
            suffixes=("", "_geo"),
        )
        merged = merged.sort_values(value_column, ascending=False).head(args.counties_per_state)
        if merged.empty:
            print(f"  {state}: NASS counties did not match the county layer, skipping")
            continue
        plans[state] = merged

    jobs: list[tuple[str, pd.Series, tuple[float, float, float, float]]] = []
    for state, merged in plans.items():
        for _, row in merged.iterrows():
            bounds = row["geometry"].bounds
            jobs.append(
                (state, row, (float(bounds[1]), float(bounds[0]), float(bounds[3]), float(bounds[2])))
            )
    pending = [
        job
        for job in jobs
        if not _cache_path(
            crop, job[0], str(job[1]["county_fips"]).zfill(3)
        ).exists()
    ]
    if pending:
        print(f"Reading CSB candidates for {len(pending)} counties with {args.workers} workers")

        def _warm(job: tuple[str, pd.Series, tuple[float, float, float, float]]) -> None:
            state, row, bbox = job
            # The hosted parquet is a remote HTTP file; a dropped connection must
            # not kill a 45-county sweep. Retry, and leave the county uncached so
            # a rerun picks it up.
            last: Exception | None = None
            for attempt in range(1, 4):
                try:
                    _candidates_for_county(
                        crop=crop,
                        state=state,
                        county_row=row,
                        bbox=bbox,
                        min_acres=args.min_acres,
                        max_acres=args.max_acres,
                        refresh=False,
                    )
                    return
                except Exception as exc:  # noqa: BLE001 - network/decode retry
                    last = exc
                    print(f"    {state} {row['county_name']} attempt {attempt} failed: {type(exc).__name__}")
                    time.sleep(5.0 * attempt)
            print(f"    {state} {row['county_name']} skipped: {last}")

        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            list(pool.map(_warm, pending))

    selected: list[dict[str, Any]] = []
    design: dict[str, Any] = {}

    for state in states:
        want = allocation[state]
        merged = plans.get(state)
        if want <= 0 or merged is None or merged.empty:
            continue

        county_weights = {str(row["county_key"]): float(row[value_column]) for _, row in merged.iterrows()}
        county_allocation = _largest_remainder(want, county_weights)
        print(
            f"  {state}: {len(merged)} counties "
            + ", ".join(
                f"{row['county_name']}({county_allocation[str(row['county_key'])]})"
                for _, row in merged.iterrows()
            )
        )

        state_fields: list[dict[str, Any]] = []
        for _, row in merged.iterrows():
            take = county_allocation[str(row["county_key"])]
            if take <= 0:
                continue
            bounds = row["geometry"].bounds
            bbox = (float(bounds[1]), float(bounds[0]), float(bounds[3]), float(bounds[2]))
            candidates = _safe_candidates(
                crop=crop,
                state=state,
                county_row=row,
                bbox=bbox,
                min_acres=args.min_acres,
                max_acres=args.max_acres,
                refresh=args.refresh,
            )
            if candidates.empty:
                print(f"    {row['county_name']}: no {crop.label.lower()} candidates in size band")
                continue
            pick = candidates.sample(n=min(take, len(candidates)), random_state=args.seed).copy()
            for _, field in pick.iterrows():
                state_fields.append(
                    {
                        "field_id": field["field_id"],
                        "csb_id": field["csb_id"],
                        "state": state,
                        "county": row["county_name"],
                        "county_fips": str(row["county_fips"]).zfill(3),
                        "area_acres": float(field["area_acres"]),
                        "csb_crop": field["crop"],
                        "geometry": field["geometry"],
                    }
                )
        # Top up a short state from the remaining candidates before moving on.
        if len(state_fields) < want:
            shortfall = want - len(state_fields)
            extra: list[dict[str, Any]] = []
            for _, row in merged.iterrows():
                bounds = row["geometry"].bounds
                bbox = (float(bounds[1]), float(bounds[0]), float(bounds[3]), float(bounds[2]))
                candidates = _safe_candidates(
                    crop=crop,
                    state=state,
                    county_row=row,
                    bbox=bbox,
                    min_acres=args.min_acres,
                    max_acres=args.max_acres,
                    refresh=False,
                )
                used = {f["field_id"] for f in state_fields}
                spare = candidates[~candidates["field_id"].isin(used)]
                if spare.empty:
                    continue
                for _, field in spare.sample(n=min(shortfall - len(extra), len(spare)), random_state=args.seed + 7).iterrows():
                    extra.append(
                        {
                            "field_id": field["field_id"],
                            "csb_id": field["csb_id"],
                            "state": state,
                            "county": row["county_name"],
                            "county_fips": str(row["county_fips"]).zfill(3),
                            "area_acres": float(field["area_acres"]),
                            "csb_crop": field["crop"],
                            "geometry": field["geometry"],
                        }
                    )
                if len(extra) >= shortfall:
                    break
            state_fields.extend(extra)

        selected.extend(state_fields)
        design[state] = {
            "state_acres": float(state_acres.get(state, 0.0)),
            "fields_requested": want,
            "fields_selected": len(state_fields),
            "counties": [
                {
                    "county": row["county_name"],
                    "county_fips": str(row["county_fips"]).zfill(3),
                    value_column: float(row[value_column]),
                    "fields": county_allocation[str(row["county_key"])],
                }
                for _, row in merged.iterrows()
            ],
        }

    if not selected:
        raise SystemExit("No fields selected; check NASS access and county coverage")

    frame = gpd.GeoDataFrame(selected, geometry="geometry", crs="EPSG:4326")
    frame = frame.drop_duplicates(subset=["field_id"]).reset_index(drop=True)

    grower_dir = DATA_ROOT / "growers" / grower_slug
    (grower_dir / "manifests").mkdir(parents=True, exist_ok=True)
    (grower_dir / "grower.json").write_text(
        json.dumps(
            {
                "grower_slug": grower_slug,
                "display_name": crop.display_name,
                "notes": (
                    f"Stratified random panel of USDA CSB {crop.label.lower()} fields across "
                    "the Midwest; sampled by scripts/ingest/bootstrap_us_crop_panel.py"
                ),
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    written = 0
    for state, group in frame.groupby("state"):
        farm_slug = f"{grower_slug}-{state.lower()}"
        farm_dir = grower_dir / "farms" / farm_slug
        (farm_dir / "manifests").mkdir(parents=True, exist_ok=True)
        (farm_dir / "boundary").mkdir(parents=True, exist_ok=True)
        (farm_dir / "farm.json").write_text(
            json.dumps(
                {
                    "grower_slug": grower_slug,
                    "farm_slug": farm_slug,
                    "display_name": f"{STATES[state]} {crop.label} Panel",
                    "state": state,
                    "country": "US",
                    "notes": f"Panel farm generated from USDA CSB {crop.label.lower()} fields",
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        out = group[
            ["field_id", "county", "county_fips", "state", "csb_crop", "area_acres", "csb_id", "geometry"]
        ].rename(columns={"csb_crop": "crop"})
        # Downstream ingest (CDL, soil, weather) keys state coverage off
        # ``state_fips``; without it every farm silently falls back to Iowa.
        out["state_fips"] = STATE_FIPS[state]
        out["source"] = "usda_csb_fiboa"
        out.to_file(farm_dir / "boundary" / "field_boundaries.geojson", driver="GeoJSON")
        pd.DataFrame({"field_id": out["field_id"], "field_slug": out["field_id"]}).to_csv(
            farm_dir / "manifests" / "field-inventory.csv", index=False
        )
        written += len(out)

    county_rule = (
        f"top {args.counties_per_state} NASS {crop.label.lower()} counties (county area planted)"
        if county_source == "nass"
        else f"counties reused from {args.county_reference_grower} (no NASS county key)"
    )
    panel_manifest = {
        "grower_slug": grower_slug,
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "design": {
            "crop": crop.key,
            "states": states,
            "field_count_requested": args.field_count,
            "field_count_written": int(written),
            "counties_per_state": args.counties_per_state,
            "min_acres": args.min_acres,
            "max_acres": args.max_acres,
            "seed": args.seed,
            "nass_year": args.nass_year,
            "county_source": county_source,
            "county_reference_grower": (
                args.county_reference_grower if county_source == "panel" else None
            ),
            "allocation_rule": (
                f"state allocation proportional to NASS {crop.label.lower()} area planted "
                f"(largest remainder); {county_rule}"
            ),
            "field_source": "USDA NASS Crop Sequence Boundaries via FIBOA GeoParquet",
            "crop_filter": (
                "CSB crop label is exactly 'Corn'"
                if crop.key == "corn"
                else "CSB crop label contains 'soybean'"
            ),
        },
        "state_design": design,
        "fields": frame.drop(columns=["geometry"]).to_dict(orient="records"),
    }
    (grower_dir / "manifests" / "panel_sample.json").write_text(
        json.dumps(panel_manifest, indent=2, default=str), encoding="utf-8"
    )
    print(f"\n{written} fields written across {frame['state'].nunique()} state farms")

    if args.run_pipeline:
        import subprocess

        for state in sorted(frame["state"].unique()):
            farm_slug = f"{grower_slug}-{state.lower()}"
            cmd = [
                sys.executable,
                str(Path(__file__).resolve().parents[1] / "run_farm_pipeline.py"),
                "--grower-slug",
                grower_slug,
                "--farm-slug",
                farm_slug,
                "--farm-name",
                f"{STATES[state]} {crop.label} Panel",
                "--core-only",
                "--skip-dem-terrain",
                "--cdl-latest-year",
                str(args.nass_year),
                "--cdl-window-years",
                "5",
            ]
            if args.force:
                cmd.append("--force")
            print(f"\nRunning pipeline for {farm_slug}")
            subprocess.run(cmd, cwd=str(DATA_ROOT), check=True)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
# ruff: noqa: E402
# pyright: reportMissingImports=false, reportAttributeAccessIssue=false, reportArgumentType=false, reportCallIssue=false
"""Bootstrap a district-stratified US crop-belt field panel (soybeans or corn).

Samples real field polygons from USDA Crop Sequence Boundaries (CSB) across the
main Midwest belt states, so the grower-level dashboard has a national panel
instead of three demo farms. The design is documented and reproducible:

1. The frame is the NASS agricultural-statistics district geography (the "ag
   districts" NASS publishes), not a handful of counties per state.
2. Every district in the nine states gets at least one field, so no part of the
   belt is structurally missing from the panel.
3. The remaining fields are allocated across districts proportional to NASS
   district crop production, so high-output districts get more fields.
4. Within a district, the county with the most planted acres of the crop is the
   candidate source, and fields are drawn with a seeded RNG.

Two crops share this sampler:

    --crop soybean   grower us-soy-panel    CSB label contains "soybean"
    --crop corn      grower us-corn-panel   CSB label is exactly "Corn"

Corn requires an exact label match so popcorn and sweet corn are not sampled as
field corn. Soybeans keeps the substring match so double-cropped
``Dbl Crop WinWht/Soybeans`` ground still counts.

District weights and the county-to-district map come from the cached tables
written by ``download_nass_district_stats.py`` (no API call at sample time).
Quick Stats only publishes ag-district rows for Census of Agriculture years, so
the production shares are the 2019 census vintage while district membership is
the current season's county rows.

Outputs a grower with one farm per state:

    growers/<grower>/grower.json
    growers/<grower>/farms/<grower>-<state>/farm.json
    growers/<grower>/farms/<grower>-<state>/boundary/field_boundaries.geojson
    growers/<grower>/farms/<grower>-<state>/manifests/field-inventory.csv
    growers/<grower>/manifests/panel_sample.json

Usage:
    export DATA_PIPELINE_DATA_ROOT=/path/to/runtime
    export NASS_API_KEY=...            # only for the NASS download step
    cd "$DATA_PIPELINE_DATA_ROOT/data-pipeline/src"
    python scripts/ingest/download_nass_district_stats.py
    python scripts/ingest/bootstrap_us_crop_panel.py --crop corn --field-count 180
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import re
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

from paths import DATA_ROOT, SHARED_ROOT  # noqa: E402

from download_csb_fields import open_source, read_fields_in_bbox  # noqa: E402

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

# NASS folds counties that are not part of a numbered district into one bucket.
RESIDUAL_DISTRICT = "OTHERDISTRICTSALLCOUNTIES"


@dataclass(frozen=True)
class CropProfile:
    """Everything that differs between the soybean and corn panels."""

    key: str
    label: str
    csb_token: str
    nass_commodity: str
    grower_slug: str
    display_name: str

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
    ),
    "corn": CropProfile(
        key="corn",
        label="Corn",
        csb_token="corn",
        nass_commodity="CORN",
        grower_slug="us-corn-panel",
        display_name="US Corn Belt Panel",
    ),
}


def _county_key(name: Any) -> str:
    text = str(name).strip().lower().replace(" county", "").replace(".", "")
    return " ".join(text.split())


def _district_key(name: Any) -> str:
    return re.sub(r"[^A-Z]", "", str(name).upper())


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


def _largest_remainder_with_floor(
    total: int, weights: dict[str, float], floor: int
) -> dict[str, int]:
    """Proportional allocation where every key gets at least ``floor`` units."""
    if not weights:
        return {}
    if floor * len(weights) > total:
        raise SystemExit(
            f"cannot give {floor} field(s) to each of {len(weights)} units out of {total}"
        )
    remaining = total - floor * len(weights)
    extra = _largest_remainder(remaining, weights) if remaining else {}
    return {key: floor + int(extra.get(key, 0)) for key in weights}


def _load_district_table(year: int) -> pd.DataFrame:
    path = SHARED_ROOT / "nass" / "nass_district_annual.csv"
    if not path.exists():
        raise SystemExit(
            f"missing {path}; run scripts/ingest/download_nass_district_stats.py first"
        )
    frame = pd.read_csv(path)
    frame = frame[frame["year"] == year].copy()
    # Corn production is reported in bushels and in tons (silage); the design
    # weights on grain bushels only.
    frame = frame[~((frame["unit"] == "TONS"))]
    frame["district_key"] = frame["district"].map(_district_key)
    return frame


def _load_county_table(year: int) -> pd.DataFrame:
    path = SHARED_ROOT / "nass" / "nass_county_annual.csv"
    if not path.exists():
        raise SystemExit(
            f"missing {path}; run scripts/ingest/download_nass_district_stats.py first"
        )
    frame = pd.read_csv(path)
    frame = frame[frame["year"] == year].copy()
    frame = frame[frame["district"].astype(str).str.strip().ne("")]
    frame["district_key"] = frame["district"].map(_district_key)
    frame["county_key"] = frame["county"].map(_county_key)
    return frame


def _district_weights(
    *, counties: pd.DataFrame, districts: pd.DataFrame
) -> tuple[pd.DataFrame, dict[str, float]]:
    """Per-district production weight in bushels, with a documented fallback.

    Census-vintage districts and the current district map do not always agree on
    names. Districts that exist in the current county map but not in the census
    district table take a share of NASS's "other districts" residual (or, when
    there is no residual, area times the state's census yield).
    """
    production = (
        districts[districts["statistic"] == "production"]
        .groupby("district_key")["value"]
        .max()
    )
    planted = (
        districts[districts["statistic"] == "area planted"]
        .groupby("district_key")["value"]
        .max()
    )
    state_production = float(production.sum())
    state_planted = float(planted.sum())
    state_yield = state_production / state_planted if state_planted > 0 else 0.0
    residual = float(production.get(RESIDUAL_DISTRICT, 0.0))

    grouped = (
        counties.groupby("district_key", as_index=False)
        .agg(
            district=("district", "first"),
            county_area=("value", "sum"),
            counties=("county", "nunique"),
        )
        .sort_values("county_area", ascending=False)
        .reset_index(drop=True)
    )

    weights: dict[str, float] = {}
    missing = [
        key
        for key in grouped["district_key"]
        if key == RESIDUAL_DISTRICT
        or key not in production.index
        or float(production.get(key, 0.0)) <= 0
    ]
    for key in grouped["district_key"]:
        if key in missing:
            continue
        weights[key] = float(production[key])

    if missing:
        area = grouped.set_index("district_key")["county_area"]
        missing_area = float(area.reindex(missing).fillna(0.0).sum())
        for key in missing:
            share = float(area.get(key, 0.0)) / missing_area if missing_area > 0 else 0.0
            if residual > 0:
                weights[key] = residual * share
            elif state_yield > 0:
                weights[key] = float(area.get(key, 0.0)) * state_yield
            else:
                weights[key] = 1.0

    # Zero or missing weights would drop a district from the allocation; the
    # floor still guarantees a field, but a tiny positive weight keeps the tail
    # seeded by real area rather than by an arbitrary constant.
    if any(value <= 0 for value in weights.values()):
        area = grouped.set_index("district_key")["county_area"]
        for key, value in list(weights.items()):
            if value <= 0:
                weights[key] = float(area.get(key, 0.0)) or 1.0

    grouped["production_weight"] = grouped["district_key"].map(weights).astype(float)
    grouped["weight_basis"] = [
        "census district production"
        if key not in missing
        else "other-district residual share"
        for key in grouped["district_key"]
    ]
    return grouped, weights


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


def _county_frame(
    *, counties: pd.DataFrame, geoadmin: gpd.GeoDataFrame, state: str
) -> pd.DataFrame:
    """County rows for a state, joined to the geoadmin layer for fips and bbox."""
    state_counties = geoadmin[
        geoadmin["state_fips"].astype(str).str.zfill(2) == STATE_FIPS[state]
    ].copy()
    state_counties["county_key"] = state_counties["county_name"].map(_county_key)
    merged = counties.merge(
        state_counties[["county_key", "county_fips", "county_name", "geometry"]],
        on="county_key",
        how="inner",
        suffixes=("", "_geo"),
    )
    return (
        merged.drop_duplicates(subset=["county_key"])
        .sort_values("value", ascending=False)
        .reset_index(drop=True)
    )


def _sample_state(
    *,
    crop: CropProfile,
    args: argparse.Namespace,
    state: str,
    allocation: dict[str, int],
    districts: pd.DataFrame,
    counties: pd.DataFrame,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Draw the fields each district in a state was allocated."""
    districts = districts.assign(
        fields=districts["district_key"].map(lambda key: int(allocation.get(key, 0)))
    )
    want = int(districts["fields"].sum())

    print(
        f"  {state}: {len(districts)} districts, {want} fields "
        + ", ".join(
            f"{row['district']}({int(row['fields'])})"
            for _, row in districts.sort_values("production_weight", ascending=False).iterrows()
        )
    )

    selected: list[dict[str, Any]] = []
    design: list[dict[str, Any]] = []
    for index, district in districts.iterrows():
        take = int(district["fields"])
        if take <= 0:
            continue
        district_key = district["district_key"]
        pool = counties[counties["district_key"] == district_key]
        if pool.empty:
            print(f"    {district['district']}: no matched county, skipping")
            continue

        picked: list[dict[str, Any]] = []
        used: set[str] = set()
        county_used = ""
        county_fips = ""
        for _, county in pool.iterrows():
            if len(picked) >= take:
                break
            bounds = county["geometry"].bounds
            bbox = (
                float(bounds[1]),
                float(bounds[0]),
                float(bounds[3]),
                float(bounds[2]),
            )
            candidates = _safe_candidates(
                crop=crop,
                state=state,
                county_row=county,
                bbox=bbox,
                min_acres=args.min_acres,
                max_acres=args.max_acres,
                refresh=args.refresh,
            )
            if candidates.empty:
                continue
            # A county bbox overlaps its neighbours; keep the fields that CSB
            # actually labels as this county, so a district never borrows fields
            # from the next district.
            own = candidates[
                candidates["county"].map(_county_key) == county["county_key"]
            ]
            if own.empty:
                own = candidates
            own = own[~own["field_id"].isin(used)]
            if own.empty:
                continue
            need = take - len(picked)
            draw = own.sample(
                n=min(need, len(own)),
                random_state=args.seed + int(index),
            )
            used.update(draw["field_id"])
            if not county_used:
                county_used = str(county["county_name"])
                county_fips = str(county["county_fips"]).zfill(3)
            for _, field in draw.iterrows():
                picked.append(
                    {
                        "field_id": field["field_id"],
                        "csb_id": field["csb_id"],
                        "state": state,
                        "county": str(county["county_name"]),
                        "county_fips": str(county["county_fips"]).zfill(3),
                        "district": str(district["district"]),
                        "district_production_bu": float(district["production_weight"]),
                        "area_acres": float(field["area_acres"]),
                        "csb_crop": field["crop"],
                        "geometry": field["geometry"],
                    }
                )

        if len(picked) < take:
            print(
                f"    {district['district']}: wanted {take}, found {len(picked)} "
                "(county candidates exhausted)"
            )
        selected.extend(picked)
        design.append(
            {
                "district": str(district["district"]),
                "district_key": district_key,
                "production_bu": float(district["production_weight"]),
                "weight_basis": str(district["weight_basis"]),
                "counties_in_district": int(district["counties"]),
                "county_source": county_used,
                "county_fips": county_fips,
                "fields_requested": take,
                "fields_selected": len(picked),
            }
        )

    return selected, design


def main(argv: list[str] | None = None, *, default_crop: str = "soybean") -> int:
    parser = argparse.ArgumentParser(description="Bootstrap a district-stratified crop panel")
    parser.add_argument("--crop", default=default_crop, choices=sorted(CROPS))
    parser.add_argument("--states", default=",".join(STATES))
    parser.add_argument("--field-count", type=int, default=180)
    parser.add_argument("--min-acres", type=float, default=40.0)
    parser.add_argument("--max-acres", type=float, default=1000.0)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--grower-slug", default=None, help="Defaults to the crop's panel grower")
    parser.add_argument("--district-year", type=int, default=2019)
    parser.add_argument("--county-year", type=int, default=2025)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--refresh", action="store_true", help="Ignore cached county candidates")
    parser.add_argument(
        "--plan-only",
        action="store_true",
        help="Print the district allocation and exit before reading any CSB data",
    )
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

    counties_path = SHARED_ROOT / "geoadmin" / "l2_counties" / "counties_usa.geojson"
    if not counties_path.exists():
        raise SystemExit(f"county layer missing: {counties_path} (run init_shared_data.py)")
    geoadmin = gpd.read_file(counties_path)

    district_table = _load_district_table(args.district_year)
    county_table = _load_county_table(args.county_year)
    # The cached NASS tables key the commodity by its lowercase Quick Stats name
    # ("corn", "soybeans"), which is not always the same as this crop's key.
    nass_key = crop.nass_commodity.lower()
    district_table = district_table[district_table["commodity"] == nass_key]
    county_table = county_table[county_table["commodity"] == nass_key]

    # Plan every state's districts first: weights, field allocation, and the
    # county each district draws from.
    plans: dict[str, dict[str, Any]] = {}
    planned_jobs: list[tuple[str, pd.Series, tuple[float, float, float, float]]] = []
    for state in states:
        district_rows = district_table[district_table["state"] == state]
        county_rows = county_table[county_table["state"] == state]
        if district_rows.empty or county_rows.empty:
            print(f"  {state}: no NASS district or county rows, skipping")
            continue
        merged_counties = _county_frame(
            counties=county_rows, geoadmin=geoadmin, state=state
        )
        if merged_counties.empty:
            print(f"  {state}: district counties did not match the county layer, skipping")
            continue
        districts, weights = _district_weights(
            counties=merged_counties, districts=district_rows
        )
        plans[state] = {
            "districts": districts,
            "weights": weights,
            "counties": merged_counties,
        }
        # Warm the cache for the county each district is most likely to use.
        for _, district in districts.iterrows():
            pool = merged_counties[merged_counties["district_key"] == district["district_key"]]
            if pool.empty:
                continue
            county = pool.iloc[0]
            bounds = county["geometry"].bounds
            planned_jobs.append(
                (
                    state,
                    county,
                    (float(bounds[1]), float(bounds[0]), float(bounds[3]), float(bounds[2])),
                )
            )

    if not plans:
        raise SystemExit("no state had both district weights and matched counties")

    # One global allocation over every district: a floor of one field per
    # district, then the rest proportional to district production. Doing this at
    # the district level (instead of allocating states first) is what actually
    # guarantees the floor, since production is not evenly spread inside a state.
    district_weights = {
        (state, key): float(weight)
        for state, plan in plans.items()
        for key, weight in plan["weights"].items()
    }
    district_allocation = _largest_remainder_with_floor(
        args.field_count, district_weights, floor=1
    )
    state_allocation: dict[str, dict[str, int]] = {
        state: {key: district_allocation[(state, key)] for key in plan["weights"]}
        for state, plan in plans.items()
    }

    print(
        f"District design: {len(district_weights)} districts across {len(plans)} states, "
        f"{args.field_count} fields (floor 1 per district, remainder by production)"
    )
    for state, plan in plans.items():
        allocation = state_allocation[state]
        print(
            f"  {state}: {plan['districts']['production_weight'].sum():>13,.0f} bu -> "
            f"{sum(allocation.values()):>3} fields across {len(allocation)} districts"
        )

    pending = [
        job
        for job in planned_jobs
        if not _cache_path(crop, job[0], str(job[1]["county_fips"]).zfill(3)).exists()
    ]

    if args.plan_only:
        for state, plan in plans.items():
            allocation = state_allocation[state]
            print(f"  {state}:")
            for _, district in plan["districts"].sort_values(
                "production_weight", ascending=False
            ).iterrows():
                print(
                    f"    {district['district']:<22} "
                    f"{district['production_weight']:>13,.0f} bu "
                    f"-> {allocation[district['district_key']]:>2} fields "
                    f"({district['counties']} counties, {district['weight_basis']})"
                )
        print(
            f"  {len(pending)} of {len(planned_jobs)} district counties are not cached yet"
        )
        return 0

    if pending:
        print(f"Reading CSB candidates for {len(pending)} counties with {args.workers} workers")

        def _warm(job: tuple[str, pd.Series, tuple[float, float, float, float]]) -> None:
            state, row, bbox = job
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
                    print(
                        f"    {state} {row['county_name']} attempt {attempt} failed: "
                        f"{type(exc).__name__}"
                    )
                    time.sleep(5.0 * attempt)
            print(f"    {state} {row['county_name']} skipped: {last}")

        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            list(pool.map(_warm, pending))

    selected: list[dict[str, Any]] = []
    design: dict[str, Any] = {}
    for state, plan in plans.items():
        allocation = state_allocation[state]
        if sum(allocation.values()) <= 0:
            continue
        state_fields, state_design = _sample_state(
            crop=crop,
            args=args,
            state=state,
            allocation=allocation,
            districts=plan["districts"],
            counties=plan["counties"],
        )
        selected.extend(state_fields)
        design[state] = {
            "districts": state_design,
            "fields_requested": int(sum(allocation.values())),
            "fields_selected": len(state_fields),
            "district_production_bu": float(plan["districts"]["production_weight"].sum()),
        }

    if not selected:
        raise SystemExit("No fields selected; check district and county coverage")

    frame = gpd.GeoDataFrame(selected, geometry="geometry", crs="EPSG:4326")
    frame = frame.drop_duplicates(subset=["field_id"]).reset_index(drop=True)
    written = len(frame)
    if written != args.field_count:
        print(
            f"  warning: wrote {written} of {args.field_count} requested fields "
            "(some district county frames were short)"
        )

    # The floor is the whole point of the design: fail loudly if any district in
    # the frame ends up with no field.
    for state, payload in design.items():
        missing = [
            d["district"] for d in payload["districts"] if d["fields_selected"] == 0
        ]
        if missing:
            raise SystemExit(f"{state} districts without a field: {missing}")

    grower_dir = DATA_ROOT / "growers" / grower_slug
    (grower_dir / "manifests").mkdir(parents=True, exist_ok=True)
    (grower_dir / "grower.json").write_text(
        json.dumps(
            {
                "grower_slug": grower_slug,
                "display_name": crop.display_name,
                "notes": (
                    f"District-stratified random panel of USDA CSB {crop.label.lower()} fields "
                    "across the Midwest; sampled by scripts/ingest/bootstrap_us_crop_panel.py"
                ),
            },
            indent=2,
        ),
        encoding="utf-8",
    )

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
            [
                "field_id",
                "county",
                "county_fips",
                "district",
                "state",
                "csb_crop",
                "area_acres",
                "csb_id",
                "geometry",
            ]
        ].rename(columns={"csb_crop": "crop"})
        # Downstream ingest (CDL, soil, weather) keys state coverage off
        # ``state_fips``; without it every farm silently falls back to Iowa.
        out["state_fips"] = STATE_FIPS[state]
        out["source"] = "usda_csb_fiboa"
        out.to_file(farm_dir / "boundary" / "field_boundaries.geojson", driver="GeoJSON")
        pd.DataFrame({"field_id": out["field_id"], "field_slug": out["field_id"]}).to_csv(
            farm_dir / "manifests" / "field-inventory.csv", index=False
        )

    panel_manifest = {
        "grower_slug": grower_slug,
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "design": {
            "crop": crop.key,
            "states": states,
            "field_count_requested": args.field_count,
            "field_count_written": int(written),
            "min_acres": args.min_acres,
            "max_acres": args.max_acres,
            "seed": args.seed,
            "district_year": args.district_year,
            "county_year": args.county_year,
            "allocation_rule": (
                "one field minimum per NASS agricultural district, then remaining fields "
                "proportional to district production (largest remainder)"
            ),
            "weights": "NASS district production (bushels), census vintage",
            "county_rule": (
                "within a district, the county with the most planted acres of the crop "
                "supplies candidates; fall back to the next county if it is short"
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
                str(args.county_year),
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

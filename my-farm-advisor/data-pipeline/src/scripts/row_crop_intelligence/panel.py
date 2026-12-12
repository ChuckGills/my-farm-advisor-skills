#!/usr/bin/env python3
"""Build the field-season panel: Sentinel NDVI, weather, and per-field norms.

One row per field-year with crop, acreage, NDVI shape metrics, weather metrics,
and each field's own five-year normal so anomalies are comparable across a
district-stratified panel. NDVI comes from the same cloud-screened Sentinel-2 scene reader
Assignment 3 uses, so the two products cannot drift apart.

Every field-year is cached as JSON (metrics + scene series + daily weather), so
adding fields or rebuilding tables does not re-mask 4,500 rasters.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from eda.assignment3.common import (
    FieldRef,
    cdl_crop_for_year,
    discover_fields,
    load_boundary,
    season_bounds,
)
from eda.assignment3.ndvi import season_scenes
from eda.assignment3.weather import load_daily

from .common import TABLE_DIR, YEARS, ensure_dirs, farm_metadata, read_table, write_table

CACHE_DIR = TABLE_DIR / "cache"


def _longest_dry_run(daily: pd.DataFrame) -> int:
    best = 0
    current = 0
    for is_dry in daily["dry_day"].tolist():
        if is_dry:
            current += 1
            best = max(best, current)
        else:
            current = 0
    return int(best)


def _ndvi_metrics(scenes: pd.DataFrame, year: int) -> dict[str, Any]:
    start, _end = season_bounds(year)
    if scenes.empty:
        return {
            "n_scenes": 0,
            "ndvi_peak": np.nan,
            "ndvi_peak_window": np.nan,
            "ndvi_mean": np.nan,
            "ndvi_integral_days": np.nan,
            "ndvi_last": np.nan,
            "ndvi_largest_dip": np.nan,
            "days_to_peak": np.nan,
            "first_scene": None,
            "last_scene": None,
        }
    ordered = scenes.sort_values("date")
    values = ordered["ndvi"].to_numpy(dtype=float)
    doy = (ordered["date"] - start).dt.days.to_numpy(dtype=float)
    peak_index = int(np.nanargmax(values))
    diffs = np.diff(values)
    top = np.sort(values[np.isfinite(values)])[-3:]
    return {
        "n_scenes": int(len(ordered)),
        "ndvi_peak": float(np.nanmax(values)),
        "ndvi_peak_window": float(np.nanmean(top)) if top.size else np.nan,
        "ndvi_mean": float(np.nanmean(values)),
        "ndvi_integral_days": float(np.trapezoid(values, doy) / max(doy[-1] - doy[0], 1.0)),
        "ndvi_last": float(values[-1]),
        "ndvi_largest_dip": float(np.nanmin(diffs)) if diffs.size else np.nan,
        "days_to_peak": float(doy[peak_index]),
        "first_scene": str(ordered["date"].iloc[0].date()),
        "last_scene": str(ordered["date"].iloc[-1].date()),
    }


def _weather_metrics(daily: pd.DataFrame) -> dict[str, Any]:
    return {
        "rain_mm": float(daily["precip_mm"].sum()),
        "rain_days": int((daily["precip_mm"] >= 1.0).sum()),
        "gdd_total": float(daily["cum_gdd"].iloc[-1]),
        "hot_days": int(daily["hot_day"].sum()),
        "frost_days": int(daily["frost_day"].sum()),
        "heavy_rain_days": int(daily["heavy_rain"].sum()),
        "longest_dry_spell": _longest_dry_run(daily),
        "mean_tmax_c": float(daily["T2M_MAX"].mean()),
        "season_days": int(len(daily)),
    }


def _compute_field_year(ref: FieldRef, year: int) -> dict[str, Any]:
    boundary = load_boundary(ref)
    scenes, _all_scenes = season_scenes(ref, year, boundary)
    daily = load_daily(ref, year)
    crop, crop_share = cdl_crop_for_year(ref, year)
    farm_meta = farm_metadata(ref.grower_slug, ref.farm_slug)

    # Both gaps are transient while the farm pipeline is still writing; raise so
    # the caller skips without caching and a later rebuild picks the field up.
    if daily.empty:
        raise SystemExit(f"no weather rows for {year}")
    if scenes.empty:
        raise SystemExit(f"no usable Sentinel scenes for {year}")

    metrics: dict[str, Any] = {
        "grower": ref.grower_slug,
        "farm": ref.farm_slug,
        "field_id": ref.field_id,
        "state": farm_meta.get("state", ""),
        "farm_name": farm_meta.get("display_name", ref.farm_slug),
        "year": year,
        "crop": crop,
        "crop_share": crop_share,
        "acres": ref.acres,
    }
    metrics.update(_ndvi_metrics(scenes, year))
    metrics.update(_weather_metrics(daily))

    scene_rows = [
        {"field_id": ref.field_id, "year": year, "date": str(row.date.date()), "ndvi": float(row.ndvi)}
        for row in scenes.sort_values("date").itertuples(index=False)
    ]
    weather_rows = [
        {
            "field_id": ref.field_id,
            "year": year,
            "state": farm_meta.get("state", ""),
            "date": str(row.date.date()),
            "precip_mm": float(row.precip_mm),
            "gdd": float(row.gdd),
            "cum_gdd": float(row.cum_gdd),
            "tmax_c": float(row.T2M_MAX),
        }
        for row in daily.itertuples(index=False)
    ]
    return {"metrics": metrics, "scenes": scene_rows, "weather": weather_rows}


def _cache_path(field_id: str, year: int) -> Path:
    return CACHE_DIR / f"{field_id}_{year}.json"


def _load_or_compute(ref: FieldRef, year: int, *, force: bool) -> dict[str, Any] | None:
    path = _cache_path(ref.field_id, year)
    payload: dict[str, Any] | None = None
    if path.exists() and not force:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            payload = None
    if payload is not None:
        return payload
    try:
        payload = _compute_field_year(ref, year)
    except SystemExit as exc:
        print(f"  skip {ref.field_id} {year}: {exc}")
        return None
    except Exception as exc:  # noqa: BLE001 - one bad field must not kill the panel
        print(f"  skip {ref.field_id} {year}: {type(exc).__name__}: {exc}")
        return None
    path.write_text(json.dumps(payload, default=str), encoding="utf-8")
    return payload


def build(
    *, years: tuple[int, ...] = YEARS, force: bool = False, workers: int = 4
) -> pd.DataFrame:
    ensure_dirs()
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    fields = discover_fields()
    if not fields:
        raise SystemExit("No fields with boundaries + Sentinel + weather found in the runtime")

    tasks = [(ref, year) for ref in fields for year in years]
    total = len(tasks)
    print(f"Panel build: {len(fields)} fields x {len(years)} years ({total} field-years)")

    payloads: list[dict[str, Any]] = []
    computed = 0
    # Each field-year opens its own rasters and CSVs, so threads overlap the
    # scene I/O without sharing mutable state.
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {
            pool.submit(_load_or_compute, ref, year, force=force): (ref, year)
            for ref, year in tasks
        }
        for future in as_completed(futures):
            payload = future.result()
            if payload is None:
                continue
            payloads.append(payload)
            computed += 1
            if computed % 25 == 0:
                print(f"  {computed}/{total} field-years ready")

    metrics: list[dict[str, Any]] = []
    scenes: list[dict[str, Any]] = []
    weather: list[dict[str, Any]] = []
    for payload in payloads:
        metrics.append(payload["metrics"])
        scenes.extend(payload.get("scenes", []))
        weather.extend(payload.get("weather", []))

    frame = pd.DataFrame(metrics)
    if frame.empty:
        raise SystemExit("Panel is empty; run the farm pipeline for the sampled fields first")

    frame["year"] = frame["year"].astype(int)
    frame = frame.sort_values(["state", "field_id", "year"]).reset_index(drop=True)
    frame = _add_norms(frame)
    write_table(frame, "field_season_metrics.csv")
    write_table(_profile(frame), "field_profile.csv")
    write_table(pd.DataFrame(scenes), "ndvi_scene_series.csv")
    write_table(_weather_series(pd.DataFrame(weather)), "weather_daily_panel.csv")
    print(f"Panel rows: {len(frame)} field-years, {frame['field_id'].nunique()} fields")
    return frame


def _add_norms(frame: pd.DataFrame) -> pd.DataFrame:
    """Each field's own multi-year normal, then anomaly and z columns."""
    grouped = frame.groupby("field_id")
    for column in ("ndvi_mean", "rain_mm", "gdd_total"):
        frame[f"{column}_norm"] = grouped[column].transform("mean")
        spread = grouped[column].transform("std").replace(0.0, np.nan)
        frame[f"{column}_z"] = (frame[column] - frame[f"{column}_norm"]) / spread
        frame[f"{column}_pct_of_norm"] = 100.0 * frame[column] / frame[f"{column}_norm"]

    # Relative vigor: percentile inside the same crop-year cohort, so a corn
    # field is never ranked against soybeans.
    frame["vigor_percentile"] = (
        frame.groupby(["crop", "year"])["ndvi_mean"].rank(pct=True) * 100.0
    )
    return frame


def _weather_series(weather: pd.DataFrame) -> pd.DataFrame:
    """State-year daily weather, averaged across the panel fields in that state."""
    if weather.empty:
        return weather
    weather["date"] = pd.to_datetime(weather["date"])
    grouped = (
        weather.groupby(["state", "year", "date"], as_index=False)
        .agg(
            precip_mm=("precip_mm", "mean"),
            gdd=("gdd", "mean"),
            cum_gdd=("cum_gdd", "mean"),
            tmax_c=("tmax_c", "mean"),
            fields=("field_id", "nunique"),
        )
        .sort_values(["state", "year", "date"])
    )
    return grouped


def _profile(frame: pd.DataFrame) -> pd.DataFrame:
    latest_year = int(frame["year"].max())
    latest = frame[frame["year"] == latest_year].copy()
    counts = frame.groupby("field_id").agg(
        years_observed=("year", "nunique"),
        mean_ndvi_5y=("ndvi_mean", "mean"),
        mean_rain_5y=("rain_mm", "mean"),
        mean_gdd_5y=("gdd_total", "mean"),
    )
    profile = latest.merge(counts, left_on="field_id", right_index=True, how="left")
    return profile[
        [
            "grower",
            "farm",
            "field_id",
            "state",
            "crop",
            "acres",
            "year",
            "ndvi_mean",
            "ndvi_peak",
            "ndvi_peak_window",
            "rain_mm",
            "gdd_total",
            "hot_days",
            "longest_dry_spell",
            "vigor_percentile",
            "years_observed",
            "mean_ndvi_5y",
            "mean_rain_5y",
            "mean_gdd_5y",
        ]
    ].sort_values(["state", "ndvi_mean"], ascending=[True, False])

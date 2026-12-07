#!/usr/bin/env python3
"""Daily and seasonal weather metrics for a field-season.

Input is the field's ``daily_weather.csv`` (NASA POWER). Everything here is
derived arithmetically from those columns: no reanalysis, no interpolation.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from .common import (
    DRY_DAY_MM,
    DRY_SPELL_DAYS,
    FROST_C,
    HEAVY_RAIN_MM,
    HOT_DAY_C,
    FieldRef,
    growing_degree_days,
    season_bounds,
)

REQUIRED_COLUMNS = ["date", "T2M", "T2M_MAX", "T2M_MIN", "PRECTOTCORR"]


def load_daily(ref: FieldRef, year: int) -> pd.DataFrame:
    frame = pd.read_csv(ref.weather_path)
    missing = [column for column in REQUIRED_COLUMNS if column not in frame.columns]
    if missing:
        raise SystemExit(f"{ref.weather_path} is missing columns: {missing}")
    frame["date"] = pd.to_datetime(frame["date"])
    start, end = season_bounds(year)
    frame = frame[(frame["date"] >= start) & (frame["date"] <= end)].copy()
    if frame.empty:
        raise SystemExit(f"No weather rows between {start.date()} and {end.date()}")
    frame = frame.sort_values("date").reset_index(drop=True)

    for column in ("T2M", "T2M_MAX", "T2M_MIN", "PRECTOTCORR"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce").astype(float)

    frame["precip_mm"] = frame["PRECTOTCORR"].clip(lower=0.0)
    frame["gdd"] = growing_degree_days(frame["T2M_MAX"], frame["T2M_MIN"])
    frame["cum_gdd"] = frame["gdd"].cumsum()
    frame["hot_day"] = frame["T2M_MAX"] >= HOT_DAY_C
    frame["frost_day"] = frame["T2M_MIN"] <= FROST_C
    frame["heavy_rain"] = frame["precip_mm"] >= HEAVY_RAIN_MM
    frame["dry_day"] = frame["precip_mm"] < DRY_DAY_MM
    frame["doy"] = frame["date"].dt.dayofyear
    return frame


def dry_spells(daily: pd.DataFrame, *, minimum_days: int = DRY_SPELL_DAYS) -> list[dict[str, Any]]:
    """Runs of consecutive days below ``DRY_DAY_MM``."""
    spells: list[dict[str, Any]] = []
    start = None
    for row in daily.itertuples(index=False):
        if row.dry_day:
            if start is None:
                start = row.date
            last = row.date
            continue
        if start is not None:
            length = (last - start).days + 1
            if length >= minimum_days:
                spells.append({"start": start, "end": last, "days": length})
            start = None
    if start is not None:
        length = (last - start).days + 1
        if length >= minimum_days:
            spells.append({"start": start, "end": last, "days": length})
    return spells


def wet_spells(daily: pd.DataFrame, *, window: int = 3, threshold_mm: float = 50.0) -> list[dict[str, Any]]:
    """Rolling multi-day totals that mark a real wet stretch."""
    rolled = daily["precip_mm"].rolling(window, min_periods=window).sum()
    spells: list[dict[str, Any]] = []
    taken_until = None
    for index, total in rolled.items():
        if not np.isfinite(total) or total < threshold_mm:
            continue
        end = daily.loc[index, "date"]
        if taken_until is not None and end <= taken_until:
            continue
        start = daily.loc[max(index - window + 1, 0), "date"]
        spells.append({"start": start, "end": end, "mm": round(float(total), 1)})
        taken_until = end + pd.Timedelta(days=window - 1)
    return spells


def summary(daily: pd.DataFrame, ref: FieldRef, year: int, crop: str, crop_share: float) -> dict[str, Any]:
    wettest = daily.loc[daily["precip_mm"].idxmax()]
    hottest = daily.loc[daily["T2M_MAX"].idxmax()]
    coldest = daily.loc[daily["T2M_MIN"].idxmin()]
    monthly = (
        daily.assign(month=daily["date"].dt.month)
        .groupby("month")
        .agg(precip_mm=("precip_mm", "sum"), gdd=("gdd", "sum"), tmax=("T2M_MAX", "max"))
    )
    wettest_month = int(monthly["precip_mm"].idxmax())
    spells = dry_spells(daily)
    longest = max(spells, key=lambda item: item["days"]) if spells else None
    return {
        "grower_slug": ref.grower_slug,
        "farm_slug": ref.farm_slug,
        "field_id": ref.field_id,
        "acres": ref.acres,
        "year": int(year),
        "crop": crop,
        "crop_share": round(float(crop_share), 3) if np.isfinite(crop_share) else "",
        "season_days": int(len(daily)),
        "precip_mm": round(float(daily["precip_mm"].sum()), 1),
        "gdd_total": round(float(daily["gdd"].sum()), 0),
        "gdd_mean_growing": round(float(daily["gdd"].mean()), 2),
        "tmean_c": round(float(daily["T2M"].mean()), 1),
        "tmax_max_c": round(float(daily["T2M_MAX"].max()), 1),
        "tmax_max_date": hottest["date"].date().isoformat(),
        "tmin_min_c": round(float(daily["T2M_MIN"].min()), 1),
        "tmin_min_date": coldest["date"].date().isoformat(),
        "hot_days": int(daily["hot_day"].sum()),
        "frost_nights": int(daily["frost_day"].sum()),
        "heavy_rain_days": int(daily["heavy_rain"].sum()),
        "precip_max_day_mm": round(float(wettest["precip_mm"]), 1),
        "precip_max_day_date": wettest["date"].date().isoformat(),
        "wettest_month": wettest_month,
        "wettest_month_mm": round(float(monthly.loc[wettest_month, "precip_mm"]), 0),
        "longest_dry_spell_days": int(longest["days"]) if longest else 0,
        "longest_dry_spell_start": longest["start"].date().isoformat() if longest else "",
        "dry_spells_14d_plus": len(spells),
    }


def monthly_profile(daily: pd.DataFrame) -> pd.DataFrame:
    return (
        daily.assign(month=daily["date"].dt.month)
        .groupby("month")
        .agg(
            precip_mm=("precip_mm", "sum"),
            gdd=("gdd", "sum"),
            tmax_mean=("T2M_MAX", "mean"),
            tmin_mean=("T2M_MIN", "mean"),
            hot_days=("hot_day", "sum"),
        )
        .round(1)
        .reset_index()
    )


def climate_reference(frames: dict[int, pd.DataFrame]) -> pd.DataFrame:
    """5-year daily climatology: mean cumulative GDD and mean daily rain."""
    if not frames:
        return pd.DataFrame()
    combined = pd.concat(
        [frame.assign(year=year) for year, frame in frames.items()], ignore_index=True
    )
    reference = (
        combined.groupby(["year", "doy"])
        .agg(gdd=("gdd", "sum"), precip_mm=("precip_mm", "sum"))
        .groupby("doy")
        .mean()
        .assign(cum_gdd=lambda frame: frame["gdd"].cumsum())
        .reset_index()
    )
    return reference

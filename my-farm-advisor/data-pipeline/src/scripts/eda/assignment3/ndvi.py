#!/usr/bin/env python3
"""Sentinel-2 NDVI for one field, reduced to one value per scene.

Each scene is cloud-screened with its Sentinel SCL layer before the field mean is
taken, so a partly cloudy scene contributes its clear pixels instead of dragging
the mean down. Scenes whose clear-pixel coverage falls below
``MIN_VALID_PIXEL_FRACTION`` are dropped and counted, not silently averaged.
"""

from __future__ import annotations

import warnings
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from rasterio.mask import mask

from .common import (
    MIN_VALID_PIXEL_FRACTION,
    FieldRef,
    read_json,
    season_bounds,
)

# Sentinel-2 L2A Scene Classification: 1 saturated/defective, 3 cloud shadow,
# 8/9 cloud medium/high probability, 10 thin cirrus, 11 snow.
EXCLUDED_SCL = {0, 1, 3, 8, 9, 10, 11}
NDVI_FLOOR = -1.0
NDVI_CEIL = 1.0


def _scene_ndvi(ndvi_path, scl_path, geometry_4326) -> tuple[float, int, float]:
    """Masked field-mean NDVI, valid pixel count, and valid fraction."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with rasterio.open(ndvi_path) as src:
            geometry = geometry_4326.to_crs(src.crs)
            values, _ = mask(src, geometry, crop=True, filled=False)
            array = values[0]
            inside = ~np.ma.getmaskarray(array)
            ndvi = array.filled(np.nan)
            if scl_path is not None:
                with rasterio.open(scl_path) as scl_src:
                    scl_values, _ = mask(scl_src, geometry_4326.to_crs(scl_src.crs), crop=True, filled=False)
                    scl = scl_values[0].filled(0).astype(float)
                    if scl.shape == ndvi.shape:
                        scl[~np.isfinite(ndvi)] = 0.0
                        ndvi = np.where(np.isin(scl, list(EXCLUDED_SCL)), np.nan, ndvi)
    reference_count = int(inside.sum()) or int(ndvi.size)
    valid = ndvi[np.isfinite(ndvi)]
    if valid.size == 0:
        return float("nan"), 0, 0.0
    robust = valid[(valid >= NDVI_FLOOR) & (valid <= NDVI_CEIL)]
    if robust.size == 0:
        return float("nan"), 0, 0.0
    return float(robust.mean()), int(robust.size), float(robust.size / max(reference_count, 1))


def scene_series(ref: FieldRef, year: int, boundary: gpd.GeoDataFrame) -> pd.DataFrame:
    """One row per Sentinel scene in ``year`` with the field-mean NDVI."""
    manifest = read_json(ref.sentinel_manifest)
    geometry = boundary.to_crs("EPSG:4326").geometry
    rows: list[dict[str, Any]] = []
    for block in manifest.get("years", []):
        if int(block.get("year", 0)) != int(year):
            continue
        for scene in block.get("scenes", []):
            relative = scene.get("ndvi_tif")
            if not relative:
                continue
            ndvi_path = _data_root() / relative
            if not ndvi_path.exists():
                continue
            scl_path = ndvi_path.with_name(ndvi_path.name.replace("_ndvi.tif", "_scl.tif"))
            value, pixels, fraction = _scene_ndvi(
                ndvi_path, scl_path if scl_path.exists() else None, geometry
            )
            rows.append(
                {
                    "date": pd.Timestamp(scene.get("scene_date")),
                    "ndvi": value,
                    "valid_pixels": pixels,
                    "valid_fraction": round(fraction, 3),
                    "cloud_cover_pct": scene.get("cloud_cover"),
                    "scene_id": scene.get("scene_id"),
                    "kept": bool(np.isfinite(value) and fraction >= MIN_VALID_PIXEL_FRACTION),
                }
            )
    frame = pd.DataFrame(rows)
    if frame.empty:
        return frame
    frame = frame.sort_values("date").reset_index(drop=True)
    start, end = season_bounds(year)
    frame["in_season"] = (frame["date"] >= start) & (frame["date"] <= end)
    return frame


def season_scenes(ref: FieldRef, year: int, boundary: gpd.GeoDataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Season-scoped kept scenes plus the full scene table with drop reasons."""
    frame = scene_series(ref, year, boundary)
    if frame.empty:
        return frame, frame
    frame["drop_reason"] = ""
    frame.loc[frame["ndvi"].isna(), "drop_reason"] = "no clear pixels"
    frame.loc[
        frame["ndvi"].notna() & (frame["valid_fraction"] < MIN_VALID_PIXEL_FRACTION),
        "drop_reason",
    ] = "too few clear pixels"
    frame.loc[~frame["in_season"] & (frame["drop_reason"] == ""), "drop_reason"] = "outside season"
    kept = frame[frame["kept"] & frame["in_season"]].copy()
    return kept.reset_index(drop=True), frame


def gap_intervals(dates: pd.Series, *, start: pd.Timestamp, end: pd.Timestamp, max_gap: int = 21) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """Stretches of the season with no usable scene for longer than ``max_gap``.

    The interval runs from the last observed scene to the next one, so its length
    is the real sampling hole, not a padded estimate.
    """
    ordered = pd.Series(sorted(pd.to_datetime(dates)))
    edges = [start, *ordered.tolist(), end]
    gaps: list[tuple[pd.Timestamp, pd.Timestamp]] = []
    for left, right in zip(edges, edges[1:]):
        if (right - left).days > max_gap:
            gaps.append((left, right))
    return gaps


def observed_runs(dates: pd.Series, *, max_gap: int = 21) -> list[tuple[pd.Timestamp, ...]]:
    """Split the scenes into stretches joined by no more than ``max_gap`` days."""
    ordered = pd.Series(sorted(pd.to_datetime(dates)))
    if ordered.empty:
        return []
    runs: list[list[pd.Timestamp]] = [[ordered.iloc[0]]]
    for previous, current in zip(ordered.iloc[:-1], ordered.iloc[1:]):
        if (current - previous).days > max_gap:
            runs.append([current])
        else:
            runs[-1].append(current)
    return [tuple(run) for run in runs]



def _data_root():
    from .common import DATA_ROOT

    return DATA_ROOT

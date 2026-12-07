#!/usr/bin/env python3
"""Shared loaders, styling, and season math for the Assignment 3 storylines.

This package is read-only against the canonical runtime. It never downloads and
never writes farm data; it reads one field's boundaries, Sentinel NDVI scenes,
daily NASA POWER weather, and the CDL composition table, then builds an aligned
field-season dashboard for one year at a time.

Outputs
-------
${DATA_PIPELINE_DATA_ROOT}/data-pipeline/eda/assignment-3/
    figures/<field>_<year>.png
    tables/<field>_<year>_ndvi_scenes.csv
    tables/<field>_<year>_weather_daily.csv
    tables/<field>_<year>_events.csv
    tables/<field>_season_summary.csv
"""

from __future__ import annotations

import glob
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

import geopandas as gpd
import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from lib.paths import DATA_ROOT  # noqa: E402

OUT_ROOT = DATA_ROOT / "eda" / "assignment-3"
FIG_DIR = OUT_ROOT / "figures"
TABLE_DIR = OUT_ROOT / "tables"

SEASON_START = (4, 1)
SEASON_END = (10, 31)
GDD_BASE_C = 10.0
GDD_CAP_C = 30.0
HEAVY_RAIN_MM = 25.4  # one inch
HOT_DAY_C = 35.0
FROST_C = 0.0
DRY_DAY_MM = 1.0
DRY_SPELL_DAYS = 14
MIN_VALID_PIXEL_FRACTION = 0.30
CROP_COLORS = {"Corn": "#C98A2B", "Soybeans": "#3F7D3F", "Other": "#8C6BB1"}
INK = "#1F2933"
MUTED = "#6B7280"
RULE = "#D8DEE4"
PANEL_BG = "#FBFBFA"


@dataclass
class FieldRef:
    grower_slug: str
    farm_slug: str
    field_id: str
    boundary_path: Path
    sentinel_manifest: Path
    weather_path: Path
    tables_dir: Path
    acres: float = float("nan")
    notes: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return f"{self.grower_slug}/{self.field_id}"


def _farm_dirs() -> Iterable[Path]:
    for grower in sorted((DATA_ROOT / "growers").glob("*/")):
        if not grower.is_dir():
            continue
        for farm in sorted((grower / "farms").glob("*/")):
            if (farm / "fields").is_dir():
                yield farm


def discover_fields() -> list[FieldRef]:
    """Every field that has boundaries, Sentinel scenes, and weather on disk."""
    found: list[FieldRef] = []
    for farm in _farm_dirs():
        grower_slug = farm.parents[1].name
        farm_slug = farm.name
        for field_dir in sorted((farm / "fields").glob("*/")):
            boundary = field_dir / "boundary" / "field_boundary.geojson"
            if not boundary.exists():
                candidates = sorted((field_dir / "boundary").glob("*.geojson"))
                boundary = candidates[0] if candidates else boundary
            manifest = field_dir / "satellite" / "sentinel" / "manifest.json"
            weather = field_dir / "weather" / "daily_weather.csv"
            if not (boundary.exists() and manifest.exists() and weather.exists()):
                continue
            found.append(
                FieldRef(
                    grower_slug=grower_slug,
                    farm_slug=farm_slug,
                    field_id=field_dir.name,
                    boundary_path=boundary,
                    sentinel_manifest=manifest,
                    weather_path=weather,
                    tables_dir=farm / "derived" / "tables",
                )
            )
    return found


def resolve_field(field_id: str) -> FieldRef:
    matches = [ref for ref in discover_fields() if ref.field_id == field_id]
    if not matches:
        raise SystemExit(
            f"Field {field_id!r} not found with boundary + Sentinel + weather. "
            "Run the farm pipeline for that field first."
        )
    if len(matches) > 1:
        raise SystemExit(
            f"Field id {field_id!r} is ambiguous across farms: "
            + ", ".join(ref.label for ref in matches)
        )
    return matches[0]


def load_boundary(ref: FieldRef) -> gpd.GeoDataFrame:
    """Field polygon in EPSG:5070 metres, with acres attached to ``ref``."""
    boundary = gpd.read_file(ref.boundary_path)
    field_pieces = boundary
    if "field_id" in boundary.columns:
        subset = boundary[boundary["field_id"].astype(str) == str(ref.field_id)]
        if not subset.empty:
            field_pieces = subset
    if field_pieces.crs is None:
        field_pieces = field_pieces.set_crs("EPSG:4326")
    metric = field_pieces.to_crs("EPSG:5070")
    ref.acres = round(float(metric.geometry.area.sum()) / 4046.8564224, 1)
    return metric


def season_bounds(year: int) -> tuple[pd.Timestamp, pd.Timestamp]:
    return (
        pd.Timestamp(year=year, month=SEASON_START[0], day=SEASON_START[1]),
        pd.Timestamp(year=year, month=SEASON_END[0], day=SEASON_END[1]),
    )


def season_days(year: int) -> pd.DatetimeIndex:
    start, end = season_bounds(year)
    return pd.date_range(start, end, freq="D")


def growing_degree_days(tmax: pd.Series, tmin: pd.Series) -> pd.Series:
    """Daily GDD on a 10-30 C cut-off: the cap keeps a 40 C day from inflating."""
    mean = (tmax.astype(float) + tmin.astype(float)) / 2.0
    return (np.clip(mean, GDD_BASE_C, GDD_CAP_C) - GDD_BASE_C).clip(lower=0.0)


# --------------------------------------------------------------------- crop year


def cdl_crop_for_year(ref: FieldRef, year: int) -> tuple[str, float]:
    """Dominant CDL class for one field-year, plus its pixel share.

    The composition table is the only crop-year source, per the assignment.
    """
    pattern = ref.tables_dir / f"*_cdl_*_full_composition.csv"
    candidates = sorted(glob.glob(str(pattern)))
    if not candidates:
        return "Unknown", float("nan")
    frame = pd.read_csv(candidates[-1], dtype={"field_id": str})
    subset = frame[(frame["field_id"].astype(str) == str(ref.field_id)) & (frame["year"] == year)]
    if subset.empty:
        return "Unknown", float("nan")
    subset = subset.sort_values("pixel_count", ascending=False)
    total = float(subset["pixel_count"].sum())
    crop = str(subset.iloc[0]["crop_name"])
    share = float(subset.iloc[0]["pixel_count"]) / total if total else float("nan")
    return crop, share


def cdl_available_years(ref: FieldRef) -> list[int]:
    candidates = sorted(glob.glob(str(ref.tables_dir / "*_cdl_*_full_composition.csv")))
    if not candidates:
        return []
    frame = pd.read_csv(candidates[-1], dtype={"field_id": str}, usecols=["field_id", "year"])
    subset = frame[frame["field_id"].astype(str) == str(ref.field_id)]
    return sorted(int(year) for year in subset["year"].unique())


# ------------------------------------------------------------------- presentation


def style_panel(ax: plt.Axes, *, grid_axis: str = "y") -> None:
    ax.set_facecolor(PANEL_BG)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    for spine in ("left", "bottom"):
        ax.spines[spine].set_color(RULE)
    ax.tick_params(colors=MUTED, labelsize=9, length=3, width=0.8)
    ax.grid(axis=grid_axis, color="#E9ECEF", linewidth=0.9, zorder=0)
    ax.set_axisbelow(True)


def panel_title(ax: plt.Axes, number: str, title: str, detail: str = "") -> None:
    ax.set_title(
        f"{number}  {title}" + (f"   ·   {detail}" if detail else ""),
        loc="left",
        fontsize=11,
        color=INK,
        fontweight="bold",
        pad=6,
    )


def save_figure(fig: plt.Figure, name: str) -> Path:
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    path = FIG_DIR / name
    fig.savefig(path, dpi=170, bbox_inches="tight", facecolor="white", pil_kwargs={"optimize": True})
    plt.close(fig)
    return path


def write_table(frame: pd.DataFrame, name: str) -> Path:
    TABLE_DIR.mkdir(parents=True, exist_ok=True)
    path = TABLE_DIR / name
    frame.to_csv(path, index=False)
    return path


def read_json(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)

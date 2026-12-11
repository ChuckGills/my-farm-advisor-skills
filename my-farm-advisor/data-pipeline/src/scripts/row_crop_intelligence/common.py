#!/usr/bin/env python3
"""Shared configuration and IO helpers for the row-crop intelligence build.

The package reads the existing farm runtime (boundaries, Sentinel scenes, NASA
POWER weather, SSURGO tables) plus the shared futures and NASS pulls, and writes
one analysis-ready table set that the Streamlit dashboard renders.

Nothing here downloads data. Run the ingest scripts first.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Iterable

import pandas as pd

_SCRIPTS_DIR = Path(__file__).resolve().parents[1]
for _path in (_SCRIPTS_DIR, _SCRIPTS_DIR / "lib"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from paths import DATA_ROOT, SHARED_ROOT  # noqa: E402

OUT_ROOT = DATA_ROOT / "dashboard" / "row-crop-intelligence"
TABLE_DIR = OUT_ROOT / "tables"
FIGURE_DIR = OUT_ROOT / "figures"
LOG_DIR = OUT_ROOT / "logs"

YEARS: tuple[int, ...] = (2021, 2022, 2023, 2024, 2025)
LATEST_YEAR = YEARS[-1]

FUTURES_DIR = SHARED_ROOT / "futures"
NASS_DIR = SHARED_ROOT / "nass"

# Supply risk index weights: crop health, weather stress, soil vulnerability.
RISK_WEIGHTS = {"crop_health": 0.40, "weather": 0.35, "soil": 0.25}
RISK_BANDS = (
    (35.0, "Low"),
    (55.0, "Moderate"),
    (75.0, "Elevated"),
    (100.1, "High"),
)

# Soil resilience weights. Slope/erosion is deliberately excluded because this
# build does not ingest terrain; the score measures inherent soil resilience.
SOIL_WEIGHTS = {"om": 0.28, "awc": 0.24, "drainage": 0.24, "ph": 0.14, "cec": 0.10}

DRAINAGE_SCORE = {
    "excessively drained": 55.0,
    "somewhat excessively drained": 75.0,
    "well drained": 100.0,
    "moderately well drained": 90.0,
    "somewhat poorly drained": 70.0,
    "poorly drained": 40.0,
    "very poorly drained": 20.0,
}

CROP_LABELS = {"corn": "Corn", "soybeans": "Soybeans", "wheat": "Wheat"}
CROP_COLORS = {"Corn": "#C9862B", "Soybeans": "#3F7D3F", "Wheat": "#B08A2E", "Other": "#8C8C8C"}


def ensure_dirs() -> None:
    for path in (TABLE_DIR, FIGURE_DIR, LOG_DIR):
        path.mkdir(parents=True, exist_ok=True)


def write_table(frame: pd.DataFrame, name: str) -> Path:
    ensure_dirs()
    path = TABLE_DIR / name
    frame.to_csv(path, index=False)
    return path


def read_table(name: str) -> pd.DataFrame:
    return pd.read_csv(TABLE_DIR / name)


def write_json(payload: dict[str, Any], name: str) -> Path:
    ensure_dirs()
    path = LOG_DIR / name
    path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    return path


def risk_band(value: float) -> str:
    for ceiling, label in RISK_BANDS:
        if value < ceiling:
            return label
    return "High"


def piecewise(value: float, points: Iterable[tuple[float, float]]) -> float:
    """Linear interpolation through (input, score) points, clamped at the ends."""
    ordered = sorted(points)
    if value != value:  # NaN
        return float("nan")
    if value <= ordered[0][0]:
        return float(ordered[0][1])
    if value >= ordered[-1][0]:
        return float(ordered[-1][1])
    for (x0, y0), (x1, y1) in zip(ordered, ordered[1:]):
        if x0 <= value <= x1:
            span = x1 - x0
            if span == 0:
                return float(y1)
            return float(y0 + (y1 - y0) * (value - x0) / span)
    return float(ordered[-1][1])


def robust_scale(series: pd.Series, low: float = 0.05, high: float = 0.95) -> pd.Series:
    """Min-max to 0-1 using percentile bounds so a single outlier cannot flatten it."""
    clean = series.astype(float)
    lo = clean.quantile(low)
    hi = clean.quantile(high)
    if not (hi > lo):
        return pd.Series(0.5, index=series.index)
    return ((clean - lo) / (hi - lo)).clip(0.0, 1.0)


def grower_metadata(grower_slug: str) -> dict[str, Any]:
    path = DATA_ROOT / "growers" / grower_slug / "grower.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"grower_slug": grower_slug, "display_name": grower_slug}


def farm_metadata(grower_slug: str, farm_slug: str) -> dict[str, Any]:
    path = DATA_ROOT / "growers" / grower_slug / "farms" / farm_slug / "farm.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"farm_slug": farm_slug, "display_name": farm_slug}

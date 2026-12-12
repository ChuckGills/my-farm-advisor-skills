"""Data access for the Row Crop Intelligence dashboard.

The app is a thin reader over the tables produced by
``scripts/row_crop_intelligence/run.py``. It never computes analytics inline, so
what you see in the dashboard is exactly what the pipeline wrote and can be
audited in the runtime.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import geopandas as gpd
import pandas as pd
import streamlit as st


def runtime_root() -> Path:
    raw = os.environ.get("DATA_PIPELINE_DATA_ROOT")
    if not raw:
        raise RuntimeError(
            "DATA_PIPELINE_DATA_ROOT is not set. Export it before launching Streamlit."
        )
    return Path(raw).expanduser().resolve()


def dashboard_dir() -> Path:
    return runtime_root() / "data-pipeline" / "dashboard" / "row-crop-intelligence"


def table_path(name: str) -> Path:
    return dashboard_dir() / "tables" / name


@st.cache_data(show_spinner=False)
def load_table(name: str, mtime: float | None = None) -> pd.DataFrame:
    path = table_path(name)
    if not path.exists():
        raise FileNotFoundError(
            f"{path} is missing. Run: python scripts/row_crop_intelligence/run.py --all"
        )
    return pd.read_csv(path)


def load_current_table(name: str) -> pd.DataFrame:
    """Cached read keyed on the table's mtime, so a rebuild shows up on rerun.

    ``load_table`` includes ``mtime`` in its cache key; callers that omit it keep
    serving the first read for the life of the server. The dashboards rebuild
    tables underneath a running app, so this wrapper is the default entry point.
    """
    path = table_path(name)
    return load_table(name, mtime=path.stat().st_mtime if path.exists() else None)


def load_optional(name: str) -> pd.DataFrame:
    try:
        return load_table(name, mtime=table_path(name).stat().st_mtime)
    except FileNotFoundError:
        return pd.DataFrame()


@st.cache_data(show_spinner=False)
def load_boundaries(grower: str | None = None) -> gpd.GeoDataFrame:
    """All farm boundary files as one GeoDataFrame in EPSG:4326."""
    root = runtime_root() / "data-pipeline" / "growers"
    pattern = "*/farms/*/boundary/field_boundaries.geojson"
    frames = []
    for path in sorted(root.glob(pattern)):
        if grower and path.parents[3].name != grower:
            continue
        try:
            frame = gpd.read_file(path)
        except Exception:  # noqa: BLE001 - skip unreadable farm files
            continue
        if frame.empty:
            continue
        if frame.crs is None:
            frame = frame.set_crs("EPSG:4326")
        frame = frame.to_crs("EPSG:4326")
        frame["grower"] = path.parents[3].name
        frame["farm"] = path.parents[1].name
        frames.append(frame[["grower", "farm", "field_id", "geometry"]])
    if not frames:
        return gpd.GeoDataFrame(columns=["grower", "farm", "field_id", "geometry"], crs="EPSG:4326")
    return pd.concat(frames, ignore_index=True)


@st.cache_data(show_spinner=False)
def load_states() -> gpd.GeoDataFrame:
    """State outlines for map context, or an empty frame if the layer is absent."""
    path = (
        runtime_root()
        / "data-pipeline"
        / "shared"
        / "geoadmin"
        / "l1_states"
        / "states_usa.geojson"
    )
    if not path.exists():
        return gpd.GeoDataFrame(columns=["state_code", "geometry"], crs="EPSG:4326")
    frame = gpd.read_file(path)
    if frame.crs is None:
        frame = frame.set_crs("EPSG:4326")
    return frame.to_crs("EPSG:4326")


@st.cache_data(show_spinner=False)
def load_manifest() -> dict:
    path = dashboard_dir() / "logs" / "build_manifest.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


@st.cache_data(show_spinner=False)
def load_panel_design(grower: str) -> dict:
    """The sampler's design record for one panel, written at sample time."""
    path = (
        runtime_root()
        / "data-pipeline"
        / "growers"
        / grower
        / "manifests"
        / "panel_sample.json"
    )
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def available_years(panel: pd.DataFrame) -> list[int]:
    return sorted(int(y) for y in panel["year"].dropna().unique())

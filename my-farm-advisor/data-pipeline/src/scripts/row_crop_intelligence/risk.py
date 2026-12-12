#!/usr/bin/env python3
"""Supply Risk Index: the trader-facing composite per field-season.

    risk = 100 * (0.40 * crop-health deficit
                + 0.35 * weather stress
                + 0.25 * soil vulnerability)

Crop health is the field-year's NDVI mean scaled inside its own crop cohort, so
corn is never penalised for being corn. Weather stress averages a rainfall
deficit, heat-day load, and dry-spell length. Soil vulnerability is the inverse
of the SSURGO Soil Resilience Score. Every component is 0-1 and the weights are
declared in ``common.RISK_WEIGHTS``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .common import RISK_WEIGHTS, robust_scale, write_table


def build(panel: pd.DataFrame, soil: pd.DataFrame) -> pd.DataFrame:
    frame = panel.copy()

    health = frame.groupby(["crop", "year"])["ndvi_peak_window"].transform(
        lambda values: robust_scale(values)
    )
    frame["health_score"] = health
    frame["health_deficit"] = 1.0 - health

    rain_ratio = (frame["rain_mm_pct_of_norm"] / 100.0).clip(0.4, 1.6)
    rain_deficit = 1.0 - ((rain_ratio - 0.4) / 1.2).clip(0.0, 1.0)
    heat_load = robust_scale(frame["hot_days"])
    dry_load = robust_scale(frame["longest_dry_spell"])
    frame["rain_deficit"] = rain_deficit
    frame["heat_load"] = heat_load
    frame["dry_load"] = dry_load
    frame["weather_stress"] = (rain_deficit + heat_load + dry_load) / 3.0

    scores = soil[["field_id", "soil_score"]].drop_duplicates(subset=["field_id"])
    frame = frame.merge(scores, on="field_id", how="left")
    frame["soil_vulnerability"] = 1.0 - (frame["soil_score"] / 100.0)

    frame["risk_score"] = 100.0 * (
        RISK_WEIGHTS["crop_health"] * frame["health_deficit"]
        + RISK_WEIGHTS["weather"] * frame["weather_stress"]
        + RISK_WEIGHTS["soil"] * frame["soil_vulnerability"].fillna(
            frame["soil_vulnerability"].median()
        )
    )
    frame["risk_band"] = pd.cut(
        frame["risk_score"],
        bins=[-0.1, 35.0, 55.0, 75.0, 100.1],
        labels=["Low", "Moderate", "Elevated", "High"],
    ).astype(str)

    write_table(frame, "field_risk.csv")
    write_table(_state_summary(frame), "state_year_summary.csv")
    write_table(_panel_summary(frame), "panel_year_summary.csv")
    write_table(_latest(frame), "field_risk_latest.csv")
    print(f"Supply risk built for {len(frame)} field-years")
    return frame


def _weighted(group: pd.DataFrame, column: str) -> float:
    weights = group["acres"].fillna(0.0)
    if weights.sum() <= 0:
        return float(group[column].mean())
    return float(np.average(group[column].fillna(group[column].mean()), weights=weights))


def _state_summary(frame: pd.DataFrame) -> pd.DataFrame:
    rows = []
    # Group by grower: the dashboard is grower-scoped, and a summary that blends
    # every farm in the runtime would not match the page it sits behind.
    for (grower, state, year), group in frame.groupby(["grower", "state", "year"]):
        rows.append(
            {
                "grower": grower,
                "state": state,
                "year": int(year),
                "fields": int(group["field_id"].nunique()),
                "acres": float(group["acres"].sum()),
                "risk_score": _weighted(group, "risk_score"),
                "ndvi_mean": _weighted(group, "ndvi_mean"),
                "rain_mm": _weighted(group, "rain_mm"),
                "gdd_total": _weighted(group, "gdd_total"),
                "hot_days": _weighted(group, "hot_days"),
                "soil_score": _weighted(group, "soil_score"),
                "high_risk_fields": int((group["risk_band"] == "High").sum()),
            }
        )
    return (
        pd.DataFrame(rows)
        .sort_values(["grower", "year", "state"])
        .reset_index(drop=True)
    )


def _panel_summary(frame: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (grower, year), group in frame.groupby(["grower", "year"]):
        rows.append(
            {
                "grower": grower,
                "year": int(year),
                "fields": int(group["field_id"].nunique()),
                "acres": float(group["acres"].sum()),
                "risk_score": _weighted(group, "risk_score"),
                "ndvi_mean": _weighted(group, "ndvi_mean"),
                "rain_mm": _weighted(group, "rain_mm"),
                "gdd_total": _weighted(group, "gdd_total"),
                "hot_days": _weighted(group, "hot_days"),
                "soil_score": _weighted(group, "soil_score"),
                "high_risk_fields": int((group["risk_band"] == "High").sum()),
                "elevated_plus_fields": int(group["risk_band"].isin(["Elevated", "High"]).sum()),
            }
        )
    return (
        pd.DataFrame(rows).sort_values(["grower", "year"]).reset_index(drop=True)
    )


def _latest(frame: pd.DataFrame) -> pd.DataFrame:
    latest_year = int(frame["year"].max())
    latest = frame[frame["year"] == latest_year].copy()
    return latest.sort_values("risk_score", ascending=False).reset_index(drop=True)

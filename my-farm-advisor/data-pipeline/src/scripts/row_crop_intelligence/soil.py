#!/usr/bin/env python3
"""Soil Resilience Score from SSURGO horizons (0-100, absolute thresholds).

Every component is mapped through published agronomic optimum ranges rather than
panel percentiles, so a score means the same thing in Iowa and in Missouri and
new fields do not shift old scores.

Topsoil 0-30 cm, thickness-weighted across components by ``comppct_r``:

    organic matter   28%   higher is better up to ~5 %
    available water  24%   plant-available water capacity of the topsoil
    drainage         24%   well drained best; poorly drained penalised for waterlogging
    pH               14%   optimum 6.0-7.0 in 1:1 water
    CEC              10%   moderate-to-high nutrient holding capacity

Slope and erosion are deliberately excluded: this build does not ingest terrain,
so the score is inherent soil resilience, not erosion risk. The dashboard says so.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from .common import (
    DATA_ROOT,
    DRAINAGE_SCORE,
    SOIL_WEIGHTS,
    piecewise,
    write_table,
)

TOPSOIL_CM = 30.0


def _farm_soil_tables() -> list[Path]:
    return sorted((DATA_ROOT / "growers").glob("*/farms/*/derived/tables/*fields_soil.csv"))


def _topsoil(row: pd.Series) -> float:
    """Thickness of this horizon inside the 0-30 cm topsoil window."""
    top = max(float(row.get("hzdept_r") or 0.0), 0.0)
    bottom = float(row.get("hzdepb_r") or 0.0)
    return max(min(bottom, TOPSOIL_CM) - min(top, TOPSOIL_CM), 0.0)


def _score_field(group: pd.DataFrame) -> dict[str, object]:
    rows = group.copy()
    rows["topsoil_cm"] = rows.apply(_topsoil, axis=1)
    rows["weight"] = rows["topsoil_cm"] * pd.to_numeric(rows["comppct_r"], errors="coerce").fillna(0.0)
    weight_sum = float(rows["weight"].sum())

    def weighted(column: str) -> float:
        if weight_sum <= 0 or column not in rows:
            return float("nan")
        values = pd.to_numeric(rows[column], errors="coerce")
        mask = values.notna() & (rows["weight"] > 0)
        if not mask.any():
            return float("nan")
        return float((values[mask] * rows.loc[mask, "weight"]).sum() / rows.loc[mask, "weight"].sum())

    om = weighted("om_r")
    awc = weighted("awc_r")
    ph = weighted("ph1to1h2o_r")
    cec = weighted("cec7_r")
    clay = weighted("claytotal_r")

    dominant = rows.sort_values("comppct_r", ascending=False).iloc[0]
    drainage = str(dominant.get("drainagecl") or "").strip().lower()

    om_score = piecewise(om, [(0.0, 0), (1.0, 30), (2.0, 60), (3.0, 80), (5.0, 100)])
    awc_score = piecewise(awc, [(0.08, 10), (0.12, 35), (0.16, 55), (0.20, 75), (0.25, 100)])
    ph_score = piecewise(ph, [(4.5, 5), (5.0, 20), (5.5, 50), (6.0, 85), (6.5, 100), (7.0, 95), (7.5, 70), (8.2, 30)])
    cec_score = piecewise(cec, [(3, 15), (5, 30), (10, 55), (15, 75), (20, 90), (30, 100)])
    drainage_score = DRAINAGE_SCORE.get(drainage, 60.0)

    components = {
        "om_score": om_score,
        "awc_score": awc_score,
        "drainage_score": drainage_score,
        "ph_score": ph_score,
        "cec_score": cec_score,
    }
    available = {k: v for k, v in components.items() if v == v}
    if not available:
        score = float("nan")
    else:
        weight_map = {
            "om_score": SOIL_WEIGHTS["om"],
            "awc_score": SOIL_WEIGHTS["awc"],
            "drainage_score": SOIL_WEIGHTS["drainage"],
            "ph_score": SOIL_WEIGHTS["ph"],
            "cec_score": SOIL_WEIGHTS["cec"],
        }
        total_weight = sum(weight_map[k] for k in available)
        score = sum(available[k] * weight_map[k] for k in available) / total_weight

    return {
        "field_id": str(group["field_id"].iloc[0]),
        "soil_om_pct": om,
        "soil_awc": awc,
        "soil_ph": ph,
        "soil_cec": cec,
        "soil_clay_pct": clay,
        "soil_drainage": drainage,
        "soil_score": score,
        "soil_components_used": len(available),
        **components,
    }


def build() -> pd.DataFrame:
    tables = _farm_soil_tables()
    if not tables:
        raise SystemExit("No SSURGO field soil tables found; run the farm pipeline first")

    frames = []
    for path in tables:
        frame = pd.read_csv(path)
        if frame.empty or "field_id" not in frame.columns:
            continue
        for field_id, group in frame.groupby("field_id"):
            scored = _score_field(group)
            scored["soil_table"] = path.name
            frames.append(scored)
    if not frames:
        raise SystemExit("Soil tables had no rows to score")

    scores = pd.DataFrame(frames).drop_duplicates(subset=["field_id"], keep="last")
    scores = scores.sort_values("field_id").reset_index(drop=True)
    write_table(scores, "soil_scores.csv")
    scored_count = int(scores["soil_score"].notna().sum())
    print(f"Soil resilience scored for {scored_count}/{len(scores)} fields")
    return scores

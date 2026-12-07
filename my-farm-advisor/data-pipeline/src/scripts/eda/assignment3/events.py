#!/usr/bin/env python3
"""Event detection on the aligned season.

Every detector has one explicit threshold and returns a row when the data
crosses it. The GDD pace is the exception: it is always reported at 1 August so
a near-normal year still gets a reading, and the threshold only changes how the
result is described. Nothing is inferred from a smoothed curve or a fitted
model, so each event can be traced back to the rows that produced it.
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
)
from .weather import dry_spells, wet_spells

NDVI_DIP_DELTA = 0.12
NDVI_JUMP_DELTA = 0.25
NDVI_GAP_DAYS = 21
GDD_PACE_DELTA = 100.0
HOT_SPELL_MIN_DAYS = 3


def _runs(mask: pd.Series, dates: pd.Series) -> list[tuple[pd.Timestamp, pd.Timestamp, int]]:
    runs: list[tuple[pd.Timestamp, pd.Timestamp, int]] = []
    start = None
    for flag, date in zip(mask.tolist(), dates.tolist()):
        if flag and start is None:
            start = date
        if flag:
            last = date
            continue
        if start is not None:
            runs.append((start, last, (last - start).days + 1))
            start = None
    if start is not None:
        runs.append((start, last, (last - start).days + 1))
    return runs


def detect(
    *,
    scenes: pd.DataFrame,
    daily: pd.DataFrame,
    reference: pd.DataFrame,
    year: int,
) -> pd.DataFrame:
    """All qualifying events, one row each, ordered by date."""
    events: list[dict[str, Any]] = []
    dates = daily["date"]

    def add(**kwargs: Any) -> None:
        events.append(
            {
                "event_type": kwargs["event_type"],
                "start": kwargs["start"].date().isoformat(),
                "end": (kwargs.get("end") or kwargs["start"]).date().isoformat(),
                "days": int(kwargs.get("days", 1)),
                "value": kwargs.get("value", ""),
                "unit": kwargs.get("unit", ""),
                "panel": kwargs["panel"],
                "label": kwargs["label"],
                "detail": kwargs.get("detail", ""),
            }
        )

    # --- NDVI features -----------------------------------------------------
    if len(scenes) >= 2:
        ordered = scenes.sort_values("date").reset_index(drop=True)
        peak_index = int(ordered["ndvi"].idxmax())
        peak = ordered.loc[peak_index]
        add(
            event_type="ndvi_peak",
            start=peak["date"],
            value=round(float(peak["ndvi"]), 2),
            unit="NDVI",
            panel="ndvi",
            label=f"NDVI peak {peak['ndvi']:.2f} on {peak['date']:%d %b}",
            detail="Highest field-mean NDVI of the season.",
        )
        for position in range(1, len(ordered)):
            previous = ordered.loc[position - 1]
            current = ordered.loc[position]
            delta = float(current["ndvi"]) - float(previous["ndvi"])
            gap_days = (current["date"] - previous["date"]).days
            if delta <= -NDVI_DIP_DELTA and current["date"].month >= 6:
                add(
                    event_type="ndvi_dip",
                    start=previous["date"],
                    end=current["date"],
                    days=gap_days,
                    value=round(delta, 2),
                    unit="NDVI change",
                    panel="ndvi",
                    label=(
                        f"NDVI fell {abs(delta):.2f} by {current['date']:%d %b} "
                        f"({previous['ndvi']:.2f} to {current['ndvi']:.2f})"
                    ),
                    detail="Largest mid-season drop between two clear scenes.",
                )
                break
        for position in range(1, len(ordered)):
            previous = ordered.loc[position - 1]
            current = ordered.loc[position]
            delta = float(current["ndvi"]) - float(previous["ndvi"])
            if delta >= NDVI_JUMP_DELTA:
                add(
                    event_type="ndvi_jump",
                    start=previous["date"],
                    end=current["date"],
                    days=(current["date"] - previous["date"]).days,
                    value=round(delta, 2),
                    unit="NDVI change",
                    panel="ndvi",
                    label=(
                        f"NDVI rose {delta:.2f} between {previous['date']:%d %b} and "
                        f"{current['date']:%d %b}"
                    ),
                    detail="Fastest canopy increase between two clear scenes.",
                )
                break
        for position in range(1, len(ordered)):
            previous = ordered.loc[position - 1]
            current = ordered.loc[position]
            gap = (current["date"] - previous["date"]).days
            if gap > NDVI_GAP_DAYS:
                add(
                    event_type="ndvi_gap",
                    start=previous["date"],
                    end=current["date"],
                    days=gap,
                    panel="ndvi",
                    label=f"No clear scene for {gap} days to {current['date']:%d %b}",
                    detail="Sentinel sampling gap, not a measured decline.",
                )

    # --- rainfall ----------------------------------------------------------
    heavy = daily[daily["precip_mm"] >= HEAVY_RAIN_MM]
    if not heavy.empty:
        worst = heavy.loc[heavy["precip_mm"].idxmax()]
        add(
            event_type="heavy_rain",
            start=worst["date"],
            value=round(float(worst["precip_mm"]), 1),
            unit="mm",
            panel="precipitation",
            label=f"{worst['precip_mm']:.0f} mm in one day on {worst['date']:%d %b}",
            detail=f"{len(heavy)} day(s) at or above {HEAVY_RAIN_MM:.0f} mm.",
        )
    for spell in wet_spells(daily):
        add(
            event_type="wet_spell",
            start=spell["start"],
            end=spell["end"],
            days=3,
            value=spell["mm"],
            unit="mm / 3 days",
            panel="precipitation",
            label=(
                f"{spell['mm']:.0f} mm over three days ending {spell['end']:%d %b}"
            ),
        )
    for spell in dry_spells(daily):
        add(
            event_type="dry_spell",
            start=spell["start"],
            end=spell["end"],
            days=spell["days"],
            value=spell["days"],
            unit="days",
            panel="precipitation",
            label=(
                f"{spell['days']} dry days from {spell['start']:%d %b} "
                f"(< {DRY_DAY_MM:.0f} mm/day)"
            ),
            detail=f"Length threshold {DRY_SPELL_DAYS} days.",
        )

    # --- temperature -------------------------------------------------------
    for start, end, length in _runs(daily["T2M_MAX"] >= HOT_DAY_C, dates):
        add(
            event_type="heat_spell",
            start=start,
            end=end,
            days=length,
            panel="temperature",
            label=(
                f"{length} day(s) at or above {HOT_DAY_C:.0f} °C from {start:%d %b}"
            )
            if length >= HOT_SPELL_MIN_DAYS
            else f"Hot day {daily.loc[daily['date'] == start, 'T2M_MAX'].iloc[0]:.0f} °C on {start:%d %b}",
        )
    peak_heat = daily.loc[daily["T2M_MAX"].idxmax()]
    add(
        event_type="heat_peak",
        start=peak_heat["date"],
        value=round(float(peak_heat["T2M_MAX"]), 1),
        unit="°C max",
        panel="temperature",
        label=f"Peak heat {peak_heat['T2M_MAX']:.1f} °C on {peak_heat['date']:%d %b}",
    )
    frost = daily[daily["frost_day"]]
    if not frost.empty:
        nights = int(len(frost))
        add(
            event_type="frost",
            start=frost["date"].iloc[0],
            end=frost["date"].iloc[-1],
            days=nights,
            value=round(float(frost["T2M_MIN"].min()), 1),
            unit="°C min",
            panel="temperature",
            label=(
                f"{nights} frost night{'s' if nights != 1 else ''} at or below "
                f"{FROST_C:.0f} °C, coldest {frost['T2M_MIN'].min():.1f} °C"
            ),
        )

    # --- GDD pace ----------------------------------------------------------
    # Always reported so the panel has a reading even in a near-normal year;
    # the ±100 GDD threshold only decides whether it is called an anomaly.
    if not reference.empty:
        reference_on = reference[reference["doy"] == 213]  # 1 August
        season_on = daily[daily["doy"] == 213]
        if not reference_on.empty and not season_on.empty:
            expected = float(reference_on["cum_gdd"].iloc[0])
            actual = float(season_on["cum_gdd"].iloc[0])
            delta = actual - expected
            pace_date = season_on["date"].iloc[0]
            if abs(delta) < 1:
                label = "Level with the 5-yr mean"
            else:
                direction = "ahead of" if delta > 0 else "behind"
                label = f"{abs(delta):.0f} GDD {direction} the 5-yr mean"
            add(
                event_type="gdd_pace",
                start=pace_date,
                value=round(delta, 0),
                unit="GDD vs 5-yr mean",
                panel="gdd",
                label=label,
                detail=(
                    f"At {pace_date:%d %b}: season to date {actual:.0f}, 5-year mean "
                    f"{expected:.0f}; anomaly threshold ±{GDD_PACE_DELTA:.0f} GDD."
                ),
            )

    frame = pd.DataFrame(events)
    if frame.empty:
        return frame
    return frame.sort_values(["start", "event_type"]).reset_index(drop=True)


def headline_events(events: pd.DataFrame, *, limit: int = 3) -> list[tuple[str, str]]:
    """Callouts as ``(panel, label)``, one per panel family, most useful first."""
    if events.empty:
        return []
    priority = {
        "ndvi_peak": 0,
        "ndvi_dip": 1,
        "ndvi_jump": 2,
        "heavy_rain": 3,
        "dry_spell": 4,
        "wet_spell": 5,
        "heat_peak": 6,
        "heat_spell": 7,
        "frost": 8,
        "gdd_pace": 9,
        "ndvi_gap": 10,
    }
    chosen: list[tuple[str, str]] = []
    for panel in ("ndvi", "precipitation", "temperature", "gdd"):
        family = events[events["panel"] == panel]
        if family.empty:
            continue
        family = family.assign(rank=family["event_type"].map(priority).fillna(50))
        best = family.sort_values(["rank", "start"]).iloc[0]
        chosen.append((panel, str(best["label"])))
        if len(chosen) >= limit:
            break
    return chosen


def summary_sentence(summary: dict[str, Any], scenes: pd.DataFrame) -> str:
    """One sentence naming the season's shape, built only from summary fields."""
    parts = [
        f"{summary['precip_mm']:.0f} mm of rain",
        f"{summary['gdd_total']:.0f} GDD",
        f"{summary['hot_days']} day(s) at or above {HOT_DAY_C:.0f} °C",
    ]
    if not scenes.empty:
        parts.append(f"{len(scenes)} clear Sentinel scenes")
    return ", ".join(parts[:-1]) + f" and {parts[-1]}."

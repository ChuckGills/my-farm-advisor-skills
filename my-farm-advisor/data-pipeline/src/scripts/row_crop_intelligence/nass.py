#!/usr/bin/env python3
"""USDA NASS state condition and production, reduced for the dashboard.

Weekly condition ratings become a good+excellent index per state-week, then an
acreage-weighted national index per commodity. Annual statistics are filtered to
final-year values in the right units (acres, bu/acre, bu) so forecast revisions
do not double count.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .common import NASS_DIR, write_table

UNIT_BY_STATISTIC = {
    "area planted": "ACRES",
    "area harvested": "ACRES",
    "yield": "BU / ACRE",
    "production": "BU",
}
MAJOR_STATES = (
    "IA", "IL", "IN", "MN", "MO", "NE", "OH", "SD", "WI", "KS", "ND", "MI", "TX", "AR", "MS", "LA",
)


def _load(name: str) -> pd.DataFrame:
    path = NASS_DIR / name
    if not path.exists():
        raise SystemExit(f"NASS table missing: {path} (run download_nass_stats.py)")
    return pd.read_csv(path)


def build() -> dict[str, pd.DataFrame]:
    condition = _load("nass_condition_weekly.csv")
    annual = _load("nass_state_annual.csv")

    annual = annual[annual["reference_period"] == "YEAR"].copy()
    keep = []
    for statistic, unit in UNIT_BY_STATISTIC.items():
        subset = annual[(annual["statistic"] == statistic) & (annual["unit"] == unit)]
        keep.append(subset)
    annual = pd.concat(keep, ignore_index=True)
    annual = (
        annual.groupby(["commodity", "state", "year", "statistic"], as_index=False)["value"].max()
    )

    # Weekly good+excellent percentage per state.
    wide = (
        condition.pivot_table(
            index=["commodity", "state", "week_ending"],
            columns="rating",
            values="pct",
            aggfunc="last",
        )
        .reset_index()
    )
    wide["ge_pct"] = wide.get("Good", 0.0).fillna(0.0) + wide.get("Excellent", 0.0).fillna(0.0)
    wide["week_ending"] = pd.to_datetime(wide["week_ending"])
    write_table(wide.sort_values(["commodity", "state", "week_ending"]), "nass_condition_state.csv")

    # Acreage weights from the latest available planted acres per state.
    planted = annual[annual["statistic"] == "area planted"]
    latest_year = int(planted["year"].max())
    weights = planted[planted["year"] == latest_year].set_index(["commodity", "state"])["value"]

    rows = []
    for (commodity, week), group in wide.groupby(["commodity", "week_ending"]):
        values, masses = [], []
        for _, row in group.iterrows():
            weight = float(weights.get((commodity, row["state"]), np.nan))
            if weight != weight or weight <= 0:
                continue
            values.append(float(row["ge_pct"]))
            masses.append(weight)
        if not values:
            continue
        rows.append(
            {
                "commodity": commodity,
                "week_ending": week,
                "ge_pct_weighted": float(np.average(values, weights=masses)),
                "ge_pct_simple": float(np.mean(values)),
                "states_reporting": len(values),
            }
        )
    national = pd.DataFrame(rows).sort_values(["commodity", "week_ending"]).reset_index(drop=True)
    write_table(national, "nass_condition_index.csv")

    state_latest = _state_latest(annual)
    write_table(state_latest, "nass_state_latest.csv")

    print(
        f"NASS: {len(national)} national condition weeks, "
        f"{len(state_latest)} state records for {latest_year}"
    )
    return {"condition_national": national, "state_latest": state_latest, "condition_state": wide}


def _state_latest(annual: pd.DataFrame) -> pd.DataFrame:
    """Widest useful state snapshot for the most recent complete planted-acres year."""
    planted = annual[annual["statistic"] == "area planted"]
    coverage = planted.groupby("year")["value"].count()
    complete_years = coverage[coverage >= 20]
    if complete_years.empty:
        raise SystemExit("NASS annual table has no year with broad planted-acres coverage")
    latest_year = int(complete_years.index.max())

    snapshot = annual[annual["year"] == latest_year]
    pivot = snapshot.pivot_table(
        index=["commodity", "state", "year"], columns="statistic", values="value"
    ).reset_index()
    pivot = pivot.rename(
        columns={
            "area planted": "planted_acres",
            "area harvested": "harvested_acres",
            "yield": "yield_bu_ac",
            "production": "production_bu",
        }
    )
    pivot["share_of_us_planted_pct"] = 100.0 * pivot["planted_acres"] / pivot.groupby("commodity")[
        "planted_acres"
    ].transform("sum")
    pivot = pivot[pivot["state"].isin(MAJOR_STATES)].copy()
    return pivot.sort_values(["commodity", "planted_acres"], ascending=[True, False]).reset_index(drop=True)

#!/usr/bin/env python3
"""CLI entrypoint: build the field-season dashboard for one field, one year.

Usage
-----
    export DATA_PIPELINE_DATA_ROOT=/path/to/runtime
    cd "$DATA_PIPELINE_DATA_ROOT/data-pipeline/src"
    python scripts/eda/assignment3/run.py --field-id osm-1539433115 --year 2022
    python scripts/eda/assignment3/run.py --field-id osm-1539433115 --all-years

Outputs land in ``$DATA_PIPELINE_DATA_ROOT/data-pipeline/eda/assignment-3/``:
one PNG per year, plus the NDVI scene table, the daily weather table, the
season summary, and the event table for the selected field.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import pandas as pd

SCRIPTS_DIR = Path(__file__).resolve().parents[2]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from eda.assignment3 import dashboard, events, ndvi, weather  # noqa: E402
from eda.assignment3.common import (  # noqa: E402
    OUT_ROOT,
    cdl_available_years,
    cdl_crop_for_year,
    discover_fields,
    load_boundary,
    resolve_field,
    save_figure,
    write_table,
)

DEFAULT_FIELD = "osm-1539433115"


def _build_year(ref, boundary, year: int, reference: pd.DataFrame) -> dict[str, Any]:
    crop, crop_share = cdl_crop_for_year(ref, year)
    if crop == "Unknown":
        raise SystemExit(f"No CDL class for {ref.field_id} in {year}")

    scenes, all_scenes = ndvi.season_scenes(ref, year, boundary)
    daily = weather.load_daily(ref, year)
    summary = weather.summary(daily, ref, year, crop, crop_share)
    found = events.detect(scenes=scenes, daily=daily, reference=reference, year=year)
    callouts = events.headline_events(found, limit=4)

    figure = dashboard.build(
        year=year,
        summary=summary,
        daily=daily,
        scenes=scenes,
        events=found,
        reference=reference,
        callouts=callouts,
    )
    path = save_figure(figure, f"{ref.field_id}_{year}.png")

    summary["scene_count"] = int(len(scenes))
    summary["scenes_dropped"] = int(len(all_scenes) - len(scenes))
    summary["callouts"] = " | ".join(label for _, label in callouts)
    summary["figure"] = str(path)
    return {
        "summary": summary,
        "scenes": scenes,
        "daily": daily,
        "events": found,
        "figure": path,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--field-id", default=DEFAULT_FIELD, help="field slug from the farm pipeline")
    parser.add_argument("--year", type=int, help="single season to render")
    parser.add_argument("--all-years", action="store_true", help="render every year CDL covers")
    parser.add_argument("--list-fields", action="store_true", help="show fields with usable inputs")
    args = parser.parse_args(argv)

    if args.list_fields:
        for ref in discover_fields():
            years = cdl_available_years(ref)
            print(f"{ref.grower_slug:16} {ref.field_id:16} CDL years: {years or 'none'}")
        return 0

    ref = resolve_field(args.field_id)
    boundary = load_boundary(ref)
    available = cdl_available_years(ref)
    if not available:
        raise SystemExit(f"No CDL composition table covers {ref.field_id}")

    if args.all_years:
        years = available
    elif args.year:
        if args.year not in available:
            raise SystemExit(f"{args.year} is outside the CDL window for {ref.field_id}: {available}")
        years = [args.year]
    else:
        years = [available[-1]]

    print(f"Field:   {ref.label}")
    print(f"Acres:   {ref.acres:.1f}")
    print(f"Years:   {years}")
    print(f"Output:  {OUT_ROOT}")

    # One climatology per field so every year is read against the same baseline.
    daily_by_year = {year: weather.load_daily(ref, year) for year in available}
    reference = weather.climate_reference(daily_by_year)

    summaries = []
    for year in years:
        result = _build_year(ref, boundary, year, reference)
        summaries.append(result["summary"])
        write_table(result["scenes"], f"{ref.field_id}_{year}_ndvi_scenes.csv")
        write_table(result["daily"], f"{ref.field_id}_{year}_weather_daily.csv")
        write_table(result["events"], f"{ref.field_id}_{year}_events.csv")
        print(
            f"  {year}  {result['summary']['crop']:9} "
            f"{result['summary']['precip_mm']:6.0f} mm  "
            f"{result['summary']['gdd_total']:5.0f} GDD  "
            f"{result['summary']['scene_count']} scenes  -> {result['figure'].name}"
        )

    write_table(pd.DataFrame(summaries), f"{ref.field_id}_season_summary.csv")
    print(f"\nSummary: {OUT_ROOT / 'tables' / (ref.field_id + '_season_summary.csv')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

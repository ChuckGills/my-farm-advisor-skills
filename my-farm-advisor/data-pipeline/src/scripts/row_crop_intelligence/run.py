#!/usr/bin/env python3
"""CLI: build the row-crop intelligence tables the dashboard reads.

    export DATA_PIPELINE_DATA_ROOT=/path/to/runtime
    cd "$DATA_PIPELINE_DATA_ROOT/data-pipeline/src"
    python scripts/row_crop_intelligence/run.py --all
    python scripts/row_crop_intelligence/run.py --all --force-panel
    python scripts/row_crop_intelligence/run.py --market-only

Outputs land in ``$DATA_PIPELINE_DATA_ROOT/data-pipeline/dashboard/row-crop-intelligence/``:

    tables/field_season_metrics.csv   field-year NDVI + weather + norms
    tables/field_profile.csv          one row per field
    tables/soil_scores.csv            SSURGO resilience score + components
    tables/field_risk.csv             supply risk per field-year
    tables/state_year_summary.csv     acreage-weighted state view
    tables/panel_year_summary.csv     panel-level view by year
    tables/market_*.csv               board metrics, seasonality, ratios
    tables/nass_*.csv                 official condition and production
    logs/build_manifest.json          run record
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from row_crop_intelligence import market, nass, panel, risk, soil  # noqa: E402
from row_crop_intelligence.common import YEARS, ensure_dirs, read_table, write_json  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build row-crop intelligence tables")
    parser.add_argument("--years", default=",".join(str(y) for y in YEARS))
    parser.add_argument("--all", action="store_true", help="Build every table set")
    parser.add_argument("--panel-only", action="store_true")
    parser.add_argument("--market-only", action="store_true")
    parser.add_argument("--force-panel", action="store_true", help="Recompute every field-year")
    parser.add_argument("--workers", type=int, default=4, help="Parallel field-year readers")
    args = parser.parse_args(argv)

    years = tuple(int(y) for y in args.years.split(",") if y.strip())
    ensure_dirs()
    started = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    summary: dict[str, object] = {"years": list(years), "started_at": started}

    do_panel = args.all or args.panel_only or not args.market_only
    do_market = args.all or args.market_only or not args.panel_only

    if do_panel:
        print("\n[1/4] Field-season panel (Sentinel NDVI + weather)")
        panel_frame = panel.build(
            years=years, force=args.force_panel, workers=max(1, args.workers)
        )
        summary["panel_rows"] = int(len(panel_frame))
        summary["panel_fields"] = int(panel_frame["field_id"].nunique())

        print("\n[2/4] Soil resilience scores (SSURGO)")
        soil_frame = soil.build()
        summary["soil_fields"] = int(len(soil_frame))

        print("\n[3/4] Supply risk index")
        risk_frame = risk.build(panel_frame, soil_frame)
        summary["risk_rows"] = int(len(risk_frame))
        summary["risk_latest_mean"] = float(
            risk_frame[risk_frame["year"] == risk_frame["year"].max()]["risk_score"].mean()
        )

        print("\n[4/4] NASS condition and production")
        nass.build()
        panel_frame = read_table("field_season_metrics.csv")

    if do_market:
        print("\nBoard metrics (futures)")
        if not do_panel:
            panel_frame = read_table("field_season_metrics.csv")
        market.build(panel_frame, years)

    summary["finished_at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    write_json(summary, "build_manifest.json")
    print(f"\nDone. Tables in dashboard/row-crop-intelligence/tables")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

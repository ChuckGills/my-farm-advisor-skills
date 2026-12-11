# Row Crop Intelligence Dashboard

A grower-level, US-wide soybean-belt panel read from a commodities-trading desk:
100 sampled fields across nine Midwest states, Sentinel-2 NDVI and NASA POWER
weather for five seasons, SSURGO soil resilience, USDA NASS condition and
production, and the CBOT front-month board — in one Streamlit app.

This subtree is the final-project deliverable. It sits inside the
`my-farm-advisor` skill and reuses the canonical farm pipeline for every field;
it does not re-implement field ingest, NDVI masking, or weather sampling.

## What it answers

- Where in the belt is the physical crop signal weak, and by how much?
- Is that weakness water, heat, soil, or canopy — and how does it compare with
  each field's own five-year normal?
- What is the board doing at the same time, and does the field signal agree?
- Which states and fields carry the most supply risk going into the next
  marketing window?

## The panel

| | |
|---|---|
| States | IA, IL, IN, MN, MO, NE, OH, SD, WI |
| Fields | 100 USDA CSB soybean fields, 40–1,000 acres |
| Allocation | Proportional to NASS 2025 soybean area planted, largest remainder |
| Counties | Top five soybean counties per state, proportional within state |
| Seasons | 2021–2025 |
| Sampling | Seeded RNG (42); full draw recorded in `panel_sample.json` |

Fields come from the USDA NASS Crop Sequence Boundaries product via the FIBOA
GeoParquet collection. The grower is `us-soy-panel`, with one farm per state, so
"all fields for a grower" is a real query rather than a single demo farm.

## Pages

| Page | Content |
|---|---|
| Overview | KPI strip (fields, acres, risk, condition, soy/corn, crush), risk-by-season bars with the NDVI panel below, acres by band, written read |
| Panel map | State outlines, field polygons, and a centroid dot per field, colored by risk / NDVI / soil / rainfall anomaly, colour key, state filter, top-risk table |
| Crop health | Season NDVI curve with a 10th–90th percentile band, peak-window NDVI by season, vigor vs rainfall, state×season heatmap |
| Weather | Cumulative GDD by season, rainfall as % of normal, heat and dry-spell bars, field stress cloud |
| Soil | Resilience distribution, organic matter vs water capacity, panel-mean component scores, method table |
| Market | Board snapshot, five-year front-month closes, month-of-year seasonality, soy/corn ratio, board crush, field signal vs board, NASS condition, state production |
| Methods | Index definitions, deliberate limits, build manifest |

## Figures

![Supply risk map of the 100-field panel](figures/panel_risk_map.png)

![Season signal and board](figures/season_signal.png)

![Market board](figures/market_board.png)

## Quick start

From the repository checkout, with an existing runtime:

```bash
export DATA_PIPELINE_DATA_ROOT=/absolute/path/to/my-farm-advisor-runtime
"$DATA_PIPELINE_DATA_ROOT/data-pipeline/.venv/bin/streamlit" run \
  my-farm-advisor/dashboard/row-crop-intelligence/app/app.py
```

From an empty runtime, the full build is in [`GUIDE.md`](GUIDE.md):
futures + NASS ingest, panel bootstrap, per-state farm pipelines, table build,
figures, then the app.

## Runtime locations

Everything generated lives outside Git:

```
$DATA_PIPELINE_DATA_ROOT/data-pipeline/
├── growers/us-soy-panel/
│   ├── grower.json
│   ├── manifests/panel_sample.json
│   └── farms/us-soy-panel-<state>/
│       ├── boundary/field_boundaries.geojson
│       ├── fields/<field>/boundary|satellite|weather/
│       └── derived/tables/
├── shared/
│   ├── futures/            prices_daily.csv, metadata.json, manifest.json
│   ├── nass/               condition and annual state tables
│   └── panel_cache/        cached CSB county candidate scans
└── dashboard/row-crop-intelligence/
    ├── tables/             analysis-ready CSVs (see GUIDE.md)
    ├── figures/            rendered PNGs
    └── logs/build_manifest.json
```

Only the three reviewed PNGs and this documentation are committed.

## Dependencies

Python 3.11+ with the data-pipeline stack (`geopandas`, `rasterio`, `xarray`,
`pyarrow`, `matplotlib`) plus the dashboard extras, now pinned in
[`../../data-pipeline/requirements.txt`](../../data-pipeline/requirements.txt):

- `streamlit>=1.40`
- `plotly>=5.20`
- `pydeck>=0.9`

The installer creates the runtime venv and installs that file; no separate
dashboard environment is needed.

## Code map

| Path | Role |
|---|---|
| `app/app.py` | Streamlit pages and charts |
| `app/data.py` | Runtime table and boundary loaders, cached |
| `../../data-pipeline/src/scripts/row_crop_intelligence/` | Table builders: panel, soil, risk, market, NASS, figures |
| `../../data-pipeline/src/scripts/ingest/bootstrap_us_soybean_panel.py` | 100-field sampler |
| `../../data-pipeline/src/scripts/ingest/download_futures_prices.py` | Yahoo front-month pull |
| `../../data-pipeline/src/scripts/ingest/download_nass_stats.py` | NASS condition and production pull |

## Documentation

- [`GUIDE.md`](GUIDE.md) — full runbook and troubleshooting
- [`PROVENANCE.md`](PROVENANCE.md) — sources, index definitions, limits
- [`SUPPLEMENTARY_DASHBOARD_INFO.md`](SUPPLEMENTARY_DASHBOARD_INFO.md) —
  project write-up required by the brief: overview, datasets, dashboard
  explanation, interpretation, AI usage

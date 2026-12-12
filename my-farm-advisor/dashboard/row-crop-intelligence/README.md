# Row Crop Intelligence Dashboard

A grower-level, US-wide read from a commodities-trading desk: **two 180-field
panels** — one soybean, one corn — across nine Midwest states, with Sentinel-2
NDVI and NASA POWER weather for five seasons, SSURGO soil resilience, USDA NASS
condition and production, and the CBOT front-month board in one Streamlit app.

This subtree is the final-project deliverable. It sits inside the
`my-farm-advisor` skill and reuses the canonical farm pipeline for every field;
it does not re-implement field ingest, NDVI masking, or weather sampling.

## What it answers

- Where in the belt is the physical crop signal weak, and by how much?
- Is that weakness water, heat, soil, or canopy — and how does it compare with
  each field's own five-year normal?
- Does the soybean panel and the corn panel tell the same story on the same
  nine states, or does the risk sit in one crop?
- What is the board doing at the same time, and does the field signal agree?
- Which states and fields carry the most supply risk going into the next
  marketing window?

## The panels

Both panels use the same sampler, the same nine states, the same seasons, and
the same risk and soil formulas, so switching panels is a like-for-like
comparison rather than two differently built samples.

| | Soybean panel | Corn panel |
|---|---|---|
| Grower | `us-soy-panel` | `us-corn-panel` |
| Fields | 180 USDA CSB soybean fields, 40–1,000 acres | 180 USDA CSB corn fields, 40–1,000 acres |
| Acres | 16,450 | 17,900 |
| Crop filter | CSB label contains `soybean` | CSB label is exactly `Corn` (field corn only) |
| Allocation | 1 field per NASS ag district, remainder by district production | same rule |
| Districts | 76 soybean districts across the nine states | 79 corn districts |
| States | IA, IL, IN, MN, MO, NE, OH, SD, WI | same nine |
| Seasons | 2021–2025 | 2021–2025 |
| Sampling | Seeded RNG (42); full draw in `panel_sample.json` | same seed and size band |

Fields come from the USDA NASS Crop Sequence Boundaries product via the FIBOA
GeoParquet collection. Each grower holds one farm per state, so "all fields for
a grower" is a real query rather than a single demo farm. Two full-design
details worth knowing:

- **Every NASS ag district is represented.** The frame is the agricultural
  district geography (the same districts NASS reports production for), the floor
  is one field per district, and the remaining fields are weighted by district
  production. Quick Stats only publishes district rows for Census of
  Agriculture years, so the weights are the 2019 census vintage while district
  membership comes from the 2025 county rows. `panel_sample.json` records the
  weight, basis, and county source for every district.
- **Rotation is real.** Corn and soybean fields alternate in the CSB rotation,
  so a "corn field" is corn ground, not ground that only ever grew corn. CDL
  assigns the season-by-season crop used in every chart.

## Pages

The sidebar switches **panel** (Soybeans / Corn) and season; every page follows
the selection. The three demo growers in the runtime are hidden from the app.

| Page | Content |
|---|---|
| Overview | KPI cards (fields, acres, risk, condition, soy/corn, crush, board prices), risk-by-season bars with the NDVI panel below, acres by band, written read |
| Panel map | State outlines, field polygons, and a centroid dot per field, colored by risk / NDVI / soil / rainfall anomaly, colour key, top-risk table |
| Crop health | Season NDVI curve with a 10th–90th percentile band, peak-window NDVI by season, vigor vs rainfall, state×season heatmap |
| Weather | Cumulative GDD by season, rainfall as % of normal, heat and dry-spell bars, field stress cloud |
| Soil | Resilience distribution, organic matter vs water capacity, panel-mean component scores, method table |
| Market | Board snapshot led by the selected panel's crop, five-year front-month closes, month-of-year seasonality, soy/corn ratio, board crush, field signal vs board, NASS condition, state production |
| Methods | Index definitions, the two-panel design record, deliberate limits, build manifest |

## Figures

Soybean panel:

![Supply risk map of the soybean panel](figures/panel_risk_map.png)

![Season signal and board, soybean panel](figures/season_signal.png)

Corn panel:

![Supply risk map of the corn panel](figures/corn_panel_risk_map.png)

![Season signal and board, corn panel](figures/corn_season_signal.png)

Both panels on shared axes:

![Soybean and corn risk and canopy side by side](figures/panel_compare.png)

Market board (national, shared by both panels):

![Market board](figures/market_board.png)

## Quick start

From the repository checkout, with an existing runtime:

```bash
export DATA_PIPELINE_DATA_ROOT=/absolute/path/to/my-farm-advisor-runtime
cd my-farm-advisor/dashboard/row-crop-intelligence/app
"$DATA_PIPELINE_DATA_ROOT/data-pipeline/.venv/bin/streamlit" run app.py
```

Run from the `app/` directory: Streamlit reads `.streamlit/config.toml` from the
working directory, and that file carries the dashboard theme.

From an empty runtime, the full build is in [`GUIDE.md`](GUIDE.md):
futures + NASS ingest, panel bootstrap for both crops, per-state farm pipelines,
table build, figures, then the app.

## Runtime locations

Everything generated lives outside Git:

```
$DATA_PIPELINE_DATA_ROOT/data-pipeline/
├── growers/us-soy-panel/            soybean panel, one farm per state
├── growers/us-corn-panel/           corn panel, one farm per state
│   ├── grower.json
│   ├── manifests/panel_sample.json  states, counties, seed, crop filter
│   └── farms/<grower>-<state>/
│       ├── boundary/field_boundaries.geojson
│       ├── fields/<field>/boundary|satellite|weather/
│       └── derived/tables/
├── shared/
│   ├── futures/            prices_daily.csv, metadata.json, manifest.json
│   ├── nass/               condition and annual state tables
│   └── panel_cache/        cached CSB county scans, keyed by crop + county
└── dashboard/row-crop-intelligence/
    ├── tables/             analysis-ready CSVs (see GUIDE.md)
    ├── figures/            rendered PNGs
    └── logs/build_manifest.json
```

Only the six reviewed PNGs and this documentation are committed.

## Dependencies

Python 3.11+ with the data-pipeline stack (`geopandas`, `rasterio`, `xarray`,
`pyarrow`, `matplotlib`) plus the dashboard extras, pinned in
[`../../data-pipeline/requirements.txt`](../../data-pipeline/requirements.txt):

- `streamlit>=1.60` — also ships the `developing-with-streamlit` agent skill
  this dashboard was restyled against
- `plotly>=5.20`
- `pydeck>=0.9`

The installer creates the runtime venv and installs that file; no separate
dashboard environment is needed.

## Code map

| Path | Role |
|---|---|
| `app/app.py` | Streamlit pages, charts, panel selector |
| `app/data.py` | Runtime table, boundary, and panel-design loaders, cached |
| `app/.streamlit/config.toml` | Dashboard theme |
| `../../data-pipeline/src/scripts/row_crop_intelligence/` | Table builders: panel, soil, risk, market, NASS, figures |
| `../../data-pipeline/src/scripts/ingest/bootstrap_us_crop_panel.py` | Crop-agnostic district-stratified panel sampler |
| `../../data-pipeline/src/scripts/ingest/download_nass_district_stats.py` | NASS ag-district and county crop stats pull |
| `../../data-pipeline/src/scripts/ingest/download_futures_prices.py` | Yahoo front-month pull |
| `../../data-pipeline/src/scripts/ingest/download_nass_stats.py` | NASS condition and production pull |

## Documentation

- [`GUIDE.md`](GUIDE.md) — full runbook and troubleshooting
- [`PROVENANCE.md`](PROVENANCE.md) — sources, index definitions, limits
- [`SUPPLEMENTARY_DASHBOARD_INFO.md`](SUPPLEMENTARY_DASHBOARD_INFO.md) —
  project write-up required by the brief: overview, datasets, dashboard
  explanation, interpretation, AI usage

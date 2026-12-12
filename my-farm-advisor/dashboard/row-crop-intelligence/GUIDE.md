# Row Crop Intelligence: runbook

Full build path from an empty runtime to a running dashboard. Every command is
run from the runtime source copy, not the checkout:

```bash
export DATA_PIPELINE_DATA_ROOT=/absolute/path/to/my-farm-advisor-runtime
cd "$DATA_PIPELINE_DATA_ROOT/data-pipeline/src"
PY="$DATA_PIPELINE_DATA_ROOT/data-pipeline/.venv/bin/python"
```

If the runtime does not exist yet, install it first from the checkout:

```bash
export DATA_PIPELINE_DATA_ROOT=/absolute/path/to/my-farm-advisor-runtime
cd my-farm-advisor/data-pipeline
./scripts/install.sh
```

The installer copies `src/` into the runtime and installs
`requirements.txt`, which now includes Streamlit, Plotly, and pydeck.

## 1. Market and USDA layers (shared, one pull)

```bash
"$PY" scripts/ingest/download_futures_prices.py --range 10y
NASS_API_KEY=... "$PY" scripts/ingest/download_nass_stats.py --start-year 2021 --end-year 2026
```

Outputs:

| Path | Contents |
|---|---|
| `shared/futures/prices_daily.csv` | 15k daily bars, six continuous front-month symbols |
| `shared/futures/metadata.json` | symbol map, units, contract specs, pull time |
| `shared/nass/nass_condition_weekly.csv` | state weekly condition ratings |
| `shared/nass/nass_state_annual.csv` | state yield, production, planted and harvested acres |

`NASS_API_KEY` is required for the NASS pull and must never be committed. The
futures pull is keyless but unofficial; it is continuous front-month only.

## 2. Sample the two 100-field panels

One sampler builds both panels; `--crop` picks the crop, grower slug, NASS
commodity, and CSB label filter.

```bash
NASS_API_KEY=... "$PY" scripts/ingest/bootstrap_us_crop_panel.py \
  --crop soybean --field-count 100 --counties-per-state 5 --workers 4

NASS_API_KEY=... "$PY" scripts/ingest/bootstrap_us_crop_panel.py \
  --crop corn --field-count 100 --counties-per-state 5 --workers 4
```

Each run writes one grower (`us-soy-panel`, `us-corn-panel`) with one farm per
state. Sampling is deterministic (seed 42) and documented in the grower's
`manifests/panel_sample.json`: state allocation by NASS planted acres for the
crop, top counties per state, then a random draw of USDA CSB polygons between 40
and 1,000 acres. Corn requires the exact CSB label `Corn` so popcorn and sweet
corn are excluded; soybeans keeps the substring match so double-cropped ground
counts.

State allocation reads the cached `shared/nass/nass_state_annual.csv`, so it
costs no API calls. County allocation uses Quick Stats and needs
`NASS_API_KEY`; without a key, `--county-source panel` reuses the soybean
panel's county frame and records that choice in `panel_sample.json`.

County candidate scans are cached under `shared/panel_cache/` as
`csb_<crop>_<state>_<fips>.geojson`, so a corn run never silently reuses
soybean candidates. The original crop-agnostic soybean cache is still read for
soybeans.

## 3. Run the farm pipeline per state farm

The panel reuses the canonical farm pipeline in a reduced mode: ingest plus
NDVI composites, no DEM terrain, no posters, cards, or farm reports.

```bash
for grower in us-soy-panel us-corn-panel; do
  for state in ia il in mn mo ne oh sd wi; do
    "$PY" scripts/run_farm_pipeline.py \
      --grower-slug "$grower" \
      --farm-slug "$grower-$state" \
      --farm-name "${state^^} Panel" \
      --core-only --skip-dem-terrain \
      --cdl-latest-year 2025 --cdl-window-years 5 &
  done
  wait
done
```

Expect roughly 10 fields per state farm. Each farm gets boundary files,
per-field NASA POWER weather, SSURGO soil tables, CDL history, and Sentinel-2
NDVI scenes.

Keep at most five or six farms in flight: each one runs several raster readers,
so nine at once will thrash a laptop. Drop the `&` and loop in batches on a small
machine.

If a state farm ends with `0 soil records`, the SSURGO spatial join timed out.
Rerun just the soil step for that farm:

```bash
AG_GROWER_SLUG=us-soy-panel AG_FARM_SLUG=us-soy-panel-oh \
AG_FARM_NAME="OH Soybean Panel" "$PY" scripts/ingest/download_soil.py
```

## 4. Build the dashboard tables

```bash
"$PY" scripts/row_crop_intelligence/run.py --all
```

Tables land in `$DATA_PIPELINE_DATA_ROOT/data-pipeline/dashboard/row-crop-intelligence/tables/`:

| Table | Grain |
|---|---|
| `field_season_metrics.csv` | field-year: NDVI shape, weather, norms, vigor percentile |
| `field_profile.csv` | field: latest season plus five-year means |
| `ndvi_scene_series.csv` | field-scene: date and NDVI |
| `weather_daily_panel.csv` | state-year-day: panel-average weather |
| `soil_scores.csv` | field: Soil Resilience Score and components |
| `field_risk.csv` | field-year: Supply Risk Index and inputs |
| `state_year_summary.csv` | state-year: acreage-weighted view |
| `panel_year_summary.csv` | year: panel view |
| `field_risk_latest.csv` | field: latest-season risk |
| `market_*.csv` | board summary, ratios, seasonality, crop-year moves |
| `nass_*.csv` | condition index, state condition, latest production |

`--force-panel` recomputes every field-year instead of using the JSON cache in
`tables/cache/`.

## 5. Render the committed figures

```bash
"$PY" scripts/row_crop_intelligence/figures.py
```

Writes six reviewed PNGs to `dashboard/row-crop-intelligence/figures/` in the
runtime:

| File | Contents |
|---|---|
| `panel_risk_map.png` | soybean panel risk map |
| `season_signal.png` | soybean panel season signal and board |
| `corn_panel_risk_map.png` | corn panel risk map |
| `corn_season_signal.png` | corn panel season signal and board |
| `panel_compare.png` | both panels on shared risk and NDVI axes |
| `market_board.png` | national board, ratio, and crush |

Copy the reviewed PNGs into this skill subtree explicitly; the runtime is not
committed. Each render is re-reviewed against the five-point figure gate before
it lands in Git.

## 6. Launch the dashboard

From the repository checkout, with the runtime exported:

```bash
export DATA_PIPELINE_DATA_ROOT=/absolute/path/to/my-farm-advisor-runtime
cd my-farm-advisor/dashboard/row-crop-intelligence/app
streamlit run app.py
```

With the runtime interpreter:

```bash
export DATA_PIPELINE_DATA_ROOT=/absolute/path/to/my-farm-advisor-runtime
cd my-farm-advisor/dashboard/row-crop-intelligence/app
"$DATA_PIPELINE_DATA_ROOT/data-pipeline/.venv/bin/streamlit" run app.py
```

Launch from `app/` so Streamlit picks up `.streamlit/config.toml`; that file is
the dashboard theme, and running from the repo root silently falls back to the
default theme.

The app is a read-only viewer over the tables above. It does not download data
and does not recompute analytics; if a table is missing it tells you which
build command to run.

## 7. Validate

```bash
cd /path/to/repo
./scripts/validate.sh
```

The validator checks skill manifests, provenance, forbidden paths, and
markdown links. Figures added to this subtree must also pass the five-point
vision review in the root `CONTRIBUTING.md`.

## Troubleshooting

- **`DATA_PIPELINE_DATA_ROOT is not set`** — export it in the shell that
  launches Streamlit; the app refuses to guess a runtime.
- **Yahoo 429** — the futures puller uses the short `Mozilla/5.0` User-Agent
  and alternates `query1`/`query2`; a full browser string is rate limited.
- **NASS 401** — the key is missing or invalid. Get one at
  <https://quickstats.nass.usda.gov/api>.
- **Panel build skips field-years** — the farm pipeline has not finished for
  that field, or its Sentinel scenes failed the cloud mask. The build prints
  the reason per skip and keeps going.
- **Empty map** — the latest risk year has no rows for the selected grower;
  pick a season with data in the sidebar.

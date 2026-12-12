# Provenance: Row Crop Intelligence dashboard

Source, method, and limitation record for the final-project dashboard. It is the
audit trail for every number the app shows.

## Data sources

| Layer | Source | Access | Vintage / window | Notes |
|---|---|---|---|---|
| Field boundaries | USDA NASS Crop Sequence Boundaries (CSB), hosted as FIBOA GeoParquet | Keyless remote parquet, row-group pruned | CSB release read 2026-12 | 16.19M field polygons; 40–1,000 acre soybean- and corn-labelled fields sampled |
| County frame | Census TIGER/Line counties via shared geoadmin | Runtime shared layer | 2025 | Resolves NASS county names to geometry |
| Ag districts | USDA NASS Quick Stats `AGRICULTURAL DISTRICT` rows | `NASS_API_KEY`, cached to `shared/nass/` | Production 2019 (census vintage); county membership 2025 | One-field floor and production weights for the panel design |
| Field NDVI | Sentinel-2 L2A scenes, cloud-masked with the scene classification layer | Existing farm pipeline | 2021–2025 seasons | 21-day gap rule; polygon-buffered clip |
| Field weather | NASA POWER daily data | Existing farm pipeline (zarr store) | 2021–2025, 1 Apr–31 Oct | GDD base 10 °C cap 30 °C |
| Soil | USDA SSURGO via the farm pipeline | Existing runtime tables | current survey | Topsoil 0–30 cm, component-weighted |
| Crop rotation | USDA Cropland Data Layer | Existing shared rasters | 2021–2025 | Per-field crop and crop share |
| Futures | Yahoo Finance chart endpoint (unofficial) | Keyless HTTP | 10-year daily, through 2026-12-11 | Continuous front-month only |
| Condition and production | USDA NASS Quick Stats API | `NASS_API_KEY` environment variable | 2021–2026 | State level |

## Panel design

Both panels are stratified random samples, not convenience samples, built by
`scripts/ingest/bootstrap_us_crop_panel.py`:

1. Nine states: IA, IL, IN, MN, MO, NE, OH, SD, WI.
2. The frame is the **NASS agricultural-district geography**: 79 corn districts
   and 76 soybean districts across the nine states (the current county map's
   district set, derived from the 2025 county rows that carry `asd_code`).
3. Allocation: one field minimum per district, then the remaining fields split
   across districts proportional to NASS district production (bushels,
   largest-remainder rounding) to reach exactly 180 fields. District production
   is the 2019 Census-of-Agriculture vintage because Quick Stats does not
   publish the district geography for non-census years; corn silage rows (TONS)
   are dropped so only grain bushels count.
4. Within a district, the county with the most planted acres of the crop is the
   candidate source (falling back down the district's county list when a county
   is short). Districts that exist today but not in the 2019 table receive a
   share of NASS's "other districts, all counties" residual, or area × the
   state's census yield if there is no residual; the basis is recorded per
   district in the manifest.
5. Candidate fields are CSB polygons of 40–1,000 acres. Soybeans matches a
   label containing "soybean" (double-cropped ground counts); corn requires the
   exact label `Corn`, so popcorn and sweet corn are excluded.
6. Fields are drawn with `numpy` seeded RNG (seed 42), so each panel reproduces.

The full draw — district allocation, weights, basis, county source, field ids,
CSB ids, acreage — is written to `growers/<grower>/manifests/panel_sample.json`
in the runtime. The NASS inputs are cached in `shared/nass/` by
`download_nass_district_stats.py`.

The two panels share the nine states, the seasons, the seed, and the size band,
and the risk and soil formulas are identical. Switching panels in the app is
therefore a like-for-like comparison; it is still two samples, not a paired
field experiment.

## Tooling provenance

- **Streamlit.** The dashboard is restyled against the `developing-with-streamlit`
  agent skill that ships inside Streamlit itself from 1.60 (Apache-2.0, authored
  by Streamlit). The copy used here was read from the runtime's Streamlit 1.68
  package (`.agents/skills/developing-with-streamlit`) and installed at
  `~/.config/opencode/skills/developing-with-streamlit` for harness-wide use.
  It is an external development dependency, not vendored into this repository.
  Streamlit's earlier standalone `streamlit/agent-skills` repository is
  deprecated in favour of the bundled skill.
- **Figures.** Matplotlib only, with the dashboard palette; no plotting data is
  recomputed for a figure that the app does not also read.

## Derived metrics

### Peak-window NDVI

Mean of the three highest NDVI scenes in the season. The plain season mean is
diluted by April bare soil and October senescence, which makes a good field and
a poor field look alike; the peak window is closer to canopy performance.

### Supply Risk Index

```
risk = 100 × (0.40 × crop-health deficit
            + 0.35 × weather stress
            + 0.25 × soil vulnerability)
```

- **Crop-health deficit** = 1 − NDVI scaled 0–1 inside the same crop-year
  cohort (5th–95th percentile), so corn is never compared with soybeans.
- **Weather stress** = mean of a rainfall deficit (versus the field's own
  five-year normal), a heat-day load (days ≥ 35 °C), and a dry-spell load
  (longest run of days under 1 mm), each robust-scaled 0–1.
- **Soil vulnerability** = 1 − Soil Resilience Score / 100.
- Bands: Low < 35, Moderate 35–55, Elevated 55–75, High > 75.
- Panel and state values are acreage-weighted.

### Soil Resilience Score

Thickness-weighted over the 0–30 cm topsoil across SSURGO components:

| Component | Weight | Scoring |
|---|---|---|
| Organic matter | 28% | Piecewise to 5 % |
| Available water capacity | 24% | Piecewise 0.08–0.25 |
| Drainage class | 24% | Well drained 100, poorly drained 40, very poorly 20 |
| pH (1:1 water) | 14% | Optimum 6.0–7.0 |
| CEC | 10% | Piecewise 3–30 cmol/kg |

Slope and erosion are deliberately excluded because this build does not ingest
terrain. The score is inherent soil resilience, not erosion risk.

### Board metrics

- Continuous front-month closes for corn (`ZC=F`), Chicago wheat (`ZW=F`), KC
  wheat (`KE=F`), soybeans (`ZS=F`), soybean meal (`ZM=F`), and soybean oil
  (`ZL=F`).
- Soy/corn ratio and wheat/corn ratio.
- Board crush = `0.022 × meal ($/short ton) + 0.11 × oil (¢/lb) − beans (¢/bu)/100`,
  the standard 44 lb meal + 11 lb oil per bushel yield.
- 20-day realised volatility annualised with 252 trading days, and its
  five-year percentile.

## Known limitations

- **No forward curve.** The price feed is a continuous front-month series with
  unadjusted roll gaps. Basis, calendar spreads, and new-crop contracts are out
  of scope.
- **Unofficial price feed.** Yahoo is used because CME's public endpoints block
  this environment (HTTP 403). Verify against settlements before any trading
  use.
- **Five seasons.** Field-versus-board relationships are directional, not
  statistical. The dashboard says so on the page.
- **NDVI is not yield.** No yield model is fitted; NDVI ranks fields and dates
  stress windows.
- **No terrain.** Soil excludes slope and erosion; no DEM is ingested.
- **NASS revisions.** Annual tables are filtered to `reference_period == YEAR`
  in the canonical unit per statistic, then deduplicated with `max`, so
  forecast revisions do not double count.
- **Sampling frame.** CSB is a modelled field boundary product, not a grower's
  own FSA maps. Fields are real ground but the panel is a sample.

## Runtime outputs (not committed)

All generated data lives under
`${DATA_PIPELINE_DATA_ROOT}/data-pipeline/`:

- `growers/us-soy-panel/`, `growers/us-corn-panel/` — boundaries, per-field
  weather, soil, NDVI, manifests
- `shared/futures/`, `shared/nass/` — market and USDA pulls
- `dashboard/row-crop-intelligence/` — tables, figures, logs

Only the reviewed figures and documentation are copied into this subtree.

## Figure review

All six gallery PNGs are re-reviewed against the five-point gate in
`CONTRIBUTING.md` whenever a renderer changes: no empty or half-covered panels,
field-map frame rules, legend/colorbar semantics, and legibility at README size.
The verdict is recorded in the commit message.

# Provenance

## What this skill contains

Docs, a generator package, and five committed dashboard images for one field.
No downloaded rasters, no weather CSVs, and no third-party code are stored here.

| Item | Location | Origin |
|---|---|---|
| Generator package | `data-pipeline/src/scripts/eda/assignment3/` | Written for this repository |
| Committed dashboards | `eda/assignment-3-storylines/images/` | Generated from the runtime, copied once |
| Committed tables | `eda/assignment-3-storylines/tables/` | Generated from the runtime, copied once |
| Runtime outputs | `${DATA_PIPELINE_DATA_ROOT}/data-pipeline/eda/assignment-3/` | Generated locally, untracked |
| Docs | `eda/assignment-3-storylines/` | Written for this repository |

Package modules:

| Module | Responsibility |
|---|---|
| `common.py` | Runtime discovery, CDL crop-year lookup, season bounds, GDD, styling, file writes |
| `ndvi.py` | Sentinel scene table, SCL masking, gap intervals, observed runs |
| `weather.py` | Daily season slice, rain/GDD metrics, dry and wet spells, 5-year reference |
| `events.py` | Threshold detectors, callout ranking, one-sentence summary |
| `dashboard.py` | Four-panel figure, shared axis, annotations, side card, legend |
| `run.py` | CLI, year loop, CSV and PNG outputs |

## Upstream data sources

The generator does not download anything. It reads what the My Farm Advisor
data pipeline already produced for the selected field.

| Layer | Source | Produced by |
|---|---|---|
| Field boundary | OpenStreetMap / Overpass, `landuse=farmland`, clipped to county | `bootstrap_farm_from_county.py`, `download_boundaries.py` |
| NDVI scenes | Sentinel-2 L2A Surface Reflectance, 10 m bands B04/B08, plus the 20 m SCL layer | `download_satellite_imagery.py` |
| Daily weather | NASA POWER `T2M`, `T2M_MAX`, `T2M_MIN`, `PRECTOTCORR` | `download_weather.py` |
| Crop-year class | USDA NASS Cropland Data Layer | `download_cdl.py` |

The selected field is `osm-1539433115` in the
`ia-corn-grower/ia-corn-grower-iowa` farm. Its inputs live under
`${DATA_PIPELINE_DATA_ROOT}/data-pipeline/growers/ia-corn-grower/farms/ia-corn-grower-iowa/fields/osm-1539433115/`.

## Derived metrics

- **NDVI** - `(B08 - B04) / (B08 + B04)` from the staged L2A bands, masked by
  the scene SCL. Classes 0, 1, 3, 8, 9, 10, and 11 are excluded (defective,
  shadow, cloud, cirrus, snow). The field mean uses the remaining pixels.
- **Scene filter** - a scene is kept only when it falls inside 1 April –
  31 October and at least 30 % of the field pixels survived the mask. Dropped
  scenes stay in the scene CSV with a `drop_reason`.
- **Gap** - more than 21 days between two kept scenes. Gaps are shaded and the
  NDVI connector is dotted across them; the line is solid only inside a
  sampled stretch.
- **Precipitation** - `PRECTOTCORR` clipped at zero. Heavy day ≥ 25.4 mm
  (one inch). Dry day < 1 mm. Dry spell ≥ 14 consecutive dry days. Wet spell
  ≥ 50 mm over three days.
- **GDD** - daily `(Tmax + Tmin) / 2`, clipped to 10–30 °C, minus 10 °C,
  floored at zero, summed from 1 April. The cap keeps a 40 °C day from
  inflating the season.
- **Hot day** - `Tmax ≥ 35 °C`. **Frost night** - `Tmin ≤ 0 °C`.
- **NDVI peak** - highest field mean of the season. **NDVI dip** - a fall of at
  least 0.12 between two clear scenes after June. **NDVI jump** - a rise of at
  least 0.25 between two clear scenes.
- **GDD pace** - cumulative GDD on 1 August (day-of-year 213; 31 July in a leap
  year) minus the field's 2021–2025 mean cumulative GDD for the same day. The
  card always reports the signed difference; ±100 GDD is the anomaly threshold.
- **5-year reference** - mean cumulative GDD by day-of-year across the five
  CDL years for the same field. It is a same-field baseline, not a county
  normal.

## Generation record

- Generated: 2026-12-07.
- Runtime: `/home/coder/my-farm-advisor-runtime`.
- Interpreter: `/home/coder/my-farm-advisor-runtime/data-pipeline/.venv/bin/python`.
- Command:
  `python scripts/eda/assignment3/run.py --field-id osm-1539433115 --all-years`
- Inputs: 9 Sentinel scenes per year, 7 in-season after the season and cloud
  filters; daily weather complete for 1 April – 31 October in all five years.
- Outputs: five PNGs at 170 dpi (371–387 KB each), plus per-year scene,
  weather, and event CSVs and one season-summary CSV.

## Landsat note

The runtime also stages Landsat 8/9 NDVI. It was evaluated as a gap bridge and
not used. For this field the two sensors were not on a common scale: for
example, Landsat read 0.80 on 29 June 2022 while Sentinel read 0.62 on 20 July,
and similar offsets appear in other years. Plotting both would imply a
vegetation change that is really a sensor difference. The dashboard uses
Sentinel only and shows the unobserved periods as gaps.

## Committed artifacts

The assignment requires the dashboards in the repository, so the five PNGs and
two small summary CSVs are committed under `eda/assignment-3-storylines/`.
Everything else under `eda/assignment-3/` is runtime output and stays out of Git.

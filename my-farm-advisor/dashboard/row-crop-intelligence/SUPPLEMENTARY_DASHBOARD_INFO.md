# Supplementary Dashboard Info

Project write-up for the Row Crop Intelligence Data Dashboard, submitted as the
final project. It covers the project overview, the datasets, how the dashboard
works, the analytical interpretation, and how AI tools were used.

## 1. Project overview

The brief asked for an interactive dashboard built on real agricultural data,
covering exploratory charts, a geospatial map, a weather or climate view, and a
soil or sustainability metric, with a written interpretation.

I built it from a commodities trader's point of view. A trader watching the
corn, wheat, and soybean board needs a physical read on the crop before taking a
position: is the belt healthy, where is it stressed, and does the field-level
signal agree with the price action and the official USDA numbers?

The result is **Row Crop Intelligence**, a Streamlit dashboard over a
grower-level, US-wide soybean-belt panel:

- **100 real field boundaries** sampled across nine Midwest states (IA, IL, IN,
  MN, MO, NE, OH, SD, WI), stratified by NASS soybean area planted and drawn with
  a seeded RNG from the USDA Crop Sequence Boundaries product.
- **Five seasons (2021–2025)** of Sentinel-2 NDVI and NASA POWER weather per
  field, plus SSURGO soil properties and CDL crop history.
- **A market layer** from continuous front-month CBOT futures (corn, Chicago and
  KC wheat, soybeans, soybean meal, soybean oil) and USDA NASS state condition
  and production.
- **Two composite indices**: a Soil Resilience Score (0–100, absolute agronomic
  thresholds) and a Supply Risk Index (0–100, acreage-weighted across crop
  health, weather stress, and soil vulnerability).

The panel is deliberately grower-shaped: one grower (`us-soy-panel`) with one
farm per state, so the app can answer "show me all of this grower's fields" and
still roll up to a national view. The existing three demo growers in the runtime
remain selectable, which demonstrates the skill is reusable at grower level
rather than hard-wired to one farm.

Everything is reproducible from committed scripts. No raw data, rasters, or
generated tables are committed; the dashboard reads them from the runtime.

## 2. Dataset description

| Dataset | Source | Coverage | Role |
|---|---|---|---|
| Field boundaries | USDA NASS Crop Sequence Boundaries via the FIBOA GeoParquet collection (CC-BY-4.0 / USDA public) | 100 fields, 40–1,000 ac, soybean-labelled | The panel itself |
| Sentinel-2 NDVI | Copernicus Sentinel-2 L2A, cloud-masked with the scene classification layer | 2021–2025 seasons, 1 Apr–31 Oct | Canopy vigor |
| NASA POWER weather | NASA POWER daily data through the existing farm pipeline | 2021–2025, same season | Rainfall, GDD, heat, dry spells |
| SSURGO soil | USDA SSURGO via the farm pipeline | Current survey, 0–30 cm topsoil | Soil Resilience Score |
| Cropland Data Layer | USDA NASS CDL | 2021–2025 | Per-field crop and crop share |
| CBOT futures | Yahoo Finance chart endpoint (unofficial, keyless) | 10 years daily through 2026-12-11 | Board prices, ratios, crush |
| NASS condition and production | USDA NASS Quick Stats API | 2021–2026, state level | Official crop condition and supply |

Field weather and NDVI reuse the Assignment 3 readers, so the panel and the
single-field storylines cannot drift apart. The futures feed is continuous
front-month only: there is no delivery-month forward curve, and roll gaps are
not back-adjusted. That limitation is stated on the Market page and in
`PROVENANCE.md`.

NASS annual figures are filtered to final-year values in the canonical unit per
statistic (`ACRES`, `BU / ACRE`, `BU`) before deduplication, because Quick Stats
returns the same statistic several times for forecast revisions. Condition
ratings are weekly state percentages, converted to a good+excellent index and
weighted by planted acres.

## 3. Dashboard explanation

The app has seven pages, all driven by the sidebar grower and season selectors.

### Overview

Six headline KPIs — fields, acres, acreage-weighted supply risk, fields at
elevated or high risk, national corn good+excellent, and the soybean/corn ratio —
followed by the three board prices and the board crush margin. Two charts show
supply risk and peak-window NDVI by season, and acres by risk band. A short
written "read of the season" names the highest- and lowest-risk states, the
worst fields, and whether the board and the physical signal agree.

### Panel map

State outlines, every field polygon, and a dot at each field centroid, colored
by a metric the user picks: supply risk, peak-window NDVI, soil resilience, or
rainfall versus the field's own five-year normal. A 200-acre field is about a
pixel wide at belt scale, so the dot carries the color and the polygon shows
the real footprint when you zoom in. A colour key under the map uses the same
ramp as the dots. State filter, hover detail, and a top-15 highest-risk field
table. This is the required geospatial map and the main "where" view.

### Crop health

The season NDVI curve with the 10th–90th percentile band across fields,
peak-window NDVI
by season as a box plot, a vigor-versus-rainfall scatter sized by acres, and a
state × season heatmap. The band is important: a single mean curve hides how
wide the panel is.

### Weather

Cumulative GDD by season for the selected state, rainfall as a percentage of
each field's own normal, grouped bars for heat days and longest dry spell, and a
field-level stress cloud. This is the required weather/climate view.

### Soil

The Soil Resilience Score distribution, organic matter against available water
capacity colored by drainage class, the panel-mean score per component with its
10th–90th percentile range, and the weighting table. This is the required
soil/sustainability metric. Slope and erosion are excluded because terrain is
not ingested; the score measures inherent soil resilience and says so.

### Market

A board snapshot with 30-day changes and volatility percentiles, five years of
front-month closes, month-of-year average returns, the soybean/corn ratio, the
board crush margin, a scatter of acreage-weighted field vigor against the
May–October board change for each crop-season, and the USDA condition index
beside the latest state production snapshot.

### Methods

Index definitions, weights, the deliberate limits, and the build manifest with
row counts and timestamps.

### Interactivity

Grower and season selectors, a metric selector and state multiselect on the map,
state and crop filters on crop health, a state selector on weather, hover
tooltips on every chart, and sortable data tables. These cover the optional
stretch goals for filters and time-series interactivity.

## 4. Analytical interpretation

The panel is 100 fields and 10,919 acres across nine states that together hold
about two-thirds of US planted corn and soybean acres (68% of corn, 66% of
soybeans, from the NASS state snapshot). It is a physical read on the belt, not
a probability sample, so I read it as a set of field-level observations that
should agree with the official numbers rather than replace them.

### The 2025 season is a weather reprieve, not a canopy recovery

| Season | Supply risk | Peak NDVI | Rain (% normal) | Days ≥ 35 °C | Longest dry spell | Elevated + high |
|---|---|---|---|---|---|---|
| 2021 | 35.9 | 0.69 | 107 | 7.4 | 12.7 | 13 |
| 2022 | 36.8 | 0.53 | 90 | 8.0 | 15.4 | 10 |
| 2023 | 37.5 | 0.52 | 85 | 8.9 | 15.6 | 12 |
| 2024 | 38.4 | 0.49 | 105 | 5.5 | 25.5 | 16 |
| 2025 | 32.7 | 0.49 | 112 | 2.5 | 15.2 | 4 |

2025 is the lowest-risk season in the five-year window: 32.7 against 38.4 in
2024, and only four fields in the elevated band with none in high. The
decomposition says why. Weather stress fell from 0.43 to 0.25 while soil
vulnerability was flat at 0.25 and the crop-health leg actually rose from 0.42 to
0.49. The panel got a cool, wet summer — 2.5 hot days against 8.9 in 2023 and
112% of normal rainfall — and it did not get a better canopy. Peak-window NDVI
was 0.49, the same as 2024 and below every other season.

That distinction matters for a trader: the index is telling you the risk was
*not realised* this year, not that the crop is stronger. If 2026 returns to a
2023-style summer (85% of normal rain, nine hot days), the same fields would
price back near 37–38 on this index. The 2025 number is a reprieve with an
expiry date, not a new baseline.

### The risk is in the northwest, and it is a canopy problem

| State | Supply risk | Peak NDVI | Rain (% normal) | Days ≥ 35 °C | Acres |
|---|---|---|---|---|---|
| SD | 47.7 | 0.42 | 118 | 3.6 | 934 |
| MN | 44.2 | 0.39 | 108 | 0.4 | 1,448 |
| OH | 40.9 | 0.46 | 106 | 0.4 | 735 |
| MO | 39.2 | 0.50 | 118 | 7.2 | 860 |
| IA | 28.9 | 0.50 | 130 | 2.3 | 2,198 |
| IL | 27.9 | 0.52 | 91 | 0.9 | 2,245 |
| IN | 27.1 | 0.52 | 106 | 0.1 | 1,149 |
| WI | 25.9 | 0.53 | 107 | 0.0 | 221 |
| NE | 19.3 | 0.59 | 126 | 8.7 | 1,130 |

The spread is not a water story. SD and MN carry the two highest risk scores
(47.7 and 44.2) on normal-to-above rainfall, and NE is the lowest-risk state
(19.3) while running the most hot days in the panel (8.7). The dividing line is
canopy: NDVI 0.39–0.42 in MN and SD against 0.59 in NE, with a 21-day mean dry
spell in SD doing the rest. The worst fields are consistent with that — a 113-acre
Missouri soybean field at 59.3, a 66-acre SD corn field at 56.9, and two MN
soybean fields at 56.8 and 55.9, all with peak NDVI of 0.28–0.41. On the other
side, the five lowest-risk fields are all in NE or IN at NDVI 0.56–0.66.

The acreage weighting is what makes this usable: 55 fields and 6,755 acres sit in
the low band, 41 fields and 3,803 acres in moderate, and only 4 fields and 362
acres in elevated. The stress is real but narrow, and it sits in the northwest
corner of the belt rather than across the Corn Belt.

### Soil is the quiet constraint

The Soil Resilience Score averages 75 (median 76, range 48–93). The components
explain the number: pH 92 and CEC 87 are strong, organic matter 79 and available
water capacity 69 are adequate, and drainage is the weak leg at 63. Sixty-one of
the 100 fields are somewhat poorly to very poorly drained (39 poorly, 10 very
poorly, 12 somewhat poorly). In a 112%-of-normal
year that is a waterlogging and denitrification exposure rather than a drought
one, and it is the same 2025 weather pattern that produced the low risk index —
the two readings are consistent, not contradictory. It also means the soil leg
will bite hardest in a wet spring, which is exactly when the board tends to
price a delayed planting story.

### The board agrees with the field on soybeans, and disagreed in three past seasons

Soybeans closed at 1,266 ¢/bu on 2026-12-11, the 56th percentile of the last five
years, up 23% year to date with 20-day volatility of 12.6% (15th percentile).
Corn is at 445 ¢ (36th percentile), Chicago wheat at 560 ¢ (31st), KC wheat at
610 ¢, meal at $343/ton, and oil at 57.7 ¢/lb. The soybean/corn ratio is 2.85,
well above the 2.4 acreage pivot, and the board crush is $1.22/bu — a healthy
margin that supports bean demand independent of the export book.

The field signal lines up with that in 2025: the soybean cohort ranked at the
52.8th vigor percentile and the May–October board rose 5.7%, while corn ranked
48.1 and the board fell 7.1%. Both agree, in opposite directions. The three
divergences in the panel are all the same shape — the canopy ranked at or above
median while the board fell (soybeans 2021 and 2023, corn 2022). In each case the
board was trading a national or macro story, not the belt canopy this panel
measures, which is the reason to keep the two views side by side instead of
blending them into one score.

### What I would do with this

For the next marketing window the physical read argues for soybean acres over
corn on price (2.85 ratio) and demand (crush at $1.22), with the caveat that the
soybean risk premium is thin: price is only mid-range for five years and
volatility is near the bottom of its range. The supply risk worth watching is
geographic, not aggregate — SD and MN canopy at NDVI 0.39–0.42 with a 21-day dry
spell in SD is the part of the belt that would turn a normal summer into a yield
cut. The aggregate index at 33 says the belt is fine; the map says where it is
not.

### Caveats

- NDVI is scene-sampled and cloud-masked; the 2021 level (0.69) is most likely a
  scene-sampling artifact, so the canopy leg is ranked within season and
  the year-to-year step should not be read as a trend.
- Five seasons and nine crop-seasons is a directional sample, not a statistical
  test. No significance is claimed for any divergence.
- NDVI is greenness, not yield. No yield model is fitted, and the index is a
  stress ranking, not a production forecast.
- Terrain is not ingested, so the soil score excludes slope and erosion.
- Futures are continuous front-month closes; roll gaps are not back-adjusted.
- The 100 fields are a seeded stratified sample of CSB fields labelled soybean,
  not a random sample of all Midwest cropland.

## 5. AI usage documentation

I used an AI coding agent (OpenCode) as a pair programmer throughout. The
division of work was deliberate: the agent wrote and refactored code and ran
commands; I chose the analysis, the data sources, the index definitions, and
verified every number against the underlying tables.

**Where AI helped**

- Scaffolding the ingest scripts for futures and NASS, including the retry and
  rate-limit handling (the short `Mozilla/5.0` User-Agent and the `query1` /
  `query2` fallback for Yahoo).
- Refactoring the CSB reader into reusable `open_source`,
  `select_row_groups`, and `read_fields_in_bbox` functions so the panel sampler
  could filter on crop label without duplicating the parquet pruning logic.
- Writing the panel, soil, risk, market, and NASS table builders, the Streamlit
  pages, and the figure renderer.
- Diagnosing data problems: NASS duplicate rows from forecast revisions, the
  CME 403 block, the Yahoo 429, and the CDL/weather window alignment.

**Where I overrode or verified the AI**

- The index weights, the risk bands, the peak-window NDVI choice, and the soil
  component weights are my calls, documented in `PROVENANCE.md`.
- I checked single field-year metrics against the Assignment 3 outputs (2022
  corn: 455 mm rain, 1,872 GDD, 7 scenes) before trusting the panel builder.
- I inspected every chart and figure and rejected layouts that hid the
  field-to-field spread or mixed categorical and continuous color scales.
- The AI does not have trading context; the interpretation and the "so what" on
  each page are mine.

**What is not AI-generated**

No synthetic data is used anywhere. Every field, scene, weather day, soil
property, price, and NASS statistic comes from the named public source and is
recorded with a pull timestamp in the runtime manifests.

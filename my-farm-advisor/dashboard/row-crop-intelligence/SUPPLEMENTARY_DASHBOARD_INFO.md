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

The result is **Row Crop Intelligence**, a Streamlit dashboard over two
grower-level, US-wide panels — one soybean, one corn:

- **Two 180-field panels** sampled across the same nine Midwest states (IA, IL,
  IN, MN, MO, NE, OH, SD, WI). The frame is the NASS agricultural-district
  geography: every district is guaranteed at least one field, and the remaining
  fields are weighted by district production. Fields are drawn with a seeded RNG
  from the USDA Crop Sequence Boundaries product.
- **Five seasons (2021–2025)** of Sentinel-2 NDVI and NASA POWER weather per
  field, plus SSURGO soil properties and CDL crop history.
- **A market layer** from continuous front-month CBOT futures (corn, Chicago and
  KC wheat, soybeans, soybean meal, soybean oil) and USDA NASS state condition
  and production.
- **Two composite indices**: a Soil Resilience Score (0–100, absolute agronomic
  thresholds) and a Supply Risk Index (0–100, acreage-weighted across crop
  health, weather stress, and soil vulnerability).

Each panel is deliberately grower-shaped: one grower (`us-soy-panel`,
`us-corn-panel`) with one farm per state, so the app can answer "show me all of
this grower's fields" and still roll up to a national view. The two panels share
the states, seasons, seed, size band, risk formula, and soil scoring, so the
panel selector compares two crops under one method. The three demo growers used
during development are archived outside the runtime `growers/` tree, and the app
uses a panel allowlist so only the two panel growers appear.

Everything is reproducible from committed scripts. No raw data, rasters, or
generated tables are committed; the dashboard reads them from the runtime.

## 2. Dataset description

| Dataset | Source | Coverage | Role |
|---|---|---|---|
| Field boundaries | USDA NASS Crop Sequence Boundaries via the FIBOA GeoParquet collection (CC-BY-4.0 / USDA public) | 2 × 180 fields, 40–1,000 ac, soybean- and corn-labelled | The panels themselves |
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

The app has seven pages, all driven by the sidebar panel (Soybeans / Corn) and
season selectors. Every page is scoped to the selected panel.

### Overview

KPI cards in three rows — panel size and supply risk; elevated/high field count,
national corn good+excellent, soybean/corn ratio, and board crush; then the three
board prices with 30-day deltas. Two charts show supply risk and peak-window NDVI
by season, and acres by risk band. A short written "read of the season" names
the highest- and lowest-risk states, the worst fields, and whether the board and
the physical signal agree.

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

A board snapshot with 30-day changes and volatility percentiles, ordered with the
selected panel's own crop first, five years of
front-month closes, month-of-year average returns, the soybean/corn ratio, the
board crush margin, a scatter of acreage-weighted field vigor against the
May–October board change for each crop-season, and the USDA condition index
beside the latest state production snapshot.

### Methods

Index definitions, weights, the selected panel's design record (states, districts,
field allocation, seed, crop filter, county-source rule), the deliberate limits,
and the build manifest with row counts and timestamps.

### Interactivity

Panel and season selectors, a metric selector and state multiselect on the map,
state and crop filters on crop health, a state selector on weather, hover
tooltips on every chart, and sortable data tables. These cover the optional
stretch goals for filters and time-series interactivity.

## 4. Analytical interpretation

The two panels are 180 fields each: 16,450 soybean acres and 17,900 corn acres
across nine states that produced about 76% of the 2025 US corn crop and 74% of
the soybean crop (NASS state production). Each panel is a district-stratified
sample — every NASS agricultural district in the nine states is represented, and
the rest of the fields follow district production — so the draw carries the
belt's geography rather than a few favoured counties. The two crops are
independent draws from the same districts, not paired fields on the same ground.
I read them as a set of field-level observations that should agree with the
official numbers rather than replace them.

### Corn got the easy year; soybeans did not

| Panel | Metric | 2021 | 2022 | 2023 | 2024 | 2025 |
|---|---|---|---|---|---|---|
| Soybean | Supply risk | 33.7 | 34.8 | 36.2 | 38.9 | 36.6 |
| Soybean | Peak NDVI | 0.70 | 0.53 | 0.52 | 0.51 | 0.49 |
| Soybean | Rain (% normal) | 106 | 88 | 86 | 108 | 113 |
| Soybean | Days ≥ 35 °C | 6.9 | 10.8 | 10.9 | 6.0 | 4.1 |
| Soybean | Elevated + high | 11 | 24 | 16 | 21 | 9 |
| Corn | Supply risk | 32.7 | 36.0 | 34.0 | 39.6 | 31.6 |
| Corn | Peak NDVI | 0.72 | 0.53 | 0.51 | 0.50 | 0.51 |
| Corn | Rain (% normal) | 105 | 88 | 87 | 107 | 113 |
| Corn | Days ≥ 35 °C | 7.4 | 12.5 | 11.5 | 6.6 | 4.6 |
| Corn | Elevated + high | 15 | 23 | 15 | 29 | 11 |

2024 is the high-risk season in both panels (38.9 soy, 39.6 corn): rainfall was
close to normal but heat and dry spells pushed weather stress to 0.46 in both.
2025 was cool and wet in both panels — 4.1 and 4.6 hot days, 113% of normal
rainfall — and weather stress fell to 0.26 (soy) and 0.27 (corn). Soil
vulnerability was flat at 0.25 and 0.23.

The panels part company on the crop-health leg. Corn's canopy deficit fell to
0.40, close to its five-year middle, so corn's acreage-weighted risk dropped to
31.6, the lowest season in the window. Soybean's canopy deficit rose to 0.53,
its worst of the five years, and soybean risk held at 36.6 — second only to
2024. On the same weather, the soybean canopy underperformed its own cohort
while corn held its line. That 5.0-point gap (36.6 against 31.6) is the largest
cross-crop difference in the window and the one result that does not fit a
simple "crops move together" read.

The 2023 season is the mirror image. Rain was 86–87% of normal and heat ran
10.9–11.5 days in both panels, yet corn risk was 34.0 against 36.2 for soybeans
mostly through the weather leg; the canopy deficits were close (0.32 corn,
0.37 soy). So the index is not telling one fixed crop story: corn's weak year
was heat-driven (2024), soybeans' weak year was canopy-driven (2025).

### The panels disagree about where the risk is

| State | Soy risk | Corn risk | Soy NDVI | Corn NDVI | Soy acres | Corn acres |
|---|---|---|---|---|---|---|
| SD | 54.6 | 41.1 | 0.40 | 0.46 | 1,617 | 1,624 |
| MN | 44.2 | 29.2 | 0.42 | 0.51 | 1,880 | 2,459 |
| WI | 39.6 | 29.5 | 0.46 | 0.51 | 937 | 726 |
| OH | 36.0 | 35.9 | 0.48 | 0.48 | 1,125 | 1,133 |
| IL | 36.0 | 30.8 | 0.49 | 0.50 | 2,625 | 2,695 |
| IA | 32.6 | 28.4 | 0.51 | 0.51 | 3,143 | 3,570 |
| IN | 31.6 | 30.6 | 0.51 | 0.51 | 1,999 | 1,515 |
| NE | 30.6 | 34.2 | 0.55 | 0.52 | 1,810 | 2,905 |
| MO | 28.0 | 27.1 | 0.57 | 0.57 | 1,315 | 1,272 |

Soybean risk is a northern story: SD at 54.6 on NDVI 0.40 and MN at 44.2 on
0.42, both wet in rainfall terms (117% and 116% of normal) but clearly behind
their own canopy norm. Corn risk is highest in SD (41.1) and OH (35.9), and its
low is IA at 28.4. The soybean panel's calmest states are MO (28.0, NDVI 0.57)
and NE (30.6, 0.55).

Minnesota is the largest cross-panel gap — soybean 44.2 against corn 29.2, NDVI
0.42 against 0.51. Part of that is crop, part is geography: the two panels draw
from different counties, because each district is represented by its
highest-acreage county for that crop. State comparisons are therefore geography
plus crop, not a controlled crop test.

The elevated band is where the risk sits. No field reaches the High band (>75)
in 2025, and the worst fields are South Dakota and Minnesota:

- Soybeans: a 51-acre South Dakota field at 65.5 (NDVI 0.31, soil 57.0), a
  346-acre South Dakota field at 63.1, and a 62-acre South Dakota field at 61.6.
- Corn: a 47-acre South Dakota field at 64.4, a 121-acre Minnesota field at 62.6
  (soil 49.8), and an 89-acre Missouri field at 60.1 (soil 55.5).

The band totals sharpen the comparison:

| Panel | Low | Moderate | Elevated | High |
|---|---|---|---|---|
| Soybean | 87 fields / 8,074 ac | 84 / 7,467 | 9 / 909 | 0 / 0 |
| Corn | 118 fields / 12,319 ac | 51 / 4,807 | 11 / 773 | 0 / 0 |

Corn has the lower mean (32.4 against 36.4) and 69% of its acreage in the Low
band against 49% for soybeans. The elevated tail is similar in size (11 fields
against 9) but soybeans carries twice as much acreage in the Moderate band. For a
desk that means the soybean book has more ground one bad week away from the next
band up.

### Soil is a shared constraint, and it is not what separates the crops

The Soil Resilience Score averages 75.5 (soy) and 75.7 (corn), with almost
identical components: organic matter 72.4/72.8, available water capacity
71.5/72.1, drainage 70.0/70.2, pH 91.4/90.8, CEC 85.2/84.7. Drainage is the weak
leg in both — 89 of 180 soybean fields and 78 of 180 corn fields are somewhat
poorly to very poorly drained. In a 113%-of-normal year that is waterlogging and
denitrification exposure rather than drought, and it is the same weather pattern
that kept corn's risk index low. The soil leg sets the floor for both crops; it
does not explain the 5-point gap.

### The board disagrees with both panels in 2025, and soybean acreage still wins on price

Soybeans closed at 1,266 ¢/bu on 2026-12-11, the 56th percentile of the last five
years, up 23% year to date with 20-day volatility of 12.6% (15th percentile).
Corn is at 445 ¢ (36th percentile), Chicago wheat at 560 ¢ (31st), KC wheat at
610 ¢, meal at $343/ton, and oil at 57.7 ¢/lb. The soybean/corn ratio is 2.85,
well above the 2.4 acreage pivot, and the board crush is $1.22/bu — a healthy
margin that supports bean demand independent of the export book.

The field signal agrees on soybeans and disagrees on corn. The soybean panel
ranked at the 50.5th vigor percentile while the May–October board rose 5.7%; the
corn panel ranked 50.4 while the corn board fell 7.1%.

What matters is how little the canopy percentile moves. Across the ten
panel-seasons it stays inside 48–51:

| Panel | 2021 | 2022 | 2023 | 2024 | 2025 |
|---|---|---|---|---|---|
| Soybean vigor percentile | 50.6 | 49.2 | 50.2 | 51.0 | 50.5 |
| Corn vigor percentile | 48.9 | 50.7 | 50.3 | 48.4 | 50.4 |
| Soybean May–Oct board | −20.8% | −15.9% | −11.5% | −15.0% | +5.7% |
| Corn May–Oct board | −22.4% | −14.9% | −25.1% | −7.3% | −7.1% |

In the same window the board moved between −25% and +6%. The field percentile
does not track that: it sits near the middle of its cohort every season, so the
above/below-median flag is close to a coin flip, and six of the ten seasons land
on opposite sides of the 50% / zero split. I report the flag rather than lean on
it — the substantive finding is that a 20-point board slide and a 2-point
yield-side index slide are not the same event.

That is the reason to keep the two views side by side instead of blending them
into one score: the board was trading national and macro stories, while the belt
canopy this panel measures stayed near its own median.

### What I would do with this

For the next marketing window the price still favours soybean acres: a 2.85
ratio, a $1.22 crush, and soybeans in the 56th percentile of five years against
corn's 36th. The physical case now argues the other way — corn at 31.6 against
soybeans at 36.6, with 69% of corn acreage in the Low band — so the acreage
argument rests on demand and the crush, not on corn being physically safer.

The risk worth hedging is geographic and differs by crop. Corn's exposure is
South Dakota and Ohio; the heart of the corn belt, IA and IL, sits at 28–31 with
NDVI 0.50–0.51. Soybean exposure is the northern tier — SD 54.6 and MN 44.2 on
NDVI 0.40–0.42 — on ground that got 116–117% of normal rain, which reads as
waterlogging and late canopy rather than drought. If I could only watch one
number it would be the elevated count and its acreage: 11 corn fields and 773
acres against 9 soybean fields and 909 acres.

The gap between field and board is the other thing to watch. The corn board fell
in all five seasons, while the corn panel's vigor percentile sat above median in
three of them. Either the board is pricing a large national crop the panel cannot
see at field scale, or the belt is stronger than the price implies. Both readings
are testable next season.

Finally, the 2025 reprieve is weather, not a stronger crop. Weather stress fell
by a third from 2024 in both panels while the canopy legs barely moved. A
normal-to-dry 2026 would put both panels back near their 2023–24 levels, and the
soybean canopy leg is already the weaker of the two.

### Caveats

- The two panels are independent draws, not paired fields. Each district is
  represented by its highest-acreage county for that crop, and corn and soybeans
  do not share those counties, so cross-crop state differences mix crop and field
  placement.
- The crop-health leg of the risk index is scored inside each crop-year cohort,
  so index levels are comparable in construction across crops but are not a yield
  contest between them.
- NDVI is scene-sampled and cloud-masked; the 2021 level (0.70 soybean, 0.72
  corn) is most likely a scene-sampling artifact, so the canopy leg is ranked
  within season and the year-to-year step should not be read as a trend.
- Five seasons and ten crop-seasons is a directional sample, not a statistical
  test. No significance is claimed for any divergence.
- NDVI is greenness, not yield. No yield model is fitted, and the index is a
  stress ranking, not a production forecast.
- Terrain is not ingested, so the soil score excludes slope and erosion.
- Futures are continuous front-month closes; roll gaps are not back-adjusted.
- The 360 fields are seeded district-stratified samples of CSB fields labelled
  soybean and corn, not random samples of all Midwest cropland. The one-field
  floor guarantees district coverage but over-weights the smallest districts
  relative to pure production weighting.

## 5. AI usage documentation

I used an AI coding agent (OpenCode) as a pair programmer throughout. The
division of work was deliberate: the agent wrote and refactored code and ran
commands; I chose the analysis, the data sources, the index definitions, and
verified every number against the underlying tables.

**Where AI helped**

- Finding and adopting the `developing-with-streamlit` agent skill that ships
  inside Streamlit 1.60+ (the standalone `streamlit/agent-skills` repository is
  deprecated), then applying its design, theme, layout, chart, data-display, and
  accessibility references to this app: native theme tokens instead of injected
  CSS, bordered KPI cards, responsive metric rows, and takeaway `alt=` names on
  every chart, map, and table.
- Generalising the soybean-only sampler into a crop-agnostic
  `bootstrap_us_crop_panel.py` so the corn panel is built by the same code path,
  including crop-specific cache keys, and rewriting its allocation around the
  NASS agricultural-district frame (one-field floor plus production weights) so
  every district is represented.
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
- I chose to keep Plotly for the map and chart stack rather than migrate the app
  to ECharts: the app is a set of existing scientific figures (heatmaps,
  box plots, pydeck layers), which is the documented fallback case for staying
  on the existing library.
- The AI does not have trading context; the interpretation and the "so what" on
  each page are mine.

**What is not AI-generated**

No synthetic data is used anywhere. Every field, scene, weather day, soil
property, price, and NASS statistic comes from the named public source and is
recorded with a pull timestamp in the runtime manifests.

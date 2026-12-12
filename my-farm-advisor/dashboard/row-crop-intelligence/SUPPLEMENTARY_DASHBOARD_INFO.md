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

- **Two 100-field panels** sampled across the same nine Midwest states (IA, IL,
  IN, MN, MO, NE, OH, SD, WI), each stratified by NASS planted acres for its crop
  and drawn with a seeded RNG from the USDA Crop Sequence Boundaries product.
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
panel selector compares two crops under one method. The three demo growers stay
in the runtime for regression checks but are hidden from the app.

Everything is reproducible from committed scripts. No raw data, rasters, or
generated tables are committed; the dashboard reads them from the runtime.

## 2. Dataset description

| Dataset | Source | Coverage | Role |
|---|---|---|---|
| Field boundaries | USDA NASS Crop Sequence Boundaries via the FIBOA GeoParquet collection (CC-BY-4.0 / USDA public) | 2 × 100 fields, 40–1,000 ac, soybean- and corn-labelled | The panels themselves |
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

Index definitions, weights, the selected panel's design record (states, counties,
seed, crop filter, county-source rule), the deliberate limits, and the build
manifest with row counts and timestamps.

### Interactivity

Panel and season selectors, a metric selector and state multiselect on the map,
state and crop filters on crop health, a state selector on weather, hover
tooltips on every chart, and sortable data tables. These cover the optional
stretch goals for filters and time-series interactivity.

## 4. Analytical interpretation

The two panels are 100 fields each: 10,919 soybean acres and 10,434 corn acres
across nine states that planted 78% of the 2026 US corn crop and 73% of the
soybean crop (NASS state snapshot). They are independent stratified draws from
the same counties, not paired fields on the same ground. I read them as a set of
field-level observations that should agree with the official numbers rather than
replace them.

### One weather story, two crops, and 2025 was the easy year

| Panel | Metric | 2021 | 2022 | 2023 | 2024 | 2025 |
|---|---|---|---|---|---|---|
| Soybean | Supply risk | 35.2 | 36.4 | 37.3 | 39.2 | 31.6 |
| Soybean | Peak NDVI | 0.69 | 0.53 | 0.52 | 0.49 | 0.49 |
| Soybean | Rain (% normal) | 107 | 90 | 85 | 105 | 112 |
| Soybean | Days ≥ 35 °C | 7.4 | 8.0 | 8.9 | 5.5 | 2.5 |
| Soybean | Elevated + high | 13 | 10 | 9 | 17 | 3 |
| Corn | Supply risk | 36.9 | 38.9 | 32.3 | 36.5 | 30.7 |
| Corn | Peak NDVI | 0.71 | 0.50 | 0.50 | 0.50 | 0.52 |
| Corn | Rain (% normal) | 104 | 90 | 86 | 107 | 114 |
| Corn | Days ≥ 35 °C | 9.2 | 11.5 | 10.5 | 6.1 | 3.2 |
| Corn | Elevated + high | 10 | 16 | 13 | 10 | 6 |

2025 is the lowest-risk season in both panels: 31.6 for soybeans against a 39.2
peak in 2024, and 30.7 for corn against 38.9 in 2022. The decomposition says
why. Weather stress fell to 0.24 (soy) and 0.25 (corn), while soil vulnerability
was flat at 0.23 and 0.22. Both panels got a cool, wet summer — 2.5 and 3.2 hot
days, 112% and 114% of normal rainfall — and neither got a dramatically better
canopy: soybean NDVI held at 0.49, corn rose only to 0.52 from 0.50.

So the 0.9-point gap between the panels in 2025 is canopy, not weather, and it is
small. Corn's crop-health deficit was 0.41 against 0.43 for soybeans, on
essentially the same weather. A sub-point difference is not a crop ranking. The
weather leg is the one that swings: both panels would give back most of the 2025
gain in a 2023-style summer, when weather stress was 0.41–0.42 against 0.24–0.25.
That took soybean risk to 37.3, but corn only to 32.3, because corn's canopy held
a 0.30 health deficit that year against 0.43 for soybeans.

2023 is the clearest crop split in the window. Rainfall was 85–86% of normal and
heat was 8.9–10.5 days in both panels, yet corn risk fell to 32.3 while soybean
risk rose to 37.3. The crop-health leg explains it: corn's canopy held a 0.30
deficit against its own cohort while soybeans sat at 0.43. Absolute NDVI was the
same 0.50–0.52. Because the health leg is scored inside each crop-year cohort,
that says corn held up relative to other corn, not that corn was greener than
soybeans.

### The panels disagree about where the risk is

| State | Soy risk | Corn risk | Soy NDVI | Corn NDVI | Soy acres | Corn acres |
|---|---|---|---|---|---|---|
| SD | 46.2 | 40.1 | 0.42 | 0.49 | 934 | 1,119 |
| MN | 43.8 | 29.3 | 0.39 | 0.50 | 1,447 | 1,464 |
| OH | 39.4 | 43.8 | 0.46 | 0.46 | 734 | 332 |
| MO | 38.1 | 36.9 | 0.50 | 0.49 | 859 | 583 |
| IA | 27.2 | 24.3 | 0.50 | 0.55 | 2,198 | 2,153 |
| IN | 26.9 | 30.1 | 0.52 | 0.52 | 1,148 | 629 |
| IL | 26.4 | 25.5 | 0.52 | 0.55 | 2,244 | 1,683 |
| WI | 24.4 | 30.3 | 0.53 | 0.52 | 221 | 506 |
| NE | 18.9 | 34.1 | 0.59 | 0.52 | 1,130 | 1,961 |

Soybean risk is a northwest story: SD at 46.2 and MN at 43.8 on NDVI 0.39–0.42,
with NE the low at 18.9 and NDVI 0.59. Corn risk is an eastern story: OH at 43.8,
then SD 40.1 and MO 36.9; its lows are IA 24.3 and IL 25.5 on NDVI 0.55.

The largest cross-panel disagreement is Minnesota — soybean risk 43.8 against
corn 29.3 — and the NDVI values (0.39 versus 0.50) show that it is field
placement, not crop physiology. The two panels sampled different fields inside
the same soybean-weighted counties. That caveat is literal in this build: with no
NASS county key configured, the corn panel reused the soybean panel's county
frame, so corn fields are not drawn from corn-weighted counties. State
comparisons are therefore geography plus crop, not a clean crop test.

The worst fields sit on the southern and western fringe of the belt, and both
panels name the same states. For soybeans: a 113-acre Missouri field at 58.2
(NDVI 0.34, soil 56.9), a 66-acre South Dakota corn field at 56.9, and a 44-acre
Minnesota soybean field at 56.8 (NDVI 0.28). For corn: a 41-acre Missouri field
at 61.6 (NDVI 0.36, soil 47.8, at the bottom of both panels), an 81-acre Missouri
field at 58.3, a 40-acre Minnesota alfalfa field at 57.8, and a 93-acre Ohio corn
field at 55.6.

The band totals sharpen the comparison:

| Panel | Low | Moderate | Elevated | High |
|---|---|---|---|---|
| Soybean | 60 fields / 7,269 ac | 37 / 3,427 | 3 / 224 | 0 / 0 |
| Corn | 59 fields / 6,684 ac | 35 / 3,344 | 6 / 406 | 0 / 0 |

Corn's mean is lower but its tail is fatter: twice as many elevated fields and
nearly twice the elevated acreage. For a desk, that distribution matters more
than the average.

### Soil is a shared constraint, and it is not what separates the crops

The Soil Resilience Score averages 75.1 (soy) and 76.5 (corn), with almost
identical components: organic matter 79/82, available water capacity 69/70,
drainage 63/65, pH 92/91, CEC 87/86. Drainage is the weak leg in both — 61 of 100
soybean fields and 55 of 100 corn fields are somewhat poorly to very poorly
drained. In a 112–114%-of-normal year that is waterlogging and denitrification
exposure rather than drought, and it is the same weather pattern that produced
the low risk index. The soil leg does not explain the gap between the crops; it
sets the floor for both.

### The board agrees with soybeans in 2025 and disagrees on corn

Soybeans closed at 1,266 ¢/bu on 2026-12-11, the 56th percentile of the last five
years, up 23% year to date with 20-day volatility of 12.6% (15th percentile).
Corn is at 445 ¢ (36th percentile), Chicago wheat at 560 ¢ (31st), KC wheat at
610 ¢, meal at $343/ton, and oil at 57.7 ¢/lb. The soybean/corn ratio is 2.85,
well above the 2.4 acreage pivot, and the board crush is $1.22/bu — a healthy
margin that supports bean demand independent of the export book.

The field signal agrees with that on soybeans in 2025 and disagrees on corn. The
soybean panel ranked at the 52.4th vigor percentile while the May–October board
rose 5.7%; the corn panel ranked 54.7 while the corn board fell 7.1%.

The more interesting result is how little the canopy moves. Across the ten
panel-seasons the acreage-weighted vigor percentile stays inside 47–55:

| Panel | 2021 | 2022 | 2023 | 2024 | 2025 |
|---|---|---|---|---|---|
| Soybean vigor percentile | 48.6 | 50.1 | 50.5 | 46.9 | 52.4 |
| Corn vigor percentile | 50.0 | 50.4 | 47.3 | 54.4 | 54.7 |
| Soybean May–Oct board | −20.8% | −15.9% | −11.5% | −15.0% | +5.7% |
| Corn May–Oct board | −22.4% | −14.9% | −25.1% | −7.3% | −7.1% |

In the same window the board moved between −25% and +6%. The field percentile
does not track that: it sits near the middle of its cohort every season, so the
above/below-median flag in the table is close to a coin flip, and six of the ten
seasons land on opposite sides of the 50% / zero split. I report the flag rather
than lean on it — the substantive finding is that a 20-point board slide and a
2-point yield-side index slide are not the same event.

That is the reason to keep the two views side by side instead of blending them
into one score: the board was trading national and macro stories, while the belt
canopy this panel measures stayed near its own median.

### What I would do with this

For the next marketing window the price still favours soybean acres: a 2.85
ratio, a $1.22 crush, and soybeans in the 56th percentile of five years against
corn's 36th. The physical case is now close to a tie (31.6 against 30.7), so the
acreage argument rests on demand, not on corn being physically safer.

The risk worth hedging is geographic and differs by crop. Corn's exposure is Ohio
and the southern fringe (MO); the heart of the corn belt, IA and IL, is at 24–26
risk with NDVI 0.55. Soybean exposure is the opposite corner: SD and MN canopy at
0.39–0.42. If I could only watch one number it would be the elevated count rather
than the mean — six corn fields and 406 acres against three soybean fields and
224 acres.

The gap between field and board is the other thing to watch. The corn board fell
in all five seasons, while the corn panel's vigor percentile sat at or above
median in four of them, by 4–5 points in 2024–25. Either the board is pricing a
large national crop the panel cannot see at field scale, or the belt is stronger
than the price implies. Both readings are testable next season.

Finally, both panels say the 2025 reprieve is weather, not a stronger crop. The
aggregate index at 31–32 says the belt is fine; the map says where it is not, and
a normal-to-dry 2026 would put both panels back near their 2023–24 levels.

### Caveats

- The two panels are independent draws, not paired fields. In this build the corn
  panel also reused the soybean panel's county frame (no NASS county key), so
  corn fields sit in soybean-weighted counties. Cross-crop state differences mix
  crop and field placement.
- The crop-health leg of the risk index is scored inside each crop-year cohort,
  so index levels are comparable in construction across crops but are not a yield
  contest between them.
- NDVI is scene-sampled and cloud-masked; the 2021 level (0.69 soybean, 0.71
  corn) is most likely a scene-sampling artifact, so the canopy leg is ranked
  within season and the year-to-year step should not be read as a trend.
- Five seasons and ten crop-seasons is a directional sample, not a statistical
  test. No significance is claimed for any divergence.
- NDVI is greenness, not yield. No yield model is fitted, and the index is a
  stress ranking, not a production forecast.
- Terrain is not ingested, so the soil score excludes slope and erosion.
- Futures are continuous front-month closes; roll gaps are not back-adjusted.
- The 200 fields are seeded stratified samples of CSB fields labelled soybean
  and corn, not random samples of all Midwest cropland.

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
  including crop-specific cache keys and a cached-NASS state allocation path.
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

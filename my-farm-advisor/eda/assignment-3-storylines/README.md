# Assignment 3: Field-Season Storylines

One field, five years, one aligned dashboard per year. The point is not another
collection of charts: it is to read a single season vertically. On any date you
can see what the canopy was doing, how much rain fell, how hot it got, and how
far the season was through its heat accumulation.

The example field is `osm-1539433115` in the
`ia-corn-grower/ia-corn-grower-iowa` farm: 453 acres, Kossuth County, Iowa,
with a soy–corn–soy–corn–soy rotation. CDL covers 2021–2025 and every year has
seven in-season, cloud-screened Sentinel scenes.

## The Five Seasons

| Year | CDL crop | Rain | GDD | Days ≥ 35 °C | NDVI peak | Season shape |
|---|---|---|---|---|---|---|
| 2021 | Soybeans (82 %) | 560 mm | 1947 | 8 | 0.87 on 22 Aug | Dry April, strong canopy, fast late drop |
| 2022 | Corn (99 %) | 456 mm | 1872 | 9 | 0.63 on 04 Aug | Driest year, early plateau, hot early August |
| 2023 | Soybeans (83 %) | 500 mm | 1986 | 12 | 0.63 on 22 Aug | Hottest year, early senescence, wet October |
| 2024 | Corn (99 %) | 748 mm | 1831 | 1 | 0.58 on 02 Sep | Wet spring, mild summer, 40-day autumn dry spell |
| 2025 | Soybeans (100 %) | 759 mm | 1781 | 1 | 0.68 on 26 Aug | Wettest and coolest, late peak, fast dry-down |

Full numbers, including frost nights and the longest dry spell, are in
[`tables/osm-1539433115_season_summary.csv`](tables/osm-1539433115_season_summary.csv).
Every detected event is in
[`tables/osm-1539433115_events.csv`](tables/osm-1539433115_events.csv).

## Dashboards

### 2021 — soybeans, dry start

![2021 field-season dashboard](images/osm-1539433115_2021.png)

A 15-day dry spell in mid-April did not stop the canopy: NDVI reached 0.87 on
22 August. The drop after 1 September is steep (−0.68 by 26 October), but the
Sentinel record has a 55-day hole there, so the decline is measured between two
clear scenes rather than continuously observed.

### 2022 — corn, driest year

![2022 field-season dashboard](images/osm-1539433115_2022.png)

The driest season of the five (456 mm) and the lowest corn peak (0.63). Heat
peaked at 38.8 °C on 2 August, part of nine days at or above 35 °C. There is no
14-day dry spell in the season, but Sentinel returned only seven in-season
scenes and the longest gap is 45 days.

### 2023 — soybeans, hottest year

![2023 field-season dashboard](images/osm-1539433115_2023.png)

Twelve days at or above 35 °C, with a 40.2 °C maximum on 23 August. The canopy
peaked on 22 August and then fell 0.23 by 8 September. Two dry spells (14 days
in May, 15 days from late August) frame the summer, and 38 mm on 12 October
recharged the profile late.

### 2024 — corn, wet spring and autumn drought

![2024 field-season dashboard](images/osm-1539433115_2024.png)

The wettest spring of the set: 58 mm on 21 May. The summer was mild (one day at
or above 35 °C), and the canopy peaked late, on 2 September. A 40-day dry spell
from 20 September to 29 October then dominates the end of the season, and the
GDD pace finished 91 GDD behind the five-year mean.

### 2025 — soybeans, wettest and coolest

![2025 field-season dashboard](images/osm-1539433115_2025.png)

The wettest (759 mm) and coolest (1781 GDD) year, with only one day at or above
35 °C. NDVI peaked at 0.68 on 26 August and then dropped 0.51 by 27 September.
Two spring dry spells (14 days in April, 17 days in May) sit against the wetter
summer.

## How to Read a Dashboard

- **Shared axis.** All four panels run 1 April – 31 October. A vertical slice is
  one date.
- **NDVI.** Solid line inside a sampled stretch; dotted line across a gap longer
  than 21 days. Grey bands are unobserved, not measured declines.
- **Rain.** Teal bars are daily totals; dark bars are days at or above 25.4 mm.
  Tan bands are dry spells. The rotated label gives the longest spell.
- **Temperature.** The band is daily min–max, the dark line is the daily mean,
  and the dashed lines are 0 °C and 35 °C. ▼ marks days at or above 35 °C.
- **GDD.** The olive step is the season; the grey dashed line is the field's
  five-year mean pace. The callout gives the 1 August difference.
- **Side card.** The callouts are generated from the event table, one per panel
  family, in panel order. They are not hand-written for a particular year.

## Reproduce

```bash
export DATA_PIPELINE_DATA_ROOT=/absolute/path/to/my-farm-advisor-runtime
cd "$DATA_PIPELINE_DATA_ROOT/data-pipeline/src"

# One prototype year
"$DATA_PIPELINE_DATA_ROOT/data-pipeline/.venv/bin/python" \
  scripts/eda/assignment3/run.py --field-id osm-1539433115 --year 2022

# All CDL years for the field
"$DATA_PIPELINE_DATA_ROOT/data-pipeline/.venv/bin/python" \
  scripts/eda/assignment3/run.py --field-id osm-1539433115 --all-years

# Fields that have boundary + Sentinel + weather on disk
"$DATA_PIPELINE_DATA_ROOT/data-pipeline/.venv/bin/python" \
  scripts/eda/assignment3/run.py --list-fields
```

Outputs land in `${DATA_PIPELINE_DATA_ROOT}/data-pipeline/eda/assignment-3/`.
The committed PNGs in `images/` are copies of that run; they are the assignment
deliverable, not a second data source.

## Files

| Path | What it is |
|---|---|
| `images/osm-1539433115_<year>.png` | The five committed dashboards |
| `tables/osm-1539433115_events.csv` | All detected events, 2021–2025 |
| `tables/osm-1539433115_season_summary.csv` | One row per field-year |
| `data-pipeline/src/scripts/eda/assignment3/` | Generator package |

## Limitations

- One field, five years. The callouts describe this field; they are not a
  county or regional average.
- Sentinel has seven in-season scenes per year. The dotted connectors and grey
  bands make that sampling limit explicit, but they cannot recover the missing
  days.
- The NDVI series is a field mean after SCL masking. It does not separate
  within-field variability, and a 20 m pixel can mix crop and residue.
- GDD uses a 10 °C base and a 30 °C cap, 1 April – 31 October. A different base
  or cap will change the totals.
- Weather is NASA POWER at the field centroid, not an on-farm station.
- Landsat NDVI is not plotted. The runtime Landsat series and the Sentinel
  series were not on a common scale for this field, so mixing them would imply
  a vegetation change that is really a sensor difference.

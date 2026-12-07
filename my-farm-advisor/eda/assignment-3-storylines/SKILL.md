---
name: assignment-3-storylines
description: >
  Aligned field-season storylines for one field and one year: Sentinel-2 NDVI,
  daily precipitation, temperature and extremes, and cumulative GDD on a shared
  date axis, with data-derived annotations and a machine-readable event table.
license: Apache-2.0
metadata:
  author: Clayton Young / Superior Byte Works, LLC (@borealBytes)
  version: "0.1.0"
  skill-author: Clayton Young / Superior Byte Works, LLC (@borealBytes)
  skill-version: "0.1.0"
---

# Assignment 3 Field-Season Storylines

Read-only, one-field EDA. For a selected field-year it renders one dashboard
image with four panels on the same 1 April – 31 October axis: Sentinel-2 NDVI,
daily precipitation, temperature and extremes, and cumulative growing degree
days. A side card turns the detected events into three or four short callouts,
so the interpretation is on the figure rather than in a separate essay.

No ingestion, no downloads, no soil analysis. Static Python and Matplotlib only.

## Start Here

- [README.md](README.md) - the selected field, the five committed dashboards, and how to read them.
- [GUIDE.md](GUIDE.md) - install, run one year or all years, verify, troubleshoot.
- [PROVENANCE.md](PROVENANCE.md) - upstream sources, derived metrics, event thresholds.

Generator package:
`data-pipeline/src/scripts/eda/assignment3/` (`common`, `ndvi`, `weather`,
`events`, `dashboard`, `run`).

## Selected Field

`ia-corn-grower/farms/ia-corn-grower-iowa`, field `osm-1539433115`:
453 acres in Kossuth County, Iowa, with a clean soy–corn–soy–corn–soy rotation
and seven usable Sentinel scenes in each of 2021–2025.

Committed examples:

```text
images/osm-1539433115_2021.png
images/osm-1539433115_2022.png
images/osm-1539433115_2023.png
images/osm-1539433115_2024.png
images/osm-1539433115_2025.png
tables/osm-1539433115_events.csv
tables/osm-1539433115_season_summary.csv
```

Runtime outputs (not committed) land in
`${DATA_PIPELINE_DATA_ROOT}/data-pipeline/eda/assignment-3/`:

```text
figures/<field>_<year>.png
tables/<field>_<year>_ndvi_scenes.csv
tables/<field>_<year>_weather_daily.csv
tables/<field>_<year>_events.csv
tables/<field>_season_summary.csv
```

## Panels

| Panel | What it shows | Source |
|---|---|---|
| 01 NDVI | Sentinel-2 field mean, cloud-screened with SCL; solid inside a sampled stretch, dotted across a gap > 21 days | Sentinel-2 L2A |
| 02 Precipitation | Daily total; heavy days (≥ 25.4 mm) dark; dry spells (≥ 14 days below 1 mm/day) shaded | NASA POWER `PRECTOTCORR` |
| 03 Temperature | Daily min–max band and mean; 0 °C and 35 °C thresholds; ▼ marks days ≥ 35 °C | NASA POWER `T2M_MIN`, `T2M_MAX`, `T2M` |
| 04 Cumulative GDD | Season accumulation against the field's 5-year mean pace; base 10 °C, cap 30 °C | Derived from `T2M_MAX`/`T2M_MIN` |

## Routing Notes

- Use when the request asks for a single field's season story, a multi-year
  visual comparison for one field, or an annotated NDVI/weather dashboard.
- The crop for each year comes only from the pipeline's CDL composition table,
  never from a hand-written rotation.
- NDVI is Sentinel-2 only. Landsat NDVI exists in the runtime but is not mixed
  into the panel: the two sensors were not on a common scale for this field, so
  the dashboard would show a false offset. Gaps are shown as gaps.
- For cross-field or cross-grower comparisons, use
  [`../assignment-2-eda/README.md`](../assignment-2-eda/README.md) instead.
- Soil and terrain are out of scope.

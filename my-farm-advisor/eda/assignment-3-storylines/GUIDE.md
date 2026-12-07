# Assignment 3 Storylines - Run Guide

## 1. Point at the runtime

```bash
export DATA_PIPELINE_DATA_ROOT=/home/coder/my-farm-advisor-runtime
RUNTIME="$DATA_PIPELINE_DATA_ROOT/data-pipeline"
PY="$RUNTIME/.venv/bin/python"
```

The generator is read-only against the runtime and resolves paths through
`lib/paths.py`, which reads `DATA_PIPELINE_DATA_ROOT`. Run it from the runtime
source copy (`$RUNTIME/src`) or the repo source; both import the same package.

## 2. Run one prototype year

```bash
cd "$RUNTIME/src"
$PY scripts/eda/assignment3/run.py --field-id osm-1539433115 --year 2022
```

Expected stdout:

```text
Field:   ia-corn-grower/osm-1539433115
Acres:   453.2
Years:   [2022]
Output:  /home/coder/my-farm-advisor-runtime/data-pipeline/eda/assignment-3
  2022  Corn         456 mm   1872 GDD  7 scenes  -> osm-1539433115_2022.png

Summary: .../eda/assignment-3/tables/osm-1539433115_season_summary.csv
```

## 3. Run the full field

```bash
cd "$RUNTIME/src"
$PY scripts/eda/assignment3/run.py --field-id osm-1539433115 --all-years
```

Five PNGs are written, one per CDL year. The 5-year GDD reference is computed
once from the same field's daily weather, so every year is read against the
same baseline.

## 4. List usable fields

```bash
cd "$RUNTIME/src"
$PY scripts/eda/assignment3/run.py --list-fields
```

A field is listed only when it has a boundary, a Sentinel manifest, and a
`weather/daily_weather.csv`. A field that fails one of those checks is skipped
rather than guessed at.

## 5. Outputs

```text
${DATA_PIPELINE_DATA_ROOT}/data-pipeline/eda/assignment-3/
  figures/osm-1539433115_2021.png
  figures/osm-1539433115_2022.png
  figures/osm-1539433115_2023.png
  figures/osm-1539433115_2024.png
  figures/osm-1539433115_2025.png
  tables/osm-1539433115_2021_ndvi_scenes.csv
  tables/osm-1539433115_2021_weather_daily.csv
  tables/osm-1539433115_2021_events.csv
  ...
  tables/osm-1539433115_season_summary.csv
```

The scene table keeps dropped scenes with a `drop_reason`; it does not silently
remove them. The weather table is the exact season slice used by the panels.
The event table is what the callouts and annotations are built from.

## 6. Verify

```bash
ls -lh "$RUNTIME/eda/assignment-3/figures"
column -s, -t "$RUNTIME/eda/assignment-3/tables/osm-1539433115_season_summary.csv"
head -20 "$RUNTIME/eda/assignment-3/tables/osm-1539433115_2022_events.csv"
```

Checks worth making every run:

- Every year in the CDL window has one PNG and seven in-season scenes.
- The season totals in the card match the summary row.
- No figure has an empty panel, a clipped title, or a label sitting on a line.
- The NDVI panel is solid only inside a sampled stretch and dotted across gaps.
- The dry-spell label is on the longest shaded band, not the first one.
- GDD callout matches the 1 August difference in the summary.
- Each PNG is under 1 MB before it is copied into `images/`.

The committed copies are the only generated artifacts that belong in Git. Keep
the rest of `eda/assignment-3/` in the runtime.

## 7. Re-render

The scripts overwrite their own outputs, so re-running is the refresh path:

```bash
cd "$RUNTIME/src"
$PY scripts/eda/assignment3/run.py --field-id osm-1539433115 --all-years
```

If you are editing the package in the repo, sync it to the runtime first:

```bash
rsync -a my-farm-advisor/data-pipeline/src/scripts/eda/assignment3/ \
  "$RUNTIME/src/scripts/eda/assignment3/"
```

## 8. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `Field '...' not found with boundary + Sentinel + weather` | One of the three inputs is missing | Check `boundary/`, `satellite/sentinel/manifest.json`, `weather/daily_weather.csv` |
| `No CDL class for ... in <year>` | CDL composition table has no row for that field-year | Re-run the CDL step for the field's farm |
| `<year> is outside the CDL window` | The requested year is not in the composition table | Check the table's years or omit `--year` |
| Field found but zero scenes | Scene dates fall outside 1 Apr – 31 Oct | Inspect `_ndvi_scenes.csv`; the `drop_reason` column names the cause |
| NDVI panel is a single straight segment | Only two clear scenes in the season | Expected with a short record; the card reports the gap length |
| GDD line sits on the mean | Normal year | The callout still reports the signed difference |
| `ModuleNotFoundError: lib.paths` | Run from outside `scripts/` | Use `$RUNTIME/src` as the working directory |
| Image is tiny or has clipped text | Wrong Matplotlib backend or DPI | The package forces `Agg`; keep `save_figure` and `dpi=170` |

## 9. Figure review

Before copying a regenerated PNG into `images/`, open it and check:

1. All four panels are populated.
2. No title, annotation, or callout overlaps another element.
3. The shared date axis runs 1 Apr – 31 Oct on every panel.
4. The NDVI line is solid only within sampled stretches.
5. The card's numbers match the season summary.
6. The figure is legible at README width, not only at full resolution.

Record the review verdict in the commit message when the figure changes.

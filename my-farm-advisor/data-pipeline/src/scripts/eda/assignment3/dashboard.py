#!/usr/bin/env python3
"""The aligned field-season dashboard: NDVI, rain, temperature, cumulative GDD.

Four panels share one date axis from 1 April to 31 October, so a reader can scan
vertically on a single day and see what the canopy, the rain, the heat, and the
heat accumulation were doing at the same time.

Every annotation is derived from the event table or the daily table; nothing is
positioned by hand-tuned constants that could drift from the data.
"""

from __future__ import annotations

import textwrap
from typing import Any

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.gridspec import GridSpec
from matplotlib.lines import Line2D
from matplotlib.patches import FancyBboxPatch, Patch

from .common import (
    CROP_COLORS,
    FROST_C,
    HEAVY_RAIN_MM,
    HOT_DAY_C,
    INK,
    MUTED,
    RULE,
    season_bounds,
)
from .ndvi import gap_intervals, observed_runs

PANEL_COLOR = {
    "ndvi": "#2F6D9E",
    "precipitation": "#2A7F9E",
    "temperature": "#C2452D",
    "gdd": "#8A6D1F",
}
HEAVY_COLOR = "#0F3F5A"
DRY_COLOR = "#EFD9B4"
GAP_COLOR = "#EFF1F4"
MAX_GAP_DAYS = 21


def _month_axis(ax: plt.Axes, year: int) -> None:
    start, end = season_bounds(year)
    ax.set_xlim(start, end)
    ax.xaxis.set_major_locator(mdates.MonthLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d %b"))
    cursor = pd.Timestamp(year=year, month=5, day=1)
    while cursor <= end:
        ax.axvline(cursor, color="#E7EAEE", linewidth=0.8, zorder=0.5)
        cursor += pd.DateOffset(months=1)


def _frame(ax: plt.Axes) -> None:
    ax.set_facecolor("#FCFCFB")
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    for spine in ("left", "bottom"):
        ax.spines[spine].set_color(RULE)
    ax.tick_params(colors=MUTED, labelsize=8.6)
    ax.grid(axis="y", color="#E9ECEF", linewidth=0.9)
    ax.set_axisbelow(True)


def _nearest(events: pd.DataFrame, event_type: str) -> pd.Series | None:
    if events.empty:
        return None
    subset = events[events["event_type"] == event_type]
    return subset.iloc[0] if not subset.empty else None


def _card(
    ax: plt.Axes,
    *,
    summary: dict[str, Any],
    callouts: list[tuple[str, str]],
    scenes: pd.DataFrame,
    gaps: list[tuple[pd.Timestamp, pd.Timestamp]],
) -> None:
    ax.set_axis_off()
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.add_patch(
        FancyBboxPatch(
            (0.02, 0.0),
            0.98,
            1.0,
            boxstyle="round,pad=0.0,rounding_size=0.015",
            transform=ax.transAxes,
            facecolor="#F7F9FB",
            edgecolor=RULE,
            linewidth=1.0,
            zorder=0,
        )
    )
    left, right = 0.09, 0.94

    cursor = 0.972
    ax.text(left, cursor, "WHAT CHANGED", fontsize=8.4, color=MUTED, fontweight="bold")
    cursor -= 0.05

    for panel, line in callouts:
        dot = PANEL_COLOR.get(panel, MUTED)
        ax.scatter([left + 0.012], [cursor + 0.006], s=24, color=dot, zorder=3)
        wrapped = textwrap.wrap(line, width=31)
        for offset, chunk in enumerate(wrapped):
            ax.text(
                left + 0.06,
                cursor - offset * 0.037,
                chunk,
                fontsize=8.7,
                color=INK,
                va="top",
            )
        cursor -= 0.037 * len(wrapped) + 0.030

    cursor -= 0.008
    ax.plot([left, right], [cursor, cursor], color=RULE, linewidth=0.9)
    cursor -= 0.042
    ax.text(left, cursor, "SEASON AT A GLANCE", fontsize=8.4, color=MUTED, fontweight="bold")
    cursor -= 0.042

    rows = [
        ("Rain", f"{summary['precip_mm']:.0f} mm"),
        ("GDD, base 10 °C", f"{summary['gdd_total']:.0f}"),
        ("Days ≥ 35 °C", f"{summary['hot_days']}"),
        ("Heaviest day", f"{summary['precip_max_day_mm']:.0f} mm"),
        ("Clear scenes", f"{len(scenes)}"),
    ]
    for label, value in rows:
        ax.text(left, cursor, label, fontsize=8.5, color=MUTED)
        ax.text(right, cursor, value, fontsize=8.5, color=INK, ha="right", fontweight="bold")
        cursor -= 0.035

    if gaps:
        cursor -= 0.012
        ax.plot([left, right], [cursor, cursor], color=RULE, linewidth=0.9)
        cursor -= 0.040
        longest = max(gaps, key=lambda item: (item[1] - item[0]).days)
        days = (longest[1] - longest[0]).days
        ax.text(left, cursor, "WATCH THE GAPS", fontsize=8.4, color=MUTED, fontweight="bold")
        cursor -= 0.038
        note = (
            f"Sentinel gave {len(scenes)} clear scenes; the longest hole runs {days} days "
            f"to {longest[1]:%d %b}. Grey bands are unobserved, and the dotted line only "
            "connects across them."
        )
        for chunk in textwrap.wrap(note, width=33):
            ax.text(left, cursor, chunk, fontsize=8.0, color=MUTED, va="top")
            cursor -= 0.030


def build(
    *,
    year: int,
    summary: dict[str, Any],
    daily: pd.DataFrame,
    scenes: pd.DataFrame,
    events: pd.DataFrame,
    reference: pd.DataFrame,
    callouts: list[tuple[str, str]],
) -> plt.Figure:
    crop = summary["crop"]
    crop_color = CROP_COLORS.get(crop, CROP_COLORS["Other"])
    start, end = season_bounds(year)
    gaps = gap_intervals(
        scenes["date"] if not scenes.empty else pd.Series(dtype="datetime64[ns]"),
        start=start,
        end=end,
    )

    fig = plt.figure(figsize=(13.8, 9.6), facecolor="white")
    grid = GridSpec(
        4,
        2,
        figure=fig,
        width_ratios=[4.85, 1.18],
        height_ratios=[1.5, 0.95, 1.0, 0.95],
        left=0.065,
        right=0.975,
        top=0.832,
        bottom=0.088,
        hspace=0.30,
        wspace=0.045,
    )
    axes = [fig.add_subplot(grid[row, 0]) for row in range(4)]
    card = fig.add_subplot(grid[:, 1])

    # ---------------------------------------------------------------- header
    fig.text(
        0.065,
        0.965,
        f"FIELD-SEASON STORYLINE   ·   {year}",
        fontsize=9,
        color=MUTED,
        fontweight="bold",
    )
    fig.text(
        0.065,
        0.912,
        f"{crop} on {summary['acres']:.0f} acres",
        fontsize=20,
        color=INK,
        fontweight="bold",
    )
    fig.text(
        0.065,
        0.878,
        f"{summary['grower_slug']}  ·  {summary['farm_slug']}  ·  field {summary['field_id']}  ·  "
        f"CDL {year}: {crop}, {summary['crop_share']:.0%} of the field",
        fontsize=9.4,
        color=MUTED,
    )
    fig.add_artist(
        plt.Line2D([0.065, 0.975], [0.856, 0.856], color=RULE, linewidth=1.0,
                   transform=fig.transFigure)
    )
    fig.patches.append(
        FancyBboxPatch(
            (0.855, 0.900),
            0.12,
            0.040,
            boxstyle="round,pad=0.002,rounding_size=0.010",
            transform=fig.transFigure,
            facecolor=crop_color,
            edgecolor="none",
            zorder=3,
        )
    )
    fig.text(
        0.915,
        0.920,
        f"{crop.upper()} YEAR",
        fontsize=8.8,
        color="white",
        fontweight="bold",
        ha="center",
        va="center",
        zorder=4,
    )

    # ----------------------------------------------------------------- NDVI
    ax = axes[0]
    for left, right in gaps:
        ax.axvspan(left, right, color=GAP_COLOR, zorder=1, linewidth=0)
    if not scenes.empty:
        ordered = scenes.sort_values("date").reset_index(drop=True)
        values = ordered.set_index("date")["ndvi"]
        runs = observed_runs(ordered["date"], max_gap=MAX_GAP_DAYS)
        # Solid only inside a well-sampled stretch; dotted across a real gap so
        # the line never implies an observation that Sentinel did not make.
        for run in runs:
            if len(run) >= 2:
                ax.plot(
                    list(run),
                    [values[date] for date in run],
                    color=PANEL_COLOR["ndvi"],
                    linewidth=2.2,
                    zorder=4,
                )
        for previous, current in zip(ordered["date"].iloc[:-1], ordered["date"].iloc[1:]):
            if (current - previous).days <= MAX_GAP_DAYS:
                continue
            ax.plot(
                [previous, current],
                [values[previous], values[current]],
                color=PANEL_COLOR["ndvi"],
                linewidth=1.0,
                linestyle=(0, (2, 2)),
                alpha=0.55,
                zorder=3,
            )
        ax.scatter(
            ordered["date"],
            ordered["ndvi"],
            s=62,
            color=crop_color,
            edgecolor="white",
            linewidth=1.3,
            zorder=5,
            clip_on=False,
        )

    peak = _nearest(events, "ndvi_peak")
    if peak is not None and not scenes.empty:
        peak_row = scenes.loc[scenes["ndvi"].idxmax()]
        high_peak = float(peak_row["ndvi"]) >= 0.75
        ax.annotate(
            f"peak {peak_row['ndvi']:.2f}",
            xy=(peak_row["date"], peak_row["ndvi"]),
            xytext=(14, -28) if high_peak else (12, 16),
            textcoords="offset points",
            va="top" if high_peak else "bottom",
            fontsize=9,
            color=INK,
            fontweight="bold",
            arrowprops={"arrowstyle": "-", "color": MUTED, "linewidth": 0.9},
            bbox={"boxstyle": "round,pad=0.28", "facecolor": "white", "edgecolor": RULE},
            zorder=7,
        )
    dip = _nearest(events, "ndvi_dip")
    if dip is not None and not scenes.empty:
        dip_start = pd.Timestamp(dip["start"])
        dip_end = pd.Timestamp(dip["end"])
        start_row = scenes.iloc[(scenes["date"] - dip_start).abs().argsort()[:1]]
        end_row = scenes.iloc[(scenes["date"] - dip_end).abs().argsort()[:1]]
        if not start_row.empty and not end_row.empty:
            midpoint = dip_start + (dip_end - dip_start) / 2
            label_y = max(
                (float(start_row["ndvi"].iloc[0]) + float(end_row["ndvi"].iloc[0])) / 2 - 0.13,
                0.06,
            )
            ax.annotate(
                f"late-season drop\n{float(dip['value']):+.2f} NDVI by {dip_end:%d %b}",
                xy=(end_row["date"].iloc[0], end_row["ndvi"].iloc[0]),
                xytext=(midpoint, label_y),
                textcoords="data",
                fontsize=8.5,
                color=MUTED,
                ha="center",
                va="top",
                bbox={"boxstyle": "round,pad=0.24", "facecolor": "white", "edgecolor": "none", "alpha": 0.9},
                arrowprops={"arrowstyle": "-", "color": MUTED, "linewidth": 0.8},
                zorder=7,
            )
    ax.set_ylim(0.0, 1.0)
    ax.set_yticks([0, 0.2, 0.4, 0.6, 0.8, 1.0])
    ax.set_ylabel("NDVI", fontsize=9.4, color=INK)
    ax.set_title(
        "01   Vegetation index  ·  Sentinel-2 field mean, cloud-screened  ·  "
        "dotted line spans unobserved gaps",
        loc="left",
        fontsize=10.4,
        color=INK,
        fontweight="bold",
        pad=6,
    )
    _frame(ax)
    ax.tick_params(labelbottom=False)

    # ---------------------------------------------------------- precipitation
    ax = axes[1]
    has_dry_spells = (
        not events.empty and (events["event_type"] == "dry_spell").any()
    )
    for spell in events[events["event_type"] == "dry_spell"].itertuples(index=False):
        ax.axvspan(
            pd.Timestamp(spell.start),
            pd.Timestamp(spell.end),
            color=DRY_COLOR,
            alpha=0.7,
            zorder=1,
            linewidth=0,
        )
    colors = np.where(daily["heavy_rain"], HEAVY_COLOR, PANEL_COLOR["precipitation"])
    ax.bar(daily["date"], daily["precip_mm"], width=1.0, color=colors, zorder=3, linewidth=0)
    top = max(float(daily["precip_mm"].max()), 10.0)
    ax.set_ylim(0, top * 1.40)
    spells = events[events["event_type"] == "dry_spell"] if not events.empty else events
    if not spells.empty:
        longest = spells.sort_values("days", ascending=False).iloc[0]
        spell_mid = pd.Timestamp(longest["start"]) + (
            pd.Timestamp(longest["end"]) - pd.Timestamp(longest["start"])
        ) / 2
        ax.text(
            spell_mid,
            top * 1.26,
            f"{int(longest['days'])} dry days",
            rotation=90,
            ha="center",
            va="top",
            fontsize=7.8,
            color="#8A6D1F",
            zorder=5,
        )
    heavy = _nearest(events, "heavy_rain")
    if heavy is not None:
        date = pd.Timestamp(heavy["start"])
        row = daily[daily["date"] == date]
        if not row.empty:
            value = float(row["precip_mm"].iloc[0])
            ax.annotate(
                f"{value:.0f} mm",
                xy=(date, value),
                xytext=(0, 6),
                textcoords="offset points",
                ha="center",
                fontsize=8.6,
                color=HEAVY_COLOR,
                fontweight="bold",
                zorder=6,
            )
    ax.set_ylabel("mm / day", fontsize=9.4, color=INK)
    dry_note = ", dry spells ≥ 14 d shaded" if has_dry_spells else ""
    ax.set_title(
        f"02   Precipitation  ·  daily totals, days ≥ {HEAVY_RAIN_MM:.0f} mm in dark{dry_note}",
        loc="left",
        fontsize=10.4,
        color=INK,
        fontweight="bold",
        pad=6,
    )
    _frame(ax)
    ax.tick_params(labelbottom=False)

    # ------------------------------------------------------------ temperature
    ax = axes[2]
    ax.fill_between(
        daily["date"],
        daily["T2M_MIN"],
        daily["T2M_MAX"],
        color="#E8B4A6",
        alpha=0.60,
        linewidth=0,
        zorder=2,
    )
    ax.plot(daily["date"], daily["T2M"], color="#8C3B26", linewidth=1.5, zorder=3)
    ax.axhline(HOT_DAY_C, color="#B03A2E", linewidth=1.0, linestyle=(0, (4, 3)), zorder=4)
    ax.axhline(FROST_C, color="#2F6D9E", linewidth=1.0, linestyle=(0, (4, 3)), zorder=4)
    ax.text(end, HOT_DAY_C + 1.2, f"{HOT_DAY_C:.0f} °C", fontsize=7.8, color="#B03A2E", ha="right")
    ax.text(end, FROST_C + 1.2, f"{FROST_C:.0f} °C", fontsize=7.8, color="#2F6D9E", ha="right")
    hot = daily[daily["hot_day"]]
    if not hot.empty:
        ax.scatter(
            hot["date"],
            hot["T2M_MAX"] + 1.8,
            marker="v",
            s=26,
            color="#B03A2E",
            zorder=6,
        )
    low = min(float(daily["T2M_MIN"].min()) - 3.0, -6.0)
    high = max(float(daily["T2M_MAX"].max()) + 9.0, 44.0)
    ax.set_ylim(low, high)
    peak_heat = _nearest(events, "heat_peak")
    if peak_heat is not None:
        date = pd.Timestamp(peak_heat["start"])
        row = daily[daily["date"] == date]
        if not row.empty:
            ax.annotate(
                f"max {float(row['T2M_MAX'].iloc[0]):.0f} °C",
                xy=(date, float(row["T2M_MAX"].iloc[0])),
                xytext=(24, 4),
                textcoords="offset points",
                ha="left",
                fontsize=8.6,
                color=INK,
                arrowprops={"arrowstyle": "-", "color": MUTED, "linewidth": 0.8},
                bbox={"boxstyle": "round,pad=0.26", "facecolor": "white", "edgecolor": RULE},
                zorder=7,
            )
    ax.set_ylabel("°C", fontsize=9.4, color=INK)
    ax.set_title(
        f"03   Temperature and extremes  ·  daily min–max band, "
        f"▼ marks days ≥ {HOT_DAY_C:.0f} °C",
        loc="left",
        fontsize=10.4,
        color=INK,
        fontweight="bold",
        pad=6,
    )
    _frame(ax)
    ax.tick_params(labelbottom=False)

    # ------------------------------------------------------------ cumulative GDD
    ax = axes[3]
    if not reference.empty:
        reference_dates = pd.to_datetime(year * 1000 + reference["doy"], format="%Y%j")
        ax.plot(
            reference_dates,
            reference["cum_gdd"],
            color="#9AA3AB",
            linewidth=1.6,
            linestyle=(0, (4, 2)),
            zorder=2,
            label="5-year mean pace",
        )
    ax.step(daily["date"], daily["cum_gdd"], where="mid", color=PANEL_COLOR["gdd"],
            linewidth=2.3, zorder=3, label=f"{year}")
    finish = float(daily["cum_gdd"].iloc[-1])
    ax.annotate(
        f"{finish:.0f} GDD",
        xy=(daily["date"].iloc[-1], finish),
        xytext=(-6, -14),
        textcoords="offset points",
        ha="right",
        fontsize=9.2,
        color=PANEL_COLOR["gdd"],
        fontweight="bold",
    )
    pace = _nearest(events, "gdd_pace")
    if pace is not None:
        date = pd.Timestamp(pace["start"])
        row = daily[daily["date"] == date]
        if not row.empty:
            ax.annotate(
                f"{float(pace['value']):+.0f} GDD vs mean",
                xy=(date, float(row["cum_gdd"].iloc[0])),
                xytext=(14, -26),
                textcoords="offset points",
                fontsize=8.6,
                color=MUTED,
                arrowprops={"arrowstyle": "-", "color": MUTED, "linewidth": 0.8},
                zorder=7,
            )
    ceiling = max(finish, float(reference["cum_gdd"].max()) if not reference.empty else finish)
    ax.set_ylim(0, ceiling * 1.12)
    ax.legend(frameon=False, fontsize=8.5, loc="upper left")
    ax.set_ylabel("Cumulative GDD", fontsize=9.4, color=INK)
    ax.set_xlabel(f"{year} growing season", fontsize=9.4, color=INK, labelpad=6)
    ax.set_title(
        "04   Growing degree days  ·  base 10 °C, capped at 30 °C, accumulated daily",
        loc="left",
        fontsize=10.4,
        color=INK,
        fontweight="bold",
        pad=6,
    )
    _frame(ax)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d %b"))

    for ax in axes:
        _month_axis(ax, year)

    # ------------------------------------------------------------ side card
    _card(card, summary=summary, callouts=callouts, scenes=scenes, gaps=gaps)

    # ---------------------------------------------------------------- footer
    legend_handles = [
        Line2D([0], [0], marker="o", color=PANEL_COLOR["ndvi"], markerfacecolor=crop_color,
               markeredgecolor="white", markersize=7, linewidth=1.8,
               label=f"{crop} NDVI (Sentinel)"),
    ]
    legend_handles.append(
        Line2D([0], [0], color=PANEL_COLOR["ndvi"], linewidth=1.0, linestyle=(0, (2, 2)),
               label="Gap connector")
    )
    legend_handles.append(Patch(facecolor=PANEL_COLOR["precipitation"], label="Daily rain"))
    legend_handles.append(Patch(facecolor=HEAVY_COLOR, label=f"Rain ≥ {HEAVY_RAIN_MM:.0f} mm"))
    if has_dry_spells:
        legend_handles.append(Patch(facecolor=DRY_COLOR, label="Dry spell ≥ 14 d"))
    legend_handles.append(Patch(facecolor=GAP_COLOR, label="No clear scene"))
    fig.legend(
        handles=legend_handles,
        loc="lower left",
        bbox_to_anchor=(0.062, -0.004),
        ncol=len(legend_handles),
        frameon=False,
        fontsize=8.3,
        handlelength=1.5,
        columnspacing=1.5,
    )
    fig.text(
        0.975,
        0.010,
        "Sentinel-2 L2A NDVI · NASA POWER weather · "
        f"USDA CDL {year}",
        fontsize=7.4,
        color=MUTED,
        ha="right",
    )
    return fig

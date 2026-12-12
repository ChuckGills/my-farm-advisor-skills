#!/usr/bin/env python3
# ruff: noqa: E402
"""Render the committed dashboard figures.

Six figures, all built from the same runtime tables the Streamlit app reads:

    panel_risk_map.png        soybean panel, coloured by the Supply Risk Index
    season_signal.png         soybean panel: risk, canopy, rainfall, and the board
    market_board.png          front-month board, soy/corn ratio, and board crush
    corn_panel_risk_map.png   corn panel, same risk map treatment
    corn_season_signal.png    corn panel: the same four season panels
    panel_compare.png         both panels on shared risk and NDVI axes

Figures are written to ``dashboard/row-crop-intelligence/figures`` in the
runtime. Copy the reviewed PNGs into the skill checkout explicitly; generated
output is not committed from the runtime.

Usage:
    export DATA_PIPELINE_DATA_ROOT=/path/to/runtime
    cd "$DATA_PIPELINE_DATA_ROOT/data-pipeline/src"
    python scripts/row_crop_intelligence/figures.py
"""

from __future__ import annotations

import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import geopandas as gpd  # noqa: E402
import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.patheffects as pe  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402
from shapely.geometry import box  # noqa: E402

from row_crop_intelligence.common import (  # noqa: E402
    CROP_COLORS,
    DATA_ROOT,
    FIGURE_DIR,
    RISK_BANDS,
    ensure_dirs,
    read_table,
)

INK = "#1F2933"
MUTED = "#6B7280"
GRID = "#E4E8EC"
RISK_COLORS = {
    "Low": "#2E7D32",
    "Moderate": "#C9A227",
    "Elevated": "#E07B39",
    "High": "#C0392B",
}
# Wheat gets a muted violet: a second gold reads as corn at legend size.
CROP_COLORS_PLOT = {
    "Corn": "#C9862B",
    "Soybeans": "#3F7D3F",
    "Wheat": "#6A5A8C",
    "Other": "#8C8C8C",
}

plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 10,
        "axes.titlesize": 12,
        "axes.titleweight": "bold",
        "axes.labelsize": 10,
        "axes.edgecolor": GRID,
        "axes.labelcolor": INK,
        "text.color": INK,
        "xtick.color": MUTED,
        "ytick.color": MUTED,
        "figure.facecolor": "white",
        "savefig.facecolor": "white",
    }
)


def _state_layer() -> gpd.GeoDataFrame:
    path = DATA_ROOT / "shared" / "geoadmin" / "l1_states" / "states_usa.geojson"
    states = gpd.read_file(path)
    if "state_code" not in states.columns:
        raise SystemExit(f"state layer has no state_code column: {states.columns.tolist()}")
    return states.to_crs("EPSG:4326")


PANELS: dict[str, dict[str, str]] = {
    "us-soy-panel": {"label": "Soybean", "prefix": "", "color": CROP_COLORS_PLOT["Soybeans"]},
    "us-corn-panel": {"label": "Corn", "prefix": "corn_", "color": CROP_COLORS_PLOT["Corn"]},
}


def _panel(grower: str) -> dict[str, str]:
    if grower not in PANELS:
        raise SystemExit(f"unknown panel grower {grower}; expected one of {sorted(PANELS)}")
    return PANELS[grower]


def _panel_boundaries(grower: str = "us-soy-panel") -> gpd.GeoDataFrame:
    frames = []
    for path in sorted(
        (DATA_ROOT / "growers").glob(f"{grower}/farms/*/boundary/field_boundaries.geojson")
    ):
        frame = gpd.read_file(path)
        if frame.crs is None:
            frame = frame.set_crs("EPSG:4326")
        frames.append(frame.to_crs("EPSG:4326"))
    if not frames:
        raise SystemExit("Panel boundaries missing; run the panel bootstrap first")
    return pd.concat(frames, ignore_index=True)


def _scale_bar(
    ax,
    lat: float,
    km: float = 200.0,
    x_frac: float = 0.08,
    y_frac: float = 0.06,
    label_below: bool = False,
) -> None:
    """Draw a latitude-corrected scale bar in data coordinates."""
    xmin, xmax = ax.get_xlim()
    ymin, ymax = ax.get_ylim()
    deg = km / (111.32 * np.cos(np.radians(lat)))
    x0 = xmin + (xmax - xmin) * x_frac
    y0 = ymin + (ymax - ymin) * y_frac
    ax.plot([x0, x0 + deg], [y0, y0], color=INK, lw=2.2, solid_capstyle="butt", zorder=20)
    ax.plot([x0, x0], [y0 - (ymax - ymin) * 0.006, y0 + (ymax - ymin) * 0.006], color=INK, lw=1.4, zorder=20)
    ax.plot(
        [x0 + deg, x0 + deg],
        [y0 - (ymax - ymin) * 0.006, y0 + (ymax - ymin) * 0.006],
        color=INK,
        lw=1.4,
        zorder=20,
    )
    ax.annotate(
        f"{km:.0f} km",
        xy=(x0 + deg / 2, y0),
        xytext=(0, -7 if label_below else 6),
        textcoords="offset points",
        ha="center",
        va="top" if label_below else "bottom",
        fontsize=8,
        color=INK,
        zorder=20,
    )


def _north_arrow(ax, x_frac: float = 0.94, y_frac: float = 0.88) -> None:
    xmin, xmax = ax.get_xlim()
    ymin, ymax = ax.get_ylim()
    x = xmin + (xmax - xmin) * x_frac
    y = ymin + (ymax - ymin) * y_frac
    dy = (ymax - ymin) * 0.05
    ax.annotate(
        "N",
        xy=(x, y + dy),
        xytext=(x, y),
        arrowprops=dict(arrowstyle="-|>", color=INK, lw=1.6),
        ha="center",
        va="bottom",
        fontsize=9,
        fontweight="bold",
        zorder=20,
    )


def panel_risk_map(grower: str = "us-soy-panel") -> Path:
    meta = _panel(grower)
    risk = read_table("field_risk_latest.csv")
    risk = risk[risk["grower"] == grower]
    boundaries = _panel_boundaries(grower)
    states = _state_layer()

    frame = boundaries.merge(risk, on="field_id", how="inner", suffixes=("", "_risk"))
    if frame.empty:
        raise SystemExit("No field boundaries matched the latest risk table")
    year = int(risk["year"].iloc[0])

    # A 200-acre field is a couple of pixels wide at belt scale, so the panel is
    # drawn as one point per field (sized by acreage) over state outlines rather
    # than as polygons that vanish. Centroids are computed in a metre CRS.
    centroids = frame.to_crs(5070).geometry.centroid.to_crs(4326)
    frame = frame.assign(lon=centroids.x, lat=centroids.y)
    frame["marker_size"] = 30.0 + 240.0 * (frame["acres"].clip(40, 1000) / 1000.0) ** 0.5

    bounds = frame.total_bounds
    pad_x = max((bounds[2] - bounds[0]) * 0.04, 0.45)
    pad_y = max((bounds[3] - bounds[1]) * 0.06, 0.40)
    xlim = (bounds[0] - pad_x, bounds[2] + pad_x)
    ylim = (bounds[1] - pad_y, bounds[3] + pad_y)
    center_lat = float((ylim[0] + ylim[1]) / 2)
    # One degree of latitude is 1/cos(lat) times longer on screen than one degree
    # of longitude at this scale; size the canvas to the data so the map fills
    # the frame instead of leaving a blank band beside it.
    data_ratio = (ylim[1] - ylim[0]) * (1.0 / np.cos(np.radians(center_lat))) / (
        xlim[1] - xlim[0]
    )
    left, right, bottom, top = 0.015, 0.985, 0.05, 0.94
    width = 9.8
    height = width * (right - left) * data_ratio / (top - bottom) + 0.9

    fig, ax = plt.subplots(figsize=(width, height))
    fig.subplots_adjust(left=left, right=right, bottom=bottom, top=top)
    states.plot(ax=ax, color="#F5F6F7", edgecolor="#C8CDD3", linewidth=0.8, zorder=1)

    for band, color in RISK_COLORS.items():
        subset = frame[frame["risk_band"] == band]
        if subset.empty:
            continue
        ax.scatter(
            subset["lon"],
            subset["lat"],
            s=subset["marker_size"],
            color=color,
            edgecolor="white",
            linewidth=0.9,
            zorder=4,
            label=band,
        )

    ax.set_xlim(*xlim)
    ax.set_ylim(*ylim)
    ax.set_aspect(1.0 / np.cos(np.radians(center_lat)))
    ax.set_axis_off()

    # Label each panel state inside the part of it that is actually on screen: a
    # representative point of the whole state falls outside the crop for SD and
    # NE, whose western halves the panel does not reach.
    view = box(xlim[0], ylim[0], xlim[1], ylim[1])
    dots = np.column_stack([frame["lon"].to_numpy(), frame["lat"].to_numpy()])
    panel_states = set(frame["state"])
    for _, row in states.iterrows():
        code = str(row["state_code"]).strip()
        if code not in panel_states:
            continue
        visible = row.geometry.intersection(view)
        if visible.is_empty:
            continue
        point = visible.representative_point()
        # Keep the label off the dots: try the state's visible centre, then a
        # wider ring of nearby offsets, and take the roomiest spot. A white
        # stroke keeps the code readable even where a dot is unavoidable.
        best = (-np.inf, point.x, point.y)
        for dx, dy in [(0.0, 0.0)] + [
            (r * np.cos(a), r * np.sin(a))
            for r in (0.32, 0.55, 0.85, 1.15)
            for a in np.linspace(0.0, 2.0 * np.pi, 12, endpoint=False)
        ]:
            x, y = point.x + dx, point.y + dy
            if not (xlim[0] < x < xlim[1] and ylim[0] < y < ylim[1]):
                continue
            clearance = float(np.min(np.hypot(dots[:, 0] - x, dots[:, 1] - y)))
            if clearance > best[0]:
                best = (clearance, x, y)
        ax.annotate(
            code,
            xy=(best[1], best[2]),
            ha="center",
            va="center",
            fontsize=15,
            fontweight="bold",
            color="#4A5561",
            alpha=0.55,
            zorder=5,
            path_effects=[pe.withStroke(linewidth=4.0, foreground="#F5F6F7")],
        )

    acres = float(frame["acres"].sum())
    ax.set_title(
        f"US {meta['label'].lower()}-belt panel, {year}: supply risk across "
        f"{len(frame)} fields ({acres:,.0f} ac)",
        loc="left",
        pad=10,
    )

    band_handles = [
        Line2D(
            [],
            [],
            marker="o",
            linestyle="none",
            markersize=9,
            markerfacecolor=color,
            markeredgecolor="white",
            label=band,
        )
        for band, color in RISK_COLORS.items()
    ]
    legend = ax.legend(
        handles=band_handles,
        title="Supply risk band",
        loc="lower left",
        frameon=True,
        framealpha=0.95,
        edgecolor=GRID,
        fontsize=9,
        title_fontsize=9,
        borderpad=0.7,
    )
    ax.add_artist(legend)

    size_handles = [
        Line2D(
            [],
            [],
            marker="o",
            linestyle="none",
            markersize=float(np.sqrt(30.0 + 240.0 * (acres_ref / 1000.0) ** 0.5)),
            markerfacecolor="#9AA3AD",
            markeredgecolor="white",
            label=f"{acres_ref:,} ac",
        )
        for acres_ref in (100, 400, 1000)
    ]
    ax.legend(
        handles=size_handles,
        title="Field size",
        loc="lower right",
        frameon=True,
        framealpha=0.95,
        edgecolor=GRID,
        fontsize=9,
        title_fontsize=9,
        borderpad=0.7,
        labelspacing=1.3,
        handletextpad=0.9,
    )

    # Top-left is empty sky north of the Dakotas at this extent, so the scale bar
    # lives there instead of on top of the Missouri fields.
    _scale_bar(ax, center_lat, km=200.0, x_frac=0.03, y_frac=0.955, label_below=True)
    _north_arrow(ax, x_frac=0.965, y_frac=0.92)
    ax.annotate(
        "One point per sampled field, sized by acreage. Fields: USDA Crop Sequence Boundaries.\n"
        "Risk bands: Low <35, Moderate 35-55, Elevated 55-75, High >75.",
        xy=(0, -0.028),
        xycoords="axes fraction",
        va="top",
        fontsize=8,
        color=MUTED,
    )

    ensure_dirs()
    out = FIGURE_DIR / f"{meta['prefix']}panel_risk_map.png"
    fig.savefig(out, dpi=200, bbox_inches="tight", pad_inches=0.12)
    plt.close(fig)
    print(f"wrote {out}")
    return out


def season_signal(grower: str = "us-soy-panel") -> Path:
    meta = _panel(grower)
    risk = read_table("field_risk.csv")
    board = read_table("field_board.csv")
    # The committed figure is the panel grower, not the whole runtime.
    risk = risk[risk["grower"] == grower]
    board = board[board["grower"] == grower]

    rows = []
    for year, group in risk.groupby("year"):
        rows.append(
            {
                "year": int(year),
                "risk_score": float(np.average(group["risk_score"], weights=group["acres"])),
                "ndvi": float(np.average(group["ndvi_peak_window"], weights=group["acres"])),
                "rain_pct": float(
                    np.average(group["rain_mm_pct_of_norm"], weights=group["acres"])
                ),
                "high_fields": int(group["risk_band"].isin(["Elevated", "High"]).sum()),
            }
        )
    yearly = pd.DataFrame(rows).sort_values("year").reset_index(drop=True)

    fig, axes = plt.subplots(2, 2, figsize=(11.5, 7.2))
    ax = axes[0, 0]
    ax.bar(
        yearly["year"].astype(str),
        yearly["risk_score"],
        color=[RISK_COLORS[_band(v)] for v in yearly["risk_score"]],
        width=0.62,
        zorder=3,
    )
    for x, value in zip(range(len(yearly)), yearly["risk_score"]):
        ax.annotate(f"{value:.0f}", (x, value), ha="center", va="bottom", fontsize=9, color=INK)
    ax.set_title("Acreage-weighted supply risk")
    ax.set_ylabel("Index (0-100)")
    ax.set_ylim(0, max(60.0, float(yearly["risk_score"].max()) * 1.25))
    ax.grid(axis="y", color=GRID, zorder=0)
    ax.set_axisbelow(True)

    ax = axes[0, 1]
    ax.plot(
        yearly["year"],
        yearly["ndvi"],
        marker="o",
        color="#3F7D3F",
        linewidth=2.4,
        markersize=7,
        zorder=3,
    )
    for x, value in zip(yearly["year"], yearly["ndvi"]):
        ax.annotate(
            f"{value:.2f}",
            (x, value),
            xytext=(0, 13),
            textcoords="offset points",
            ha="center",
            va="bottom",
            fontsize=8.5,
            color=INK,
            zorder=6,
            bbox=dict(boxstyle="round,pad=0.35", facecolor="white", edgecolor="none"),
        )
    ax.set_title("Peak-window canopy vigor (NDVI)")
    ax.set_ylabel("NDVI, mean of top 3 scenes")
    ax.set_xticks(yearly["year"])
    ax.grid(color=GRID, zorder=0)
    ax.set_axisbelow(True)
    ax.annotate(
        "Scene-sampled: read the level within a season, not the year-to-year step.",
        xy=(0.0, -0.13),
        xycoords="axes fraction",
        fontsize=8,
        color=MUTED,
        ha="left",
        va="top",
    )

    ax = axes[1, 0]
    colors = ["#C0392B" if v < 90 else "#3F7D3F" if v >= 100 else "#C9A227" for v in yearly["rain_pct"]]
    ax.bar(yearly["year"].astype(str), yearly["rain_pct"], color=colors, width=0.62, zorder=3)
    ax.axhline(100, color=MUTED, linestyle="--", linewidth=1.1, zorder=2)
    ax.set_title("Season rainfall vs each field's own 5-year normal")
    ax.set_ylabel("% of normal (dashed = 100)")
    ax.set_ylim(0, max(140.0, float(yearly["rain_pct"].max()) * 1.18))
    ax.grid(axis="y", color=GRID, zorder=0)
    ax.set_axisbelow(True)

    ax = axes[1, 1]
    if not board.empty:
        for crop, group in board.groupby("crop"):
            ax.plot(
                group["year"],
                group["season_change_pct"],
                marker="o",
                linewidth=2.0,
                markersize=6,
                label=crop,
                color=CROP_COLORS_PLOT.get(crop, "#8C8C8C"),
                zorder=3,
            )
        ax.axhline(0, color=MUTED, linewidth=1.0, zorder=2)
        ax.legend(frameon=False, fontsize=9, loc="upper left")
        ax.set_xticks(sorted(board["year"].unique()))
    ax.set_title("May-October board change, front-month")
    ax.set_ylabel("% change")
    ax.grid(color=GRID, zorder=0)
    ax.set_axisbelow(True)

    fig.suptitle(
        f"{meta['label']} panel: field signal and board, 2021-2025",
        x=0.01,
        y=0.995,
        ha="left",
        fontsize=13,
        fontweight="bold",
    )
    fig.tight_layout(rect=(0, 0, 1, 0.965))
    ensure_dirs()
    out = FIGURE_DIR / f"{meta['prefix']}season_signal.png"
    fig.savefig(out, dpi=200, bbox_inches="tight")
    plt.close(fig)
    print(f"wrote {out}")
    return out


def _band(value: float) -> str:
    for ceiling, label in RISK_BANDS:
        if value < ceiling:
            return label
    return "High"


def market_board() -> Path:
    daily = read_table("market_daily_long.csv")
    ratios = read_table("market_ratios.csv")
    summary = read_table("market_summary.csv")
    daily["date"] = pd.to_datetime(daily["date"])
    ratios["date"] = pd.to_datetime(ratios["date"])

    labels = {
        "ZC=F": "Corn",
        "ZW=F": "Chicago wheat",
        "ZS=F": "Soybeans",
        "ZM=F": "Soybean meal",
        "ZL=F": "Soybean oil",
        "KE=F": "KC wheat",
    }
    colors = {
        "ZC=F": "#C9862B",
        "ZW=F": "#6A5A8C",
        "ZS=F": "#3F7D3F",
        "ZM=F": "#7A5C3E",
        "ZL=F": "#C2A33B",
        "KE=F": "#4B3F66",
    }

    fig = plt.figure(figsize=(11.5, 7.4))
    grid = fig.add_gridspec(2, 2, height_ratios=(1.15, 1.0), hspace=0.45, wspace=0.22)

    start = daily["date"].max() - pd.Timedelta(days=365 * 5)
    window = daily[daily["date"] >= start]
    years = mdates.YearLocator()

    ax = fig.add_subplot(grid[0, :])
    for symbol in ["ZC=F", "ZW=F", "ZS=F"]:
        subset = window[window["symbol"] == symbol]
        if subset.empty:
            continue
        ax.plot(subset["date"], subset["close"], linewidth=1.8, label=labels[symbol],
                color=colors[symbol], zorder=3)
        last = subset.iloc[-1]
        ax.annotate(
            f"{labels[symbol]} {last['close']:.0f}",
            xy=(last["date"], last["close"]),
            xytext=(6, 0),
            textcoords="offset points",
            fontsize=8.5,
            color=colors[symbol],
            va="center",
            annotation_clip=False,
        )
    ax.set_title("Continuous front-month board, last five years (cents/bu)")
    ax.xaxis.set_major_locator(years)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    ax.grid(color=GRID, zorder=0)
    ax.set_axisbelow(True)
    ax.margins(x=0.02, y=0.12)

    ax = fig.add_subplot(grid[1, 0])
    series = ratios[(ratios["date"] >= start)].dropna(subset=["soy_corn_ratio"])
    ax.plot(series["date"], series["soy_corn_ratio"], color="#3F7D3F", linewidth=1.8, zorder=3)
    ax.axhline(2.4, color=MUTED, linestyle="--", linewidth=1.1, zorder=2)
    ax.annotate(
        "2.4 acreage pivot",
        xy=(0.99, 2.4),
        xycoords=("axes fraction", "data"),
        xytext=(0, -7),
        textcoords="offset points",
        ha="right",
        va="top",
        fontsize=8,
        color=MUTED,
        bbox=dict(boxstyle="round,pad=0.2", facecolor="white", edgecolor="none", alpha=0.85),
    )
    ax.set_title("Soybean / corn price ratio")
    ax.set_ylabel("Ratio")
    ax.xaxis.set_major_locator(years)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    ax.grid(color=GRID, zorder=0)
    ax.set_axisbelow(True)

    ax = fig.add_subplot(grid[1, 1])
    crush = ratios[(ratios["date"] >= start)].dropna(subset=["crush_margin_usd_bu"])
    ax.plot(crush["date"], crush["crush_margin_usd_bu"], color="#C9862B", linewidth=1.8, zorder=3)
    ax.fill_between(crush["date"], crush["crush_margin_usd_bu"], 0,
                    color="#C9862B", alpha=0.14, zorder=2)
    ax.axhline(0, color=MUTED, linewidth=1.0, zorder=2)
    ax.set_title("Board crush margin (0.022 x meal + 0.11 x oil - beans)")
    ax.set_ylabel("$ per bushel")
    ax.xaxis.set_major_locator(years)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    ax.grid(color=GRID, zorder=0)
    ax.set_axisbelow(True)

    if not summary.empty:
        latest = summary.set_index("symbol")
        pieces = []
        for symbol in ["ZC=F", "ZS=F", "ZW=F"]:
            if symbol in latest.index:
                row = latest.loc[symbol]
                pieces.append(
                    f"{labels[symbol]} {row['last_close']:.0f} ({row['change_30d_pct']:+.1f}% 30d)"
                )
        fig.text(0.01, 0.005, "  ·  ".join(pieces), fontsize=9, color=MUTED)

    fig.suptitle(
        "Board read: front-month prices, the soy/corn pivot, and crush economics",
        x=0.01,
        ha="left",
        fontsize=13,
        fontweight="bold",
    )
    ensure_dirs()
    out = FIGURE_DIR / "market_board.png"
    fig.savefig(out, dpi=200, bbox_inches="tight")
    plt.close(fig)
    print(f"wrote {out}")
    return out


def panel_compare(output: str = "panel_compare.png") -> Path:
    """Soybean and corn panels on the same axes, so the two reads are comparable."""
    risk = read_table("field_risk.csv")
    risk = risk[risk["grower"].isin(PANELS)]
    if risk.empty:
        raise SystemExit("both panels are required for the comparison figure")

    fig, axes = plt.subplots(1, 2, figsize=(11.5, 4.4))
    for grower, meta in PANELS.items():
        panel = risk[risk["grower"] == grower]
        if panel.empty:
            raise SystemExit(f"{grower} has no risk rows")
        yearly = pd.DataFrame(
            [
                {
                    "year": int(year),
                    "risk": float(np.average(g["risk_score"], weights=g["acres"])),
                    "ndvi": float(np.average(g["ndvi_peak_window"], weights=g["acres"])),
                }
                for year, g in panel.groupby("year")
            ]
        ).sort_values("year")
        axes[0].plot(
            yearly["year"],
            yearly["risk"],
            marker="o",
            color=meta["color"],
            linewidth=2.2,
            label=f"{meta['label']} panel",
        )
        axes[1].plot(
            yearly["year"],
            yearly["ndvi"],
            marker="o",
            color=meta["color"],
            linewidth=2.2,
            label=f"{meta['label']} panel",
        )

    axes[0].set_title("Acreage-weighted supply risk")
    axes[0].set_ylabel("Index (0-100)")
    axes[0].set_ylim(0, 100)
    axes[1].set_title("Peak-window canopy vigor (NDVI)")
    axes[1].set_ylabel("NDVI")
    axes[1].set_ylim(0.2, 0.9)
    for ax in axes:
        ax.set_xlabel("Season")
        ax.set_xticks(sorted(risk["year"].unique()))
        ax.grid(color=GRID, zorder=0)
        ax.set_axisbelow(True)
        ax.spines[["top", "right"]].set_visible(False)
        ax.legend(frameon=False, loc="best")

    fig.suptitle(
        "Soybean and corn panels, 2021-2025: same method, same nine states",
        x=0.01,
        y=0.995,
        ha="left",
        fontsize=13,
        fontweight="bold",
    )
    fig.tight_layout(rect=(0, 0, 1, 0.955))
    ensure_dirs()
    out = FIGURE_DIR / output
    fig.savefig(out, dpi=200, bbox_inches="tight")
    plt.close(fig)
    print(f"wrote {out}")
    return out


def main() -> int:
    panel_risk_map("us-soy-panel")
    season_signal("us-soy-panel")
    market_board()
    panel_risk_map("us-corn-panel")
    season_signal("us-corn-panel")
    panel_compare()
    print(f"\nFigures in {FIGURE_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

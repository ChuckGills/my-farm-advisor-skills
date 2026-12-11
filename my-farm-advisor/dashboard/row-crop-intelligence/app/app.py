"""Row Crop Intelligence Dashboard - Streamlit application.

Run from the repository:

    export DATA_PIPELINE_DATA_ROOT=/path/to/runtime
    streamlit run my-farm-advisor/dashboard/row-crop-intelligence/app/app.py

The app reads the tables written by ``scripts/row_crop_intelligence/run.py``.
Every number traces to a runtime CSV; nothing is recomputed in the browser.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import pydeck as pdk
from plotly.subplots import make_subplots
import streamlit as st
from shapely.geometry import mapping

from data import (
    available_years,
    load_boundaries,
    load_manifest,
    load_optional,
    load_states,
    load_table,
)

st.set_page_config(
    page_title="Row Crop Intelligence",
    page_icon="🌾",
    layout="wide",
)

CORN = "#C9862B"
SOY = "#3F7D3F"
# Wheat sits next to corn in the legend, so it gets a muted violet instead of
# a second gold that reads as corn at marker size.
WHEAT = "#6A5A8C"
# Categorical palette for the nine panel states; distinct in hue and lightness
# so a stacked histogram still separates when states overlap.
STATE_COLORS = {
    "IA": "#4C78A8",
    "IL": "#F58518",
    "IN": "#54A24B",
    "MN": "#B279A2",
    "MO": "#E45756",
    "NE": "#72B7B2",
    "OH": "#EECA3B",
    "SD": "#9D755D",
    "WI": "#BAB0AC",
}
INK = "#1F2933"
MUTED = "#6B7280"
GRID = "#E4E8EC"
# "Unknown" is a real CDL outcome (unclassified pixel), not a placeholder, so it
# gets a neutral grey instead of falling through to a Plotly default hue.
CROP_COLORS = {
    "Corn": CORN,
    "Soybeans": SOY,
    "Wheat": WHEAT,
    "Other": "#8C8C8C",
    "Unknown": "#9AA3AD",
}
RISK_COLORS = {"Low": "#2E7D32", "Moderate": "#C9A227", "Elevated": "#E07B39", "High": "#C0392B"}
RISK_STOPS = [(46.0, "#2E7D32"), (106.0, "#C9A227"), (150.0, "#E07B39"), (190.0, "#C0392B")]
# Drainage is an ordinal property, so it gets one ordered blue ramp rather than
# five unrelated hues: pale = freely draining, dark = waterlogged.
DRAINAGE_ORDER = [
    "excessively drained",
    "somewhat excessively drained",
    "well drained",
    "moderately well drained",
    "somewhat poorly drained",
    "poorly drained",
    "very poorly drained",
]
DRAINAGE_SHORT = {
    "excessively drained": "excessively",
    "somewhat excessively drained": "somewhat excessive",
    "well drained": "well",
    "moderately well drained": "moderately well",
    "somewhat poorly drained": "somewhat poor",
    "poorly drained": "poorly",
    "very poorly drained": "very poor",
}
DRAINAGE_COLORS = dict(
    zip(
        (DRAINAGE_SHORT[c] for c in DRAINAGE_ORDER),
        ["#EFF3FF", "#C6DBEF", "#9ECAE1", "#6BAED6", "#3182BD", "#08519C", "#08306B"],
    )
)


def _hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))


def risk_rgb(value: float, alpha: int = 205) -> list[int]:
    """Green-to-red ramp for the risk score (0-100)."""
    if value != value:
        return [150, 150, 150, alpha]
    scaled = max(0.0, min(1.0, value / 100.0)) * 190.0
    for (x0, c0), (x1, c1) in zip(RISK_STOPS, RISK_STOPS[1:]):
        if scaled <= x1:
            t = max(0.0, min(1.0, (scaled - x0) / (x1 - x0)))
            a, b = _hex_to_rgb(c0), _hex_to_rgb(c1)
            return [int(a[i] + (b[i] - a[i]) * t) for i in range(3)] + [alpha]
    return [192, 57, 43, alpha]


def _ramp(value: float, lo: float, hi: float, c0: str, c1: str, alpha: int = 205) -> list[int]:
    """Linear RGB interpolation between two hex colours, clamped at both ends."""
    if value != value:
        return [150, 150, 150, alpha]
    t = 0.0 if hi <= lo else max(0.0, min(1.0, (value - lo) / (hi - lo)))
    a, b = _hex_to_rgb(c0), _hex_to_rgb(c1)
    return [int(a[i] + (b[i] - a[i]) * t) for i in range(3)] + [alpha]


def ndvi_rgb(value: float, lo: float, hi: float) -> list[int]:
    """Light to dark green: a single-hue ramp reads as "more canopy"."""
    return _ramp(value, lo, hi, "#D9F0D3", "#005A32")


def soil_rgb(value: float) -> list[int]:
    """Fragile red at 40 through resilient green at 100."""
    return _ramp(value, 40.0, 100.0, "#C0392B", "#1B5E20")


def rain_rgb(value: float) -> list[int]:
    """Rainfall anomaly in points, on the same brown-to-teal scale as the
    Weather page heatmap: brown dry, near-white normal, teal wet."""
    if value != value:
        return [150, 150, 150, 205]
    if value < 0:
        return _ramp(value, -30.0, 0.0, "#8C510A", "#F2F2EE")
    return _ramp(value, 0.0, 30.0, "#F2F2EE", "#01665E")


def risk_hex(value: float) -> str:
    """Plotly marker colour for a 0-100 risk value (plotly needs CSS strings)."""
    return "#%02X%02X%02X" % tuple(risk_rgb(value)[:3])


def style(fig: go.Figure, *, height: int = 380) -> go.Figure:
    fig.update_layout(
        height=height,
        margin=dict(l=10, r=10, t=55, b=55),
        paper_bgcolor="white",
        plot_bgcolor="white",
        font=dict(color=INK, size=12),
        legend=dict(orientation="h", yanchor="top", y=-0.22, x=0, title_text=""),
    )
    fig.update_xaxes(gridcolor=GRID, zeroline=False)
    fig.update_yaxes(gridcolor=GRID, zeroline=False)
    return fig


@st.cache_data(show_spinner=False)
def panel_data() -> pd.DataFrame:
    return load_table("field_season_metrics.csv")


@st.cache_data(show_spinner=False)
def risk_data() -> pd.DataFrame:
    return load_table("field_risk.csv")


@st.cache_data(show_spinner=False)
def soil_data() -> pd.DataFrame:
    return load_table("soil_scores.csv")


def kpi(label: str, value: str, help_text: str | None = None) -> None:
    st.metric(label, value, help=help_text)


def fmt_int(value: float) -> str:
    return f"{value:,.0f}"


def overview(panel: pd.DataFrame, risk: pd.DataFrame, grower: str, year: int) -> None:
    st.title("Row Crop Intelligence")
    st.caption(
        "Field-level supply risk for a corn / soybean / wheat book, set against the CBOT board "
        "and USDA condition data."
    )

    subset = risk[(risk["grower"] == grower) & (risk["year"] == year)]
    if subset.empty:
        st.warning("No risk rows for this grower and year.")
        return

    market = load_optional("market_summary.csv")
    nass = load_optional("nass_condition_index.csv")
    ratios = load_optional("market_ratios.csv")

    corn_ge = np.nan
    if not nass.empty:
        corn = nass[(nass["commodity"] == "corn") & (nass["states_reporting"] >= 5)]
        if not corn.empty:
            corn_ge = float(corn.sort_values("week_ending")["ge_pct_weighted"].iloc[-1])

    corn = market[market["symbol"] == "ZC=F"] if not market.empty else pd.DataFrame()
    soy = market[market["symbol"] == "ZS=F"] if not market.empty else pd.DataFrame()
    wheat = market[market["symbol"] == "ZW=F"] if not market.empty else pd.DataFrame()
    ratio_now = np.nan
    crush_now = np.nan
    if not ratios.empty:
        ratio_now = float(ratios["soy_corn_ratio"].dropna().iloc[-1])
        crush_now = float(ratios["crush_margin_usd_bu"].dropna().iloc[-1])

    cols = st.columns(6)
    with cols[0]:
        kpi("Fields", fmt_int(subset["field_id"].nunique()), "Panel fields in this grower")
    with cols[1]:
        kpi("Acres", fmt_int(subset["acres"].sum()), "Sum of field acres")
    with cols[2]:
        weight = subset["acres"].fillna(0.0)
        risk_now = (
            float(np.average(subset["risk_score"], weights=weight))
            if weight.sum() > 0
            else float(subset["risk_score"].mean())
        )
        kpi("Supply risk", f"{risk_now:.0f}", "Acreage-weighted 0-100 index")
    with cols[3]:
        high = int(subset["risk_band"].isin(["Elevated", "High"]).sum())
        kpi("Elevated + high", f"{high}", "Fields at elevated or high risk")
    with cols[4]:
        kpi("Corn G/E", f"{corn_ge:.0f}%" if corn_ge == corn_ge else "n/a", "USDA good+excellent, latest week")
    with cols[5]:
        kpi("Soy/corn", f"{ratio_now:.2f}" if ratio_now == ratio_now else "n/a", "Front-month price ratio")

    cols2 = st.columns(4)
    with cols2[0]:
        if not corn.empty:
            kpi("Corn", f"{corn['last_close'].iloc[0]:.0f} ¢", f"{corn['change_30d_pct'].iloc[0]:+.1f}% 30d")
    with cols2[1]:
        if not soy.empty:
            kpi("Soybeans", f"{soy['last_close'].iloc[0]:.0f} ¢", f"{soy['change_30d_pct'].iloc[0]:+.1f}% 30d")
    with cols2[2]:
        if not wheat.empty:
            kpi("Wheat", f"{wheat['last_close'].iloc[0]:.0f} ¢", f"{wheat['change_30d_pct'].iloc[0]:+.1f}% 30d")
    with cols2[3]:
        kpi("Board crush", f"${crush_now:.2f}/bu" if crush_now == crush_now else "n/a", "Meal + oil minus beans")

    st.divider()
    left, right = st.columns([1.15, 1])

    with left:
        # Acreage-weighted, to match the KPI above and the map below.
        yearly = (
            risk[risk["grower"] == grower]
            .groupby("year", as_index=False)
            .apply(
                lambda g: pd.Series(
                    {
                        "risk": np.average(
                            g["risk_score"], weights=g["acres"].fillna(0.0)
                        )
                        if g["acres"].fillna(0.0).sum() > 0
                        else g["risk_score"].mean(),
                        "ndvi": np.average(
                            g["ndvi_peak_window"], weights=g["acres"].fillna(0.0)
                        )
                        if g["acres"].fillna(0.0).sum() > 0
                        else g["ndvi_peak_window"].mean(),
                    }
                ),
                include_groups=False,
            )
            .reset_index()
        )
        # Risk is a 0-100 index and NDVI is a 0-1 ratio. One shared axis squashed
        # both, and a second y-axis on the same grid invites misreading, so the
        # two get their own stacked panels.
        fig = make_subplots(
            rows=2,
            cols=1,
            shared_xaxes=True,
            vertical_spacing=0.14,
            row_heights=[0.6, 0.4],
        )
        fig.add_bar(
            x=yearly["year"],
            y=yearly["risk"],
            marker_color=[risk_hex(v) for v in yearly["risk"]],
            name="Supply risk",
            hovertemplate="%{x}: %{y:.0f}<extra></extra>",
            row=1,
            col=1,
        )
        fig.add_scatter(
            x=yearly["year"],
            y=yearly["ndvi"],
            mode="lines+markers",
            name="Peak-window NDVI",
            line=dict(color=SOY, width=2),
            marker=dict(size=7),
            hovertemplate="%{x}: %{y:.2f}<extra></extra>",
            row=2,
            col=1,
        )
        for threshold in (35.0, 55.0):
            fig.add_hline(
                y=threshold,
                line_dash="dot",
                line_color=MUTED,
                line_width=1,
                row=1,
                col=1,
            )
        fig.update_yaxes(title_text="Risk index", range=[0, 100], row=1, col=1)
        fig.update_yaxes(
            title_text="Peak NDVI", range=[0.2, 0.8], dtick=0.1, row=2, col=1
        )
        fig.update_layout(title="Supply risk and crop vigor by season")
        st.plotly_chart(style(fig, height=430))
        st.caption(
            "Dotted lines: 35 and 55, the moderate and elevated risk thresholds."
        )

    with right:
        bands = (
            subset.groupby("risk_band", as_index=False)
            .agg(fields=("field_id", "nunique"), acres=("acres", "sum"))
        )
        order = ["Low", "Moderate", "Elevated", "High"]
        bands["risk_band"] = pd.Categorical(bands["risk_band"], order, ordered=True)
        bands = bands.sort_values("risk_band")
        # Height is acres; the field count rides in the label and hover so the
        # bar is never read as "fields" and the count is never lost.
        fig = px.bar(
            bands,
            x="risk_band",
            y="acres",
            color="risk_band",
            color_discrete_map=RISK_COLORS,
            text="acres",
            custom_data=["fields"],
            labels={"risk_band": "", "acres": "Acres", "fields": "Fields"},
        )
        fig.update_traces(
            texttemplate="%{text:,.0f} ac",
            textposition="outside",
            hovertemplate="%{x}: %{y:,.0f} ac in %{customdata[0]} fields<extra></extra>",
        )
        fig.update_layout(
            title=f"Acres by risk band, {year}",
            showlegend=False,
            yaxis_range=[0, float(bands["acres"].max()) * 1.18],
        )
        st.plotly_chart(style(fig))
        st.caption("Bar height is acres; hover shows the field count behind it.")

    st.subheader("Read of the season")
    scoped = risk[(risk["grower"] == grower) & (risk["year"] == year)]
    top_state = (
        scoped.groupby("state")
        .apply(
            lambda g: np.average(g["risk_score"], weights=g["acres"].fillna(0.0))
            if g["acres"].fillna(0.0).sum() > 0
            else g["risk_score"].mean(),
            include_groups=False,
        )
        .sort_values(ascending=False)
    )
    worst = subset.sort_values("risk_score", ascending=False).head(3)
    lines = [
        f"**{fmt_int(subset['acres'].sum())} acres** across **{subset['field_id'].nunique()} fields** "
        f"carry an acreage-weighted supply risk of **{risk_now:.0f}/100** in {year}."
    ]
    if len(top_state) >= 2:
        lines.append(
            f"**{top_state.index[0]}** is the highest-risk state at {top_state.iloc[0]:.0f}; "
            f"**{top_state.index[-1]}** is the lowest at {top_state.iloc[-1]:.0f}."
        )
    elif len(top_state) == 1:
        lines.append(
            f"The grower sits in one state, **{top_state.index[0]}**, at "
            f"{top_state.iloc[0]:.0f}/100 risk."
        )
    if not worst.empty:
        names = ", ".join(
            f"{row.field_id} ({row.state}, {row.risk_score:.0f})" for row in worst.itertuples()
        )
        lines.append(f"Highest-risk fields: {names}.")
    if corn_ge == corn_ge:
        lines.append(
            f"The national corn crop is rated **{corn_ge:.0f}% good/excellent**; "
            "compare that with the field-level signal before leaning on either one."
        )
    if ratio_now == ratio_now:
        lean = "soybeans" if ratio_now >= 2.4 else "corn"
        lines.append(
            f"The front-month soybean/corn ratio is **{ratio_now:.2f}**, historically "
            f"{'favouring' if lean == 'soybeans' else 'favouring corn over'} soybean acres."
        )
    st.markdown("\n\n".join(f"- {line}" for line in lines))


def panel_map(risk: pd.DataFrame, soil: pd.DataFrame, grower: str, year: int) -> None:
    st.title("Panel map")
    st.caption("Every sampled field, colored by the metric you pick. Hover for field detail.")

    boundaries = load_boundaries(grower)
    if boundaries.empty:
        st.warning("No field boundaries found for this grower.")
        return

    latest = risk[(risk["grower"] == grower) & (risk["year"] == year)].copy()
    if latest.empty:
        st.warning("No risk rows for this year.")
        return
    # field_risk.csv already carries soil_score; only drainage needs the soil table.
    latest = latest.merge(soil[["field_id", "soil_drainage"]], on="field_id", how="left")
    latest["rain_anomaly_pct"] = latest["rain_mm_pct_of_norm"] - 100.0

    metric = st.selectbox(
        "Color fields by",
        options=[
            "Supply risk (0-100)",
            "Peak-window NDVI",
            "Soil resilience (0-100)",
            "Rain vs 5-year normal (%)",
        ],
    )
    metric_col = {
        "Supply risk (0-100)": "risk_score",
        "Peak-window NDVI": "ndvi_peak_window",
        "Soil resilience (0-100)": "soil_score",
        "Rain vs 5-year normal (%)": "rain_anomaly_pct",
    }[metric]

    states = sorted(latest["state"].dropna().unique())
    chosen = st.multiselect("States", states, default=states)

    frame = latest[latest["state"].isin(chosen)].merge(
        boundaries[["field_id", "geometry"]], on="field_id", how="inner"
    )
    if frame.empty:
        st.warning("No mapped fields for this selection.")
        return
    # The pandas merge above drops the GeoDataFrame type; restore it for bounds.
    frame = gpd.GeoDataFrame(frame, geometry="geometry", crs="EPSG:4326")

    bounds = frame.total_bounds
    values = frame[metric_col].astype(float)
    # Colours and the legend key are built from the same functions so the map
    # and its key cannot drift apart.
    if metric_col == "risk_score":
        colors = [
            [*_hex_to_rgb(RISK_COLORS.get(str(band), "#9AA3AD")), 215]
            for band in frame["risk_band"]
        ]
        key = [
            (RISK_COLORS["Low"], "Low < 35"),
            (RISK_COLORS["Moderate"], "Moderate 35-55"),
            (RISK_COLORS["Elevated"], "Elevated 55-75"),
            (RISK_COLORS["High"], "High > 75"),
        ]
    elif metric_col == "ndvi_peak_window":
        lo, hi = float(values.min()), float(values.max())
        colors = [ndvi_rgb(v, lo, hi) for v in values]
        hexes = ["#%02X%02X%02X" % tuple(ndvi_rgb(v, lo, hi)[:3]) for v in (lo, (lo + hi) / 2, hi)]
        key = list(zip(hexes, [f"{lo:.2f}", f"{(lo + hi) / 2:.2f}", f"{hi:.2f}"]))
    elif metric_col == "soil_score":
        colors = [soil_rgb(v) for v in values]
        hexes = ["#%02X%02X%02X" % tuple(soil_rgb(v)[:3]) for v in (40, 70, 100)]
        key = list(zip(hexes, ["40 fragile", "70", "100 resilient"]))
    else:
        colors = [rain_rgb(v) for v in values]
        hexes = ["#%02X%02X%02X" % tuple(rain_rgb(v)[:3]) for v in (-30, 0, 30)]
        key = list(zip(hexes, ["30% drier", "normal", "30% wetter"]))

    frame = frame.reset_index(drop=True).assign(
        fill_color=colors, display_value=values.round(2).astype(float)
    )
    # Build the FeatureCollection by hand: pandas' to_json chokes on the
    # list-valued colour column, and pydeck needs plain Python scalars.
    geojson = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": mapping(row.geometry),
                "properties": {
                    "field_id": str(row.field_id),
                    "state": str(row.state),
                    "crop": str(row.crop),
                    "acres": float(row.acres),
                    "display_value": float(row.display_value),
                    "fill_color": [int(channel) for channel in row.fill_color],
                },
            }
            for row in frame.itertuples(index=False)
        ],
    }

    # Fit the field extent in the deck viewport. deck.gl tiles are 512 px, so the
    # Mercator world is 512 * 2**zoom px wide; latitude is stretched by 1/cos(lat).
    # Size the canvas to the data first, otherwise a tall panel sits in a wide
    # frame with dead space on both sides.
    center_lat = float((bounds[1] + bounds[3]) / 2)
    span_lon = max(bounds[2] - bounds[0], 1e-3) * 1.35
    span_lat = max(bounds[3] - bounds[1], 1e-3) * 1.35
    stretch = 1.0 / np.cos(np.radians(center_lat))
    map_height = 720.0
    map_width = float(np.clip(map_height * span_lon / (span_lat * stretch), 420.0, 1140.0))
    z_lon = np.log2(map_width * 360.0 / (512.0 * span_lon))
    z_lat = np.log2(
        map_height * 360.0 * np.cos(np.radians(center_lat)) / (512.0 * span_lat)
    )
    zoom = float(np.clip(min(z_lon, z_lat), 3.5, 13.5))
    view = pdk.ViewState(
        latitude=float((bounds[1] + bounds[3]) / 2),
        longitude=float((bounds[0] + bounds[2]) / 2),
        zoom=zoom,
        pitch=0,
    )
    layers = []
    states_layer = load_states()
    if not states_layer.empty:
        keep = states_layer[states_layer["state_code"].isin(chosen)]
        if not keep.empty:
            layers.append(
                pdk.Layer(
                    "GeoJsonLayer",
                    data={
                        "type": "FeatureCollection",
                        "features": [
                            {
                                "type": "Feature",
                                "geometry": mapping(row.geometry),
                                "properties": {"state_code": str(row.state_code)},
                            }
                            for row in keep.itertuples(index=False)
                        ],
                    },
                    get_fill_color=[246, 247, 248, 140],
                    get_line_color=[150, 160, 172, 210],
                    line_width_min_pixels=1,
                    pickable=False,
                )
            )

    polygon_layer = pdk.Layer(
        "GeoJsonLayer",
        data=geojson,
        get_fill_color="properties.fill_color",
        get_line_color=[255, 255, 255, 200],
        line_width_min_pixels=1,
        pickable=True,
        auto_highlight=True,
    )
    # At belt scale a 100-acre field is under a pixel wide. A centroid dot per
    # field, sized by acreage and floored at a few pixels, keeps every field on
    # the map at national zoom while the polygons carry shape up close.
    # Centroids in a metre-based equal-area CRS: a geographic-CRS centroid is
    # meaningless and shapely warns about it.
    centroids = (
        frame.to_crs(5070).geometry.centroid.to_crs(4326)
    )
    points = [
        {
            "field_id": str(row.field_id),
            "state": str(row.state),
            "crop": str(row.crop),
            "acres": float(row.acres),
            "display_value": float(row.display_value),
            "fill_color": [int(channel) for channel in row.fill_color],
            "lon": float(point.x),
            "lat": float(point.y),
            "radius_m": float(np.sqrt(max(row.acres, 1.0) * 4046.86 / np.pi)),
        }
        for row, point in zip(frame.itertuples(index=False), centroids)
    ]
    dot_layer = pdk.Layer(
        "ScatterplotLayer",
        data=points,
        get_position="[lon, lat]",
        get_fill_color="fill_color",
        get_radius="radius_m",
        radius_min_pixels=6,
        radius_max_pixels=24,
        stroked=True,
        get_line_color=[255, 255, 255, 220],
        line_width_min_pixels=1,
        pickable=True,
        auto_highlight=True,
    )
    tooltip = {
        "html": (
            "<b>{field_id}</b><br/>{state} · {crop} · {acres} ac<br/>"
            + metric
            + ": {display_value}"
        )
    }
    st.pydeck_chart(
        pdk.Deck(
            layers=[*layers, polygon_layer, dot_layer],
            initial_view_state=view,
            map_style="https://basemaps.cartocdn.com/gl/positron-gl-style/style.json",
            tooltip=tooltip,
            width=int(map_width),
            height=int(map_height),
        ),
        height=int(map_height),
    )

    st.caption(
        "Field polygons from USDA Crop Sequence Boundaries. Basemap: CARTO Positron. "
        f"Colour scale: {metric}."
    )

    # pydeck has no legend, so print the colour key the dots are drawn from.
    swatches = " ".join(
        f"<span style='display:inline-block;width:14px;height:14px;border-radius:3px;"
        f"background:{colour};vertical-align:middle;margin-right:4px'></span>"
        f"<span style='margin-right:16px;vertical-align:middle'>{label}</span>"
        for colour, label in key
    )
    st.markdown(
        f"<div style='font-size:0.85rem;color:{MUTED};margin-top:-0.4rem'>{swatches}</div>",
        unsafe_allow_html=True,
    )

    st.subheader("Highest-risk fields")
    table = latest.sort_values("risk_score", ascending=False).head(15)
    st.dataframe(
        table[
            [
                "field_id",
                "state",
                "crop",
                "acres",
                "risk_score",
                "risk_band",
                "ndvi_peak_window",
                "rain_mm_pct_of_norm",
                "hot_days",
                "longest_dry_spell",
                "soil_score",
            ]
        ].round(2),
        hide_index=True,
    )


def crop_health(panel: pd.DataFrame, risk: pd.DataFrame, grower: str, year: int) -> None:
    st.title("Crop health")
    st.caption("Sentinel-2 NDVI, cloud-screened per scene, compared within the grower's own fields.")

    scenes = load_optional("ndvi_scene_series.csv")
    if scenes.empty:
        st.warning("ndvi_scene_series.csv is missing; rerun the panel build.")
        return
    scenes["date"] = pd.to_datetime(scenes["date"])
    scenes["doy"] = scenes["date"].dt.day_of_year
    meta = panel[["field_id", "state", "crop"]].drop_duplicates("field_id")
    scenes = scenes.merge(meta, on="field_id", how="left")

    states = sorted(panel[panel["grower"] == grower]["state"].dropna().unique())
    state = st.selectbox("State", ["All states"] + states)
    crop = st.selectbox("Crop", ["All crops"] + sorted(panel["crop"].dropna().unique().tolist()))

    subset = scenes[scenes["year"] == year]
    if state != "All states":
        subset = subset[subset["state"] == state]
    if crop != "All crops":
        subset = subset[subset["crop"] == crop]

    left, right = st.columns(2)
    with left:
        # Min-to-max spans nearly the whole NDVI range once 100 fields are in the
        # panel, which greys out the plot; the 10th-90th percentile band shows the
        # spread of a typical field instead.
        grouped = subset.groupby("doy")["ndvi"]
        curve = grouped.mean().rename("mean").to_frame()
        curve["p10"] = grouped.quantile(0.10)
        curve["p90"] = grouped.quantile(0.90)
        curve = curve.reset_index()
        fig = go.Figure()
        fig.add_scatter(
            x=curve["doy"], y=curve["p90"], line=dict(width=0), showlegend=False, hoverinfo="skip"
        )
        fig.add_scatter(
            x=curve["doy"],
            y=curve["p10"],
            fill="tonexty",
            fillcolor="rgba(63,125,63,0.16)",
            line=dict(width=0),
            name="10th-90th percentile",
            hoverinfo="skip",
        )
        fig.add_scatter(
            x=curve["doy"],
            y=curve["mean"],
            mode="lines+markers",
            name=f"{year} mean",
            line=dict(color=SOY, width=2.5),
        )
        fig.update_layout(
            title=f"Season NDVI curve, {year}" + (f" · {state}" if state != "All states" else ""),
            xaxis_title="Day of year",
            yaxis_title="NDVI",
        )
        st.plotly_chart(style(fig))

    with right:
        yearly = panel[(panel["grower"] == grower)]
        if state != "All states":
            yearly = yearly[yearly["state"] == state]
        if crop != "All crops":
            yearly = yearly[yearly["crop"] == crop]
        # CDL leaves a few fields unclassified; a single-observation "Unknown"
        # box would be a flat line, so keep the box plot to real crops.
        yearly = yearly[yearly["crop"].isin(["Corn", "Soybeans", "Wheat"])]
        fig = px.box(
            yearly,
            x="year",
            y="ndvi_peak_window",
            color="crop",
            color_discrete_map=CROP_COLORS,
            points="outliers",
            labels={"year": "", "ndvi_peak_window": "Peak-window NDVI", "crop": ""},
        )
        fig.update_layout(title="Peak-window NDVI by season")
        st.plotly_chart(style(fig))

    left, right = st.columns(2)
    with left:
        scatter = panel[(panel["grower"] == grower)].copy()
        # The sampled fields are soybean-belt cropland, but a given season's CDL
        # class can be hay, pasture, or fallow. Keep the real label in the tooltip
        # and collapse the tail into "Other" so the legend stays readable.
        major = {"Corn", "Soybeans", "Wheat"}
        scatter["crop_group"] = scatter["crop"].where(scatter["crop"].isin(major), "Other")
        fig = px.scatter(
            scatter,
            x="rain_mm_pct_of_norm",
            y="ndvi_peak_window",
            color="crop_group",
            color_discrete_map=CROP_COLORS,
            size="acres",
            size_max=22,
            hover_data=["field_id", "state", "year", "crop"],
            labels={
                "rain_mm_pct_of_norm": "Season rainfall (% of field normal)",
                "ndvi_peak_window": "Peak-window NDVI",
                "crop_group": "",
                "crop": "CDL class",
            },
        )
        fig.add_vline(x=100, line_dash="dot", line_color=MUTED)
        fig.update_layout(title="Crop vigor against rainfall anomaly")
        st.plotly_chart(style(fig))

    with right:
        heat = (
            panel[panel["grower"] == grower]
            .groupby(["state", "year"])["ndvi_peak_window"]
            .mean()
            .reset_index()
        )
        pivot = heat.pivot(index="state", columns="year", values="ndvi_peak_window")
        fig = px.imshow(
            pivot,
            color_continuous_scale="YlGn",
            # A 0.2-0.85 window keeps the cells light enough for the printed
            # values to stay black-on-green legible.
            zmin=0.2,
            zmax=0.85,
            aspect="auto",
            text_auto=".2f",
            labels=dict(x="", y="", color="NDVI"),
        )
        fig.update_traces(textfont=dict(size=10, color="#1F2933"))
        fig.update_layout(title="Mean peak-window NDVI by state and season")
        st.plotly_chart(style(fig))

    st.info(
        "NDVI is a canopy-greenness index, not a yield forecast. Use it to rank fields and "
        "spot stress windows; confirm with weather and soil before acting."
    )


def weather_view(panel: pd.DataFrame, risk: pd.DataFrame, grower: str, year: int) -> None:
    st.title("Weather")
    st.caption("NASA POWER daily data aggregated to the panel: GDD accumulation and rainfall anomalies.")

    weather = load_optional("weather_daily_panel.csv")
    if weather.empty:
        st.warning("weather_daily_panel.csv is missing; rerun the panel build.")
        return
    weather["date"] = pd.to_datetime(weather["date"])
    weather["doy"] = weather["date"].dt.day_of_year

    states = sorted(panel[panel["grower"] == grower]["state"].dropna().unique())
    state = st.selectbox("State", states)

    left, right = st.columns(2)
    with left:
        fig = go.Figure()
        for yr, group in weather[weather["state"] == state].groupby("year"):
            group = group.sort_values("doy")
            selected = int(yr) == int(year)
            fig.add_scatter(
                x=group["doy"],
                y=group["cum_gdd"],
                mode="lines",
                name=str(yr),
                showlegend=selected,
                line=dict(
                    width=3.0 if selected else 1.3,
                    color=SOY if selected else "#C3CCD3",
                ),
            )
        fig.update_layout(
            title=f"Cumulative GDD, {state} (base 10 °C, cap 30 °C)",
            xaxis_title="Day of year",
            yaxis_title="Cumulative GDD",
        )
        st.plotly_chart(style(fig))

    with right:
        heat = (
            panel[panel["grower"] == grower]
            .groupby(["state", "year"])["rain_mm_pct_of_norm"]
            .mean()
            .reset_index()
        )
        pivot = heat.pivot(index="state", columns="year", values="rain_mm_pct_of_norm")
        fig = px.imshow(
            pivot,
            color_continuous_scale="BrBG",
            zmin=50,
            zmax=150,
            aspect="auto",
            text_auto=".0f",
            labels=dict(x="", y="", color="% of normal"),
        )
        fig.update_layout(title="Season rainfall as % of each field's 5-year normal")
        st.plotly_chart(style(fig))

    latest = panel[(panel["grower"] == grower) & (panel["year"] == year)].merge(
        risk[["field_id", "year", "risk_score"]], on=["field_id", "year"], how="left"
    )
    left, right = st.columns(2)
    with left:
        scoped = panel[panel["grower"] == grower]
        agg = (
            scoped.groupby(["state", "year"], as_index=False)
            .agg(hot_days=("hot_days", "mean"), dry_spell=("longest_dry_spell", "mean"))
        )
        agg = agg[agg["state"] == state]
        fig = go.Figure()
        fig.add_bar(
            x=agg["year"].astype(str),
            y=agg["hot_days"],
            name="Days ≥ 35 °C",
            marker_color="#C0392B",
        )
        fig.add_bar(
            x=agg["year"].astype(str),
            y=agg["dry_spell"],
            name="Longest dry spell (days)",
            marker_color="#B08A2E",
        )
        fig.update_layout(
            barmode="group",
            title=f"Heat and dryness by season, {state}",
            xaxis_title="Season",
            yaxis_title="Days",
        )
        st.plotly_chart(style(fig))

    with right:
        stress = latest.copy()
        fig = px.scatter(
            stress,
            x="rain_mm_pct_of_norm",
            y="longest_dry_spell",
            color="risk_score",
            # Same green-to-red ramp as the map, so a pale marker means low risk
            # here too instead of a washed-out red.
            color_continuous_scale=["#2E7D32", "#C9A227", "#E07B39", "#C0392B"],
            range_color=(0, 100),
            size="acres",
            size_max=26,
            hover_data=["field_id", "state", "crop", "hot_days", "ndvi_peak_window"],
            labels={
                "rain_mm_pct_of_norm": "Season rainfall (% of field normal)",
                "longest_dry_spell": "Longest dry spell (days)",
                "risk_score": "Supply risk",
            },
        )
        fig.add_vline(x=100, line_dash="dot", line_color=MUTED)
        fig.update_layout(title=f"Water stress by field, {year}")
        st.plotly_chart(style(fig))


def soil_view(soil: pd.DataFrame, risk: pd.DataFrame, grower: str, year: int) -> None:
    st.title("Soil")
    st.caption("Soil Resilience Score from SSURGO topsoil properties, on absolute agronomic thresholds.")

    latest = risk[(risk["grower"] == grower) & (risk["year"] == year)]
    frame = soil.merge(latest[["field_id", "state", "crop", "acres"]], on="field_id", how="inner")
    if frame.empty:
        st.warning("No soil rows for this grower.")
        return

    left, right = st.columns(2)
    with left:
        fig = px.histogram(
            frame,
            x="soil_score",
            nbins=18,
            color="state",
            color_discrete_map=STATE_COLORS,
            labels={"soil_score": "Soil resilience score", "count": "Fields"},
        )
        fig.update_layout(title="Soil resilience distribution", yaxis_title="Fields", bargap=0.08)
        st.plotly_chart(style(fig))

    with right:
        # Long drainage names wrap into a scrambled two-row legend in a
        # half-width column; short labels keep the ordered ramp readable.
        frame["drainage"] = (
            frame["soil_drainage"].map(DRAINAGE_SHORT).fillna("unclassified")
        )
        fig = px.scatter(
            frame,
            x="soil_om_pct",
            y="soil_awc",
            color="drainage",
            color_discrete_map=DRAINAGE_COLORS,
            category_orders={
                "drainage": [DRAINAGE_SHORT[c] for c in DRAINAGE_ORDER]
            },
            size="acres",
            size_max=20,
            hover_data=["field_id", "state", "soil_score", "soil_drainage"],
            labels={
                "soil_om_pct": "Organic matter (%)",
                "soil_awc": "Available water capacity",
                "drainage": "",
                "soil_drainage": "Drainage class",
            },
        )
        fig.update_layout(title="Topsoil organic matter vs water capacity")
        st.plotly_chart(style(fig))
        st.caption("Drainage class: pale = freely draining, dark = waterlogged.")

    # A 25-row heatmap of field ids is unreadable at any screen size; the panel
    # mean per component is the part that answers "which property is holding the
    # score back?".
    labels = {
        "om_score": ("Organic matter", 0.28),
        "awc_score": ("Water capacity", 0.24),
        "drainage_score": ("Drainage", 0.24),
        "ph_score": ("pH", 0.14),
        "cec_score": ("CEC", 0.10),
    }
    rows = []
    for column, (name, weight) in labels.items():
        rows.append(
            {
                "component": f"{name} ({weight:.0%})",
                "mean": float(frame[column].mean()),
                "weight": weight,
                "low": float(frame[column].quantile(0.1)),
                "high": float(frame[column].quantile(0.9)),
            }
        )
    comp = pd.DataFrame(rows).sort_values("mean")
    fig = go.Figure(
        go.Bar(
            x=comp["mean"],
            y=comp["component"],
            orientation="h",
            marker_color=[
                "#2E7D32" if v >= 70 else "#C9A227" if v >= 50 else "#C0392B"
                for v in comp["mean"]
            ],
            error_x=dict(
                type="data",
                symmetric=False,
                array=comp["high"] - comp["mean"],
                arrayminus=comp["mean"] - comp["low"],
                color=MUTED,
                thickness=1,
            ),
            text=[f"{v:.0f}" for v in comp["mean"]],
            textposition="outside",
            hovertemplate="%{y}<br>panel mean %{x:.1f}<extra></extra>",
        )
    )
    fig.update_layout(
        title="Component scores, panel mean (whisker = 10th-90th percentile)",
        xaxis_title="Score (0-100)",
        xaxis_range=[0, 118],
    )
    fig.update_yaxes(showgrid=False)
    st.plotly_chart(style(fig, height=380))
    st.caption("Bar colour: green ≥ 70, amber 50–70, red < 50. Weights sum to 100%.")

    with st.expander("How the Soil Resilience Score is built"):
        st.markdown(
            """
| Component | Weight | What it captures |
|---|---|---|
| Organic matter | 28% | Nutrient cycling and aggregate stability (higher is better to ~5%) |
| Available water capacity | 24% | How much plant-available water the topsoil holds |
| Drainage class | 24% | Well drained best; poorly drained penalised for waterlogging |
| pH (1:1 water) | 14% | Optimum 6.0–7.0; penalties either side |
| CEC | 10% | Nutrient holding capacity |

Each component is mapped to 0–100 through published agronomic optimum ranges, so a score of 80
means the same thing in Iowa and Missouri. Scores are thickness-weighted over the 0–30 cm topsoil
across SSURGO components.

**Slope and erosion are excluded** because this build does not ingest terrain. The score measures
inherent soil resilience, not erosion risk.
"""
        )


def market_view(panel: pd.DataFrame, risk: pd.DataFrame, grower: str, year: int) -> None:
    st.title("Market")
    st.caption("CBOT continuous front-month contracts, USDA condition, and the field signal beside them.")

    summary = load_optional("market_summary.csv")
    daily = load_optional("market_daily_long.csv")
    seasonality = load_optional("market_seasonality.csv")
    ratios = load_optional("market_ratios.csv")
    field_board = load_optional("field_board.csv")
    condition = load_optional("nass_condition_index.csv")

    if summary.empty or daily.empty:
        st.warning("Market tables are missing. Run the futures ingest and the build.")
        return
    daily["date"] = pd.to_datetime(daily["date"])
    if not ratios.empty:
        ratios["date"] = pd.to_datetime(ratios["date"])

    label_map = {
        "ZC=F": "Corn",
        "ZW=F": "Chicago wheat",
        "KE=F": "KC wheat",
        "ZS=F": "Soybeans",
        "ZM=F": "Soybean meal",
        "ZL=F": "Soybean oil",
    }
    summary["name"] = summary["symbol"].map(label_map).fillna(summary["symbol"])
    # Corn and soybeans first, then the wheats, then the products: the order a
    # desk reads the board in.
    board_order = ["ZC=F", "ZS=F", "ZW=F", "KE=F", "ZM=F", "ZL=F"]
    summary = summary.assign(
        _order=summary["symbol"].map({s: i for i, s in enumerate(board_order)})
    ).sort_values("_order", na_position="last")

    st.subheader("Board snapshot")
    cols = st.columns(len(summary))
    for col, row in zip(cols, summary.itertuples()):
        with col:
            st.metric(
                row.name,
                f"{row.last_close:,.1f}",
                f"{row.change_30d_pct:+.1f}% 30d",
                help=f"20d vol {row.vol_20d_annualised_pct:.0f}% (5y pct {row.vol_20d_percentile_5y:.0f})",
            )

    left, right = st.columns([1.2, 1])
    with left:
        window = daily[daily["date"] >= daily["date"].max() - pd.Timedelta(days=365 * 5)]
        # Meal ($/short ton) and oil (¢/lb) are different units; the snapshot above
        # carries them, the price panel stays in cents per bushel.
        grain = window[window["symbol"].isin(["ZC=F", "ZW=F", "KE=F", "ZS=F"])].copy()
        grain["name"] = grain["symbol"].map(label_map).fillna(grain["symbol"])
        # Sort by symbol order *and* date: a single-key sort is unstable and
        # would shuffle the rows inside each symbol back out of date order.
        grain = grain.assign(
            _order=grain["symbol"].map({s: i for i, s in enumerate(board_order)})
        ).sort_values(["_order", "date"])
        fig = px.line(
            grain,
            x="date",
            y="close",
            color="name",
            labels={"date": "", "close": "Cents per bushel", "name": ""},
            color_discrete_map={
                "Corn": CORN,
                "Chicago wheat": WHEAT,
                "KC wheat": "#4B3F66",
                "Soybeans": SOY,
            },
        )
        fig.update_layout(title="Five years of continuous front-month closes (¢/bu)")
        st.plotly_chart(style(fig))

    with right:
        if not seasonality.empty:
            season = seasonality.copy()
            season["name"] = season["symbol"].map(label_map).fillna(season["symbol"])
            # Months with too few years of history make a 40 % "average" that is
            # really one observation; blank them instead of colouring noise.
            counts = season.pivot(index="name", columns="month", values="years")
            pivot = season.pivot(index="name", columns="month", values="avg_return_pct")
            pivot = pivot.where(counts >= 3)
            name_order = [
                label_map[sym] for sym in board_order if label_map.get(sym) in pivot.index
            ]
            pivot = pivot.reindex(name_order)
            fig = px.imshow(
                pivot,
                color_continuous_scale="RdYlGn",
                zmin=-6,
                zmax=6,
                aspect="auto",
                text_auto=".1f",
                labels=dict(x="Month", y="", color="Avg %"),
            )
            months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                      "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
            fig.update_xaxes(
                tickmode="array",
                tickvals=list(range(1, 13)),
                ticktext=months,
            )
            fig.update_layout(title="Month-of-year average return (%)")
            st.plotly_chart(style(fig))

    if not ratios.empty:
        left, right = st.columns(2)
        with left:
            fig = go.Figure()
            fig.add_scatter(
                x=ratios["date"],
                y=ratios["soy_corn_ratio"],
                name="Soy/corn ratio",
                line=dict(color=SOY, width=2),
            )
            fig.add_hline(y=2.4, line_dash="dot", line_color=MUTED)
            fig.update_layout(title="Soybean/corn price ratio", yaxis_title="Ratio")
            st.plotly_chart(style(fig))
            st.caption("Dotted line: 2.4, the rough soybean/corn acreage pivot.")

        with right:
            fig = go.Figure()
            fig.add_scatter(
                x=ratios["date"],
                y=ratios["crush_margin_usd_bu"],
                name="Board crush",
                line=dict(color=CORN, width=2),
                fill="tozeroy",
                fillcolor="rgba(201,134,43,0.12)",
            )
            fig.update_layout(title="Soybean board crush margin", yaxis_title="$ per bushel")
            st.plotly_chart(style(fig))

    st.subheader("Field signal versus the board")
    if not field_board.empty:
        if "grower" in field_board.columns:
            field_board = field_board[field_board["grower"] == grower]
        if field_board.empty:
            st.info("No crop-year board match for this grower yet.")
            field_board = None
    if field_board is not None and not field_board.empty:
        # One trace per crop keeps the legend to crop names; a separate open ring
        # marks the seasons where the field signal and the board disagreed,
        # instead of doubling every entry with a True/False symbol.
        fig = go.Figure()
        for crop, group in field_board.groupby("crop"):
            fig.add_scatter(
                x=group["field_vigor_percentile"],
                y=group["season_change_pct"],
                mode="markers+text",
                name=crop,
                text=group["year"],
                textposition="top center",
                textfont=dict(size=10, color=INK),
                marker=dict(
                    color=CROP_COLORS.get(crop, "#8C8C8C"),
                    size=np.sqrt(group["acres"].clip(40, 1000)) * 0.95,
                    line=dict(width=1.2, color="white"),
                ),
                customdata=np.column_stack(
                    [group["acres"], group["signal_direction"], group["board_direction"]]
                ),
                hovertemplate=(
                    f"{crop} %{{text}}<br>vigor %{{x:.0f}} pct"
                    "<br>board %{y:+.1f}%<br>%{customdata[0]:,.0f} ac"
                    "<br>field %{customdata[1]}, board %{customdata[2]}<extra></extra>"
                ),
            )
        flagged = field_board[field_board["divergence"].fillna(False)]
        if not flagged.empty:
            fig.add_scatter(
                x=flagged["field_vigor_percentile"],
                y=flagged["season_change_pct"],
                mode="markers",
                name="Field and board disagree",
                hoverinfo="skip",
                marker=dict(
                    size=np.sqrt(flagged["acres"].clip(40, 1000)) * 0.95 + 9,
                    color="rgba(0,0,0,0)",
                    line=dict(width=2.0, color=INK),
                ),
            )
        fig.add_vline(x=50, line_dash="dot", line_color=MUTED)
        fig.add_hline(y=0, line_dash="dot", line_color=MUTED)
        fig.update_layout(
            title="Physical signal against the marketing window, by crop-season",
            xaxis_title="Acreage-weighted field vigor percentile",
            yaxis_title="May–Oct board change (%)",
        )
        st.plotly_chart(style(fig))
        st.caption(
            "A ring means the field signal and the board pointed opposite ways that "
            "season. Five seasons per crop: read direction, not significance."
        )
        st.dataframe(
            field_board[
                [
                    "crop",
                    "year",
                    "fields",
                    "acres",
                    "field_vigor_percentile",
                    "rain_pct_of_norm",
                    "season_change_pct",
                    "season_range_pct",
                    "divergence",
                ]
            ].round(1),
            hide_index=True,
        )
        st.caption(
            "Five seasons per crop: read this as direction, not statistical evidence. "
            "Divergence flags seasons where the field signal and the board disagreed."
        )

    st.subheader("USDA condition against the board")
    if not condition.empty:
        in_season = condition[condition["states_reporting"] >= 5].copy()
        in_season["week_ending"] = pd.to_datetime(in_season["week_ending"])
        left, right = st.columns([1.2, 1])
        with left:
            fig = px.line(
                in_season,
                x="week_ending",
                y="ge_pct_weighted",
                color="commodity",
                labels={"week_ending": "", "ge_pct_weighted": "% good + excellent", "commodity": ""},
                color_discrete_map={"corn": CORN, "soybeans": SOY, "wheat": WHEAT},
            )
            fig.update_layout(title="Acreage-weighted national crop condition")
            st.plotly_chart(style(fig))
        with right:
            latest_week = in_season.sort_values("week_ending").groupby("commodity").tail(1)
            latest_week = latest_week.assign(
                _order=latest_week["commodity"].map(
                    {c: i for i, c in enumerate(("corn", "soybeans", "wheat"))}
                )
            ).sort_values(["_order", "commodity"])
            fig = px.bar(
                latest_week,
                x="commodity",
                y="ge_pct_weighted",
                color="commodity",
                color_discrete_map={"corn": CORN, "soybeans": SOY, "wheat": WHEAT},
                text_auto=".0f",
                labels={"commodity": "", "ge_pct_weighted": "% good + excellent"},
            )
            fig.update_layout(title="Latest reported condition", showlegend=False)
            st.plotly_chart(style(fig))

    states = load_optional("nass_state_latest.csv")
    if not states.empty:
        st.subheader("State production snapshot")
        panel_states = sorted(
            panel[panel["grower"] == grower]["state"].dropna().unique().tolist()
        )
        options = [c for c in ("corn", "soybeans", "wheat") if c in set(states["commodity"])]
        choice = st.radio("Commodity", options, horizontal=True, label_visibility="collapsed")
        table = states[states["commodity"] == choice]
        if panel_states:
            table = table[table["state"].isin(panel_states)]
        table = table.sort_values("planted_acres", ascending=False)
        st.dataframe(
            table[
                [
                    "commodity",
                    "state",
                    "year",
                    "planted_acres",
                    "harvested_acres",
                    "yield_bu_ac",
                    "production_bu",
                    "share_of_us_planted_pct",
                ]
            ].round(1),
            hide_index=True,
        )


def methods(panel: pd.DataFrame, risk: pd.DataFrame, grower: str) -> None:
    st.title("Methods and data")
    manifest = load_manifest()
    st.markdown(
        """
### What this dashboard is

A supply-side read on a corn / soybean / wheat book. The physical layer is a stratified random
panel of real field boundaries with Sentinel-2 NDVI and NASA POWER weather. The market layer is
CBOT futures plus USDA NASS condition and production. The two are shown side by side, never blended
into a single score.

### Supply Risk Index

```
risk = 100 × (0.40 × crop-health deficit
            + 0.35 × weather stress
            + 0.25 × soil vulnerability)
```

- **Crop-health deficit** — peak-window NDVI scaled inside the same crop-year cohort (1 − scaled).
- **Weather stress** — mean of a rainfall deficit versus the field's own 5-year normal, a heat-day
  load, and a dry-spell load, each robust-scaled to 0–1.
- **Soil vulnerability** — 1 − Soil Resilience Score / 100.

Bands: Low < 35, Moderate 35–55, Elevated 55–75, High > 75. State and panel values are
acreage-weighted.

### Deliberate limits

- Futures are **continuous front-month** contracts, not a delivery-month curve. Roll gaps remain.
- Five seasons of field history. Any field-versus-board relationship is directional, not statistical.
- NDVI is canopy greenness, not yield. No yield model is fitted here.
- Terrain is not ingested, so the soil score excludes slope and erosion.
- Pasture and other non-crop fields stay in the panel as context but are excluded from crop cohorts.
"""
    )
    # Scoped to the selected grower, like every other page.
    scoped = panel[panel["grower"] == grower]
    cols = st.columns(3)
    with cols[0]:
        st.metric("Panel field-years", fmt_int(len(scoped)))
    with cols[1]:
        st.metric("Fields", fmt_int(scoped["field_id"].nunique()))
    with cols[2]:
        st.metric("Seasons", fmt_int(scoped["year"].nunique()))
    if manifest:
        with st.expander("Build manifest", expanded=False):
            scalars = {
                key: value
                for key, value in manifest.items()
                if not isinstance(value, (dict, list))
            }
            if scalars:
                table = pd.DataFrame(
                    [(str(key), str(value)) for key, value in sorted(scalars.items())],
                    columns=["Field", "Value"],
                )
                st.dataframe(table, hide_index=True)
            years = manifest.get("years")
            if isinstance(years, list) and years:
                st.caption("Seasons built: " + ", ".join(str(year) for year in years))
            st.caption(
                "Full manifest: "
                "`$DATA_PIPELINE_DATA_ROOT/data-pipeline/dashboard/row-crop-intelligence/logs/build_manifest.json`"
            )
    st.caption(
        "Rebuild: `python scripts/row_crop_intelligence/run.py --all`. "
        "Ingest: `scripts/ingest/download_futures_prices.py`, `scripts/ingest/download_nass_stats.py`."
    )


def main() -> None:
    try:
        panel = panel_data()
        risk = risk_data()
    except FileNotFoundError as exc:
        st.error(str(exc))
        st.stop()

    soil = soil_data()
    years = available_years(panel)
    growers = sorted(panel["grower"].dropna().unique())
    default_grower = "us-soy-panel" if "us-soy-panel" in growers else growers[0]

    with st.sidebar:
        st.markdown("### 🌾 Row Crop Intelligence")
        grower = st.selectbox("Grower", growers, index=growers.index(default_grower))
        year = st.selectbox("Season", years, index=len(years) - 1)
        page = st.radio(
            "View",
            [
                "Overview",
                "Panel map",
                "Crop health",
                "Weather",
                "Soil",
                "Market",
                "Methods",
            ],
        )
        st.divider()
        scoped = panel[panel["grower"] == grower]
        st.caption(
            f"{scoped['field_id'].nunique()} fields · {scoped['year'].nunique()} seasons · "
            f"{scoped.drop_duplicates('field_id')['acres'].sum():,.0f} acres"
        )

    if page == "Overview":
        overview(panel, risk, grower, year)
    elif page == "Panel map":
        panel_map(risk, soil, grower, year)
    elif page == "Crop health":
        crop_health(panel, risk, grower, year)
    elif page == "Weather":
        weather_view(panel, risk, grower, year)
    elif page == "Soil":
        soil_view(soil, risk, grower, year)
    elif page == "Market":
        market_view(panel, risk, grower, year)
    else:
        methods(panel, risk, grower)


if __name__ == "__main__":
    main()

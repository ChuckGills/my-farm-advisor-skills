#!/usr/bin/env python3
"""Board metrics for corn, wheat, and soybeans from the futures pull.

The series are continuous front-month contracts, so everything here describes
the nearby contract, not a delivery-month curve. Derived metrics: momentum,
annualised realised volatility with a five-year percentile, 52-week drawdown,
calendar-month seasonality, the soybean/corn ratio, the wheat-corn spread, and
the board crush margin for the soy complex.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .common import FUTURES_DIR, write_table

TRADING_DAYS = 252
SEASON_START = (5, 1)
SEASON_END = (10, 31)


def _load_prices() -> pd.DataFrame:
    path = FUTURES_DIR / "prices_daily.csv"
    if not path.exists():
        raise SystemExit(f"Futures prices missing: {path} (run download_futures_prices.py)")
    frame = pd.read_csv(path, parse_dates=["date"])
    frame = frame.dropna(subset=["close"])
    return frame.sort_values(["date", "symbol"]).reset_index(drop=True)


def _wide(frame: pd.DataFrame) -> pd.DataFrame:
    wide = frame.pivot_table(index="date", columns="symbol", values="close", aggfunc="last")
    return wide.sort_index().ffill()


def _symbol_metrics(wide: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for symbol in wide.columns:
        series = wide[symbol].dropna()
        if series.empty:
            continue
        latest = float(series.iloc[-1])
        last_date = series.index[-1]
        year_start = series[series.index.year == last_date.year]
        window_52w = series[series.index > last_date - pd.Timedelta(days=365)]
        returns = np.log(series).diff()
        vol_20 = returns.tail(20).std() * np.sqrt(TRADING_DAYS)
        vol_5y = returns.tail(TRADING_DAYS * 5).std() * np.sqrt(TRADING_DAYS)
        rolling_vol = returns.rolling(20).std() * np.sqrt(TRADING_DAYS)
        vol_pct = float((rolling_vol.dropna() < vol_20).mean() * 100.0) if rolling_vol.notna().any() else np.nan
        rows.append(
            {
                "symbol": symbol,
                "last_date": last_date,
                "last_close": latest,
                "change_1d_pct": 100.0 * (latest / series.iloc[-2] - 1.0) if len(series) > 1 else np.nan,
                "change_30d_pct": 100.0 * (latest / series.iloc[-21] - 1.0) if len(series) > 21 else np.nan,
                "change_ytd_pct": 100.0 * (latest / float(year_start.iloc[0]) - 1.0) if len(year_start) else np.nan,
                "high_52w": float(window_52w.max()),
                "low_52w": float(window_52w.min()),
                "drawdown_from_52w_pct": 100.0 * (latest / float(window_52w.max()) - 1.0),
                "vol_20d_annualised_pct": 100.0 * float(vol_20),
                "vol_20d_percentile_5y": vol_pct,
                "vol_5y_annualised_pct": 100.0 * float(vol_5y),
                "price_percentile_5y": float(
                    (series.tail(TRADING_DAYS * 5) < latest).mean() * 100.0
                ),
            }
        )
    return pd.DataFrame(rows)


def _ratio_frame(wide: pd.DataFrame) -> pd.DataFrame:
    frame = pd.DataFrame(index=wide.index)
    if {"ZS=F", "ZC=F"}.issubset(wide.columns):
        frame["soy_corn_ratio"] = wide["ZS=F"] / wide["ZC=F"]
    if {"ZW=F", "ZC=F"}.issubset(wide.columns):
        frame["wheat_corn_ratio"] = wide["ZW=F"] / wide["ZC=F"]
    if {"ZW=F", "KE=F"}.issubset(wide.columns):
        frame["kc_chicago_wheat_spread"] = wide["KE=F"] - wide["ZW=F"]
    if {"ZM=F", "ZL=F", "ZS=F"}.issubset(wide.columns):
        # 44 lb meal + 11 lb oil per bushel, minus the bean cost.
        frame["crush_margin_usd_bu"] = (
            0.022 * wide["ZM=F"] + 0.11 * wide["ZL=F"] - wide["ZS=F"] / 100.0
        )
    return frame.dropna(how="all")


def _seasonality(wide: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for symbol in wide.columns:
        series = wide[symbol].dropna()
        monthly = series.resample("ME").last()
        returns = monthly.pct_change() * 100.0
        returns.index = returns.index.month
        by_month = returns.groupby(level=0)
        last_year = series.index.max().year
        current = monthly[monthly.index.year == last_year].pct_change() * 100.0
        current.index = current.index.month
        for month in range(1, 13):
            values = by_month.get_group(month) if month in by_month.groups else pd.Series(dtype=float)
            rows.append(
                {
                    "symbol": symbol,
                    "month": month,
                    "avg_return_pct": float(values.mean()) if not values.empty else np.nan,
                    "hit_rate_pct": float((values > 0).mean() * 100.0) if not values.empty else np.nan,
                    "years": int(values.count()),
                    "current_year_return_pct": float(current.get(month, np.nan)),
                }
            )
    return pd.DataFrame(rows)


def _crop_year_board(wide: pd.DataFrame, years: tuple[int, ...]) -> pd.DataFrame:
    rows = []
    for symbol in wide.columns:
        series = wide[symbol].dropna()
        for year in years:
            start = pd.Timestamp(year=year, month=SEASON_START[0], day=SEASON_START[1])
            end = pd.Timestamp(year=year, month=SEASON_END[0], day=SEASON_END[1])
            window = series[(series.index >= start) & (series.index <= end)]
            if window.empty:
                continue
            first = float(window.iloc[0])
            last = float(window.iloc[-1])
            rows.append(
                {
                    "symbol": symbol,
                    "year": year,
                    "season_start_price": first,
                    "season_end_price": last,
                    "season_change_pct": 100.0 * (last / first - 1.0),
                    "season_high": float(window.max()),
                    "season_low": float(window.min()),
                    "season_range_pct": 100.0 * (float(window.max()) / float(window.min()) - 1.0),
                    "season_avg": float(window.mean()),
                }
            )
    return pd.DataFrame(rows)


def build(panel: pd.DataFrame, years: tuple[int, ...]) -> dict[str, pd.DataFrame]:
    prices = _load_prices()
    wide = _wide(prices)

    summary = _symbol_metrics(wide)
    write_table(summary, "market_summary.csv")

    ratios = _ratio_frame(wide)
    write_table(ratios.reset_index().rename(columns={"index": "date"}), "market_ratios.csv")

    seasonality = _seasonality(wide)
    write_table(seasonality, "market_seasonality.csv")

    board = _crop_year_board(wide, years)
    write_table(board, "crop_year_board.csv")

    derived = wide.reset_index().melt(id_vars="date", var_name="symbol", value_name="close")
    derived = derived.dropna(subset=["close"])
    write_table(derived, "market_daily_long.csv")

    write_table(_field_board(panel, board), "field_board.csv")
    print(f"Market metrics built for {wide.shape[1]} symbols, {len(prices)} price rows")
    return {
        "summary": summary,
        "ratios": ratios,
        "seasonality": seasonality,
        "board": board,
    }


def _field_board(panel: pd.DataFrame, board: pd.DataFrame) -> pd.DataFrame:
    """Acreage-weighted field signal per crop-year next to that season's board move."""
    crop_map = {"Corn": "ZC=F", "Soybeans": "ZS=F", "Wheat": "ZW=F"}
    rows = []
    # A panel is a fixed set of fields, so a given season's CDL label may be a
    # rotation crop. Compare the whole panel to its own crop's board each year
    # and label the row with the grower's dominant label; grouping by the
    # season label instead split one panel into 10-field rotation slivers.
    grower_crop = (
        panel.groupby("grower")["crop"]
        .agg(lambda values: values.mode().iloc[0] if not values.mode().empty else None)
        .to_dict()
    )
    for (grower, year), group in panel.groupby(["grower", "year"]):
        crop = grower_crop.get(grower)
        symbol = crop_map.get(crop)
        if symbol is None:
            continue
        match = board[(board["symbol"] == symbol) & (board["year"] == year)]
        if match.empty:
            continue
        weights = group["acres"].fillna(0.0)
        rows.append(
            {
                "grower": grower,
                "crop": crop,
                "symbol": symbol,
                "year": int(year),
                "fields": int(group["field_id"].nunique()),
                "acres": float(weights.sum()),
                "field_vigor_percentile": float(
                    np.average(group["vigor_percentile"], weights=weights)
                    if weights.sum() > 0
                    else group["vigor_percentile"].mean()
                ),
                "field_ndvi_mean": float(
                    np.average(group["ndvi_mean"], weights=weights)
                    if weights.sum() > 0
                    else group["ndvi_mean"].mean()
                ),
                "rain_pct_of_norm": float(
                    np.average(group["rain_mm_pct_of_norm"], weights=weights)
                    if weights.sum() > 0
                    else group["rain_mm_pct_of_norm"].mean()
                ),
                "season_change_pct": float(match["season_change_pct"].iloc[0]),
                "season_range_pct": float(match["season_range_pct"].iloc[0]),
            }
        )
    frame = pd.DataFrame(rows)
    if frame.empty:
        return frame
    frame["signal_direction"] = np.where(
        frame["field_vigor_percentile"] >= 50, "above median", "below median"
    )
    frame["board_direction"] = np.where(frame["season_change_pct"] >= 0, "higher", "lower")
    frame["divergence"] = (
        (frame["signal_direction"] == "below median") & (frame["board_direction"] == "higher")
    ) | ((frame["signal_direction"] == "above median") & (frame["board_direction"] == "lower"))
    return frame.sort_values(["grower", "crop", "year"]).reset_index(drop=True)

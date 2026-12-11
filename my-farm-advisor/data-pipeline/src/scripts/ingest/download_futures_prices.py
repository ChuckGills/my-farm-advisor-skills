#!/usr/bin/env python3
# ruff: noqa: E402
"""Download daily CBOT futures prices for the corn / wheat / soybean complex.

Source is the public Yahoo Finance chart endpoint, which is keyless and returns
a continuous front-month series per symbol. It is an unofficial feed: there is
no per-delivery-month forward curve, so this pipeline stores the continuous
front-month contract only and every derived metric says so.

Outputs (under ``shared/futures/`` in the runtime):

    prices_daily.csv     tidy long table: date, symbol, crop, open/high/low/close/volume
    metadata.json        symbol map, units, contract specs, pull timestamp
    manifest.json        row counts, first/last date, per-symbol bar counts, source URLs
    raw/<symbol>.json    untouched API payload for reproducibility

Usage:
    export DATA_PIPELINE_DATA_ROOT=/path/to/runtime
    cd "$DATA_PIPELINE_DATA_ROOT/data-pipeline/src"
    python scripts/ingest/download_futures_prices.py --range 10y
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import pandas as pd  # noqa: E402
import requests  # noqa: E402

from paths import SHARED_ROOT  # noqa: E402

CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
FALLBACK_URL = "https://query2.finance.yahoo.com/v8/finance/chart/{symbol}"
# A full browser User-Agent string gets rate limited (429); the short one works.
HEADERS = {"User-Agent": "Mozilla/5.0"}

# symbol -> (crop, label, exchange, unit, contract size, notes)
SYMBOLS: dict[str, dict[str, Any]] = {
    "ZC=F": {
        "crop": "corn",
        "label": "Corn",
        "exchange": "CBOT",
        "unit": "US cents per bushel",
        "contract": "5,000 bu",
        "months": "Mar/May/Jul/Sep/Dec",
    },
    "ZW=F": {
        "crop": "wheat",
        "label": "Chicago SRW Wheat",
        "exchange": "CBOT",
        "unit": "US cents per bushel",
        "contract": "5,000 bu",
        "months": "Mar/May/Jul/Sep/Dec",
    },
    "KE=F": {
        "crop": "wheat",
        "label": "KC HRW Wheat",
        "exchange": "KCBT",
        "unit": "US cents per bushel",
        "contract": "5,000 bu",
        "months": "Mar/May/Jul/Sep/Dec",
    },
    "ZS=F": {
        "crop": "soybeans",
        "label": "Soybeans",
        "exchange": "CBOT",
        "unit": "US cents per bushel",
        "contract": "5,000 bu",
        "months": "Jan/Mar/May/Jul/Aug/Sep/Nov",
    },
    "ZM=F": {
        "crop": "soybean_meal",
        "label": "Soybean Meal",
        "exchange": "CBOT",
        "unit": "USD per short ton",
        "contract": "100 short tons",
        "months": "Jan/Mar/May/Jul/Aug/Sep/Oct/Dec",
    },
    "ZL=F": {
        "crop": "soybean_oil",
        "label": "Soybean Oil",
        "exchange": "CBOT",
        "unit": "US cents per pound",
        "contract": "60,000 lb",
        "months": "Jan/Mar/May/Jul/Aug/Sep/Oct/Dec",
    },
}


def _fetch(symbol: str, *, range_: str, interval: str, retries: int = 4) -> dict[str, Any]:
    params = {"range": range_, "interval": interval}
    last: Exception | None = None
    for attempt in range(1, retries + 1):
        url = (CHART_URL if attempt % 2 else FALLBACK_URL).format(symbol=symbol)
        try:
            response = requests.get(url, params=params, headers=HEADERS, timeout=45)
            response.raise_for_status()
            return response.json()
        except Exception as exc:  # noqa: BLE001 - retry any transport/HTTP error
            last = exc
            if attempt < retries:
                time.sleep(3.0 * attempt)
    raise RuntimeError(f"price download failed for {symbol}: {last}")


def _to_frame(symbol: str, payload: dict[str, Any]) -> pd.DataFrame:
    result = (payload.get("chart") or {}).get("result") or []
    if not result:
        raise RuntimeError(f"no chart result for {symbol}")
    block = result[0]
    timestamps = block.get("timestamp") or []
    quote = (block.get("indicators", {}).get("quote") or [{}])[0]
    rows = []
    for idx, ts in enumerate(timestamps):
        close = (quote.get("close") or [None])[idx]
        if close is None:
            continue
        rows.append(
            {
                "date": dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc).date().isoformat(),
                "symbol": symbol,
                "open": (quote.get("open") or [None])[idx],
                "high": (quote.get("high") or [None])[idx],
                "low": (quote.get("low") or [None])[idx],
                "close": close,
                "volume": (quote.get("volume") or [None])[idx],
            }
        )
    frame = pd.DataFrame(rows)
    if frame.empty:
        raise RuntimeError(f"no usable bars for {symbol}")
    return frame.sort_values("date").reset_index(drop=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Download CBOT corn/wheat/soy futures prices")
    parser.add_argument("--range", default="10y", help="Yahoo range window (default 10y)")
    parser.add_argument("--interval", default="1d", help="Bar interval (default 1d)")
    parser.add_argument(
        "--out-dir",
        default=None,
        help="Output directory (defaults to shared/futures in the runtime)",
    )
    parser.add_argument(
        "--symbols",
        default=",".join(SYMBOLS),
        help="Comma-separated Yahoo symbols to pull",
    )
    args = parser.parse_args(argv)

    out_dir = Path(args.out_dir) if args.out_dir else SHARED_ROOT / "futures"
    raw_dir = out_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    frames = []
    per_symbol: dict[str, Any] = {}
    for symbol in [s.strip() for s in args.symbols.split(",") if s.strip()]:
        if symbol not in SYMBOLS:
            raise SystemExit(f"unknown symbol {symbol!r}; add it to SYMBOLS first")
        payload = _fetch(symbol, range_=args.range, interval=args.interval)
        (raw_dir / f"{symbol.replace('=', '_')}.json").write_text(
            json.dumps(payload), encoding="utf-8"
        )
        frame = _to_frame(symbol, payload)
        frame["crop"] = SYMBOLS[symbol]["crop"]
        frame["label"] = SYMBOLS[symbol]["label"]
        frames.append(frame)
        per_symbol[symbol] = {
            "bars": int(len(frame)),
            "first_date": str(frame["date"].iloc[0]),
            "last_date": str(frame["date"].iloc[-1]),
            "last_close": float(frame["close"].iloc[-1]),
            **SYMBOLS[symbol],
        }
        print(f"{symbol:<6} {len(frame):>5} bars  {frame['date'].iloc[0]} -> {frame['date'].iloc[-1]}  last={frame['close'].iloc[-1]:.2f}")

    prices = pd.concat(frames, ignore_index=True)
    prices["date"] = pd.to_datetime(prices["date"])
    prices = prices.sort_values(["date", "symbol"]).reset_index(drop=True)
    prices_path = out_dir / "prices_daily.csv"
    prices.to_csv(prices_path, index=False)

    pulled_at = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    metadata = {
        "source": "Yahoo Finance chart API (unofficial, keyless)",
        "source_url": CHART_URL.format(symbol="{symbol}"),
        "series_type": "continuous front-month",
        "limitations": [
            "Continuous front-month only; no per-delivery-month forward curve.",
            "Unofficial feed; verify against CME settlements before trading use.",
            "Roll gaps are present in the series and are not back-adjusted.",
        ],
        "units": "cents/bu for corn, wheat, soybeans; USD/short ton for meal; cents/lb for oil",
        "pulled_at": pulled_at,
        "symbols": per_symbol,
    }
    (out_dir / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    manifest = {
        "prices_csv": str(prices_path),
        "rows": int(len(prices)),
        "first_date": str(prices["date"].min().date()),
        "last_date": str(prices["date"].max().date()),
        "symbols": sorted(prices["symbol"].unique().tolist()),
        "pulled_at": pulled_at,
        "raw_dir": str(raw_dir),
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"\n{len(prices)} rows -> {prices_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

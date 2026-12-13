"""Data loading for the NSE liquidity dashboard.

Three sources, all returning the same long-format DataFrame:
    date | ticker | open | high | low | close | volume
"""
import hashlib
import os
import time
from datetime import date

import numpy as np
import pandas as pd

# A sample of liquid NIFTY 50 constituents (Yahoo Finance uses the .NS suffix for NSE)
NIFTY_SAMPLE = [
    "RELIANCE", "TCS", "HDFCBANK", "INFY", "ICICIBANK", "SBIN", "ITC", "LT",
    "AXISBANK", "BHARTIARTL", "KOTAKBANK", "HINDUNILVR", "MARUTI", "SUNPHARMA",
    "TATAMOTORS", "TATASTEEL", "WIPRO", "ADANIENT", "ONGC", "POWERGRID",
]

COLUMNS = ["date", "ticker", "open", "high", "low", "close", "volume"]


def fetch_yahoo(tickers, start, end):
    """Download daily OHLCV for NSE tickers from Yahoo Finance (needs internet)."""
    import yfinance as yf

    symbols = [f"{t}.NS" for t in tickers]
    raw = yf.download(
        symbols, start=start, end=end, group_by="ticker",
        auto_adjust=False, progress=False, threads=True,
    )
    frames = []
    for t, sym in zip(tickers, symbols):
        try:
            sub = raw[sym] if len(symbols) > 1 else raw
        except KeyError:
            continue
        sub = sub.dropna(subset=["Close"]).reset_index()
        if sub.empty:
            continue
        sub = sub.rename(columns=str.lower)
        sub["ticker"] = t
        frames.append(sub[COLUMNS])
    if not frames:
        raise ValueError("No data returned from Yahoo Finance. Check tickers / internet.")
    return pd.concat(frames, ignore_index=True)


def generate_sample(tickers, start, end, seed=42):
    """Synthetic but realistic-looking OHLCV data (geometric Brownian motion).
    Lets you run the whole dashboard offline."""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(start, end)
    frames = []
    for t in tickers:
        n = len(dates)
        price0 = rng.uniform(150, 4000)
        vol_ann = rng.uniform(0.18, 0.45)
        rets = rng.normal(0.0004, vol_ann / np.sqrt(252), n)
        close = price0 * np.exp(np.cumsum(rets))
        open_ = close * np.exp(rng.normal(0, 0.003, n))
        rng_hl = np.abs(rng.normal(0.012, 0.005, n)) * (1 + 2 * rng.uniform(0, 1))
        high = np.maximum(open_, close) * (1 + rng_hl / 2)
        low = np.minimum(open_, close) * (1 - rng_hl / 2)
        base_vol = 10 ** rng.uniform(5.5, 7.3)  # 0.3M - 20M shares/day
        volume = (base_vol * np.exp(rng.normal(0, 0.45, n))
                  * (1 + 8 * np.abs(rets) / (vol_ann / np.sqrt(252)) / 5)).astype(int)
        frames.append(pd.DataFrame({
            "date": dates, "ticker": t, "open": open_, "high": high,
            "low": low, "close": close, "volume": volume,
        }))
    return pd.concat(frames, ignore_index=True)


def load_csv(file):
    """Load your own CSV. Required columns: date,ticker,open,high,low,close,volume"""
    df = pd.read_csv(file)
    df.columns = [c.strip().lower() for c in df.columns]
    missing = set(COLUMNS) - set(df.columns)
    if missing:
        raise ValueError(f"CSV is missing columns: {sorted(missing)}")
    df["date"] = pd.to_datetime(df["date"])
    return df[COLUMNS].sort_values(["ticker", "date"]).reset_index(drop=True)


# ---------------------------------------------------------------------------
# All NSE-listed stocks
# ---------------------------------------------------------------------------
CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache")
NSE_EQUITY_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"


def get_nse_symbols():
    """Official list of NSE-listed equities (series EQ) from NSE's website.
    Returns (symbols, status) where status is 'live', 'cached' or 'fallback'."""
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = os.path.join(CACHE_DIR, "EQUITY_L.csv")
    status = "live"
    try:
        import requests
        r = requests.get(NSE_EQUITY_URL, headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
        r.raise_for_status()
        with open(path, "wb") as f:
            f.write(r.content)
    except Exception:
        status = "cached" if os.path.exists(path) else "fallback"
    if os.path.exists(path):
        df = pd.read_csv(path)
        df.columns = [c.strip() for c in df.columns]
        df = df[df["SERIES"].str.strip() == "EQ"]
        return sorted(df["SYMBOL"].str.strip().unique().tolist()), status
    return list(NIFTY_SAMPLE), "fallback"


def fetch_yahoo_chunked(tickers, start, end, chunk=50, progress=None):
    """Download many tickers in batches (with a disk cache valid for today).
    progress(fraction, message) is called after every batch.
    Returns (DataFrame, list_of_tickers_with_no_data)."""
    os.makedirs(CACHE_DIR, exist_ok=True)
    key = hashlib.md5(f"{sorted(tickers)}{start}{end}{date.today()}".encode()).hexdigest()[:12]
    cache_file = os.path.join(CACHE_DIR, f"prices_{key}.pkl")
    if os.path.exists(cache_file):
        df = pd.read_pickle(cache_file)
        return df, [t for t in tickers if t not in set(df["ticker"])]

    frames = []
    for i in range(0, len(tickers), chunk):
        batch = tickers[i:i + chunk]
        try:
            frames.append(fetch_yahoo(batch, start, end))
        except Exception:
            pass  # a whole batch failed; those tickers are reported as missing
        if progress:
            progress(min((i + chunk) / len(tickers), 1.0),
                     f"Downloaded {min(i + chunk, len(tickers))} / {len(tickers)} stocks")
        time.sleep(0.5)  # be gentle with Yahoo
    if not frames:
        raise ValueError("No data returned from Yahoo Finance. Check internet connection.")
    df = pd.concat(frames, ignore_index=True)
    df.to_pickle(cache_file)
    return df, [t for t in tickers if t not in set(df["ticker"])]

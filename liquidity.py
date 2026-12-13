"""Liquidity metrics for equities.

Metrics
-------
ADV            Average daily volume (shares)
ADTV           Average daily traded value, in Rs crore  (close * volume)
Amihud         Price impact: mean(|return| / traded value in Rs crore). Higher = LESS liquid
CS spread      Corwin-Schultz (2012) bid-ask spread estimated from daily High/Low, in %
Volume CV      Std/Mean of volume. Higher = erratic, less reliable liquidity
Zero-vol days  Share of days with no trading
Score          0-100 composite (percentile ranks across the selected universe)
"""
import numpy as np
import pandas as pd

CRORE = 1e7


def add_base_columns(df: pd.DataFrame) -> pd.DataFrame:
    df = df.sort_values(["ticker", "date"]).copy()
    df["ret"] = df.groupby("ticker")["close"].pct_change()
    df["turnover_cr"] = df["close"] * df["volume"] / CRORE
    df["amihud_daily"] = df["ret"].abs() / df["turnover_cr"].replace(0, np.nan)
    df["cs_spread"] = df.groupby("ticker", group_keys=False).apply(_corwin_schultz)
    return df


def _corwin_schultz(g: pd.DataFrame) -> pd.Series:
    """Corwin-Schultz high-low spread estimator (returned as a fraction)."""
    h, l = g["high"], g["low"]
    hl = np.log(h / l) ** 2
    beta = hl + hl.shift(1)
    gamma = np.log(np.maximum(h, h.shift(1)) / np.minimum(l, l.shift(1))) ** 2
    k = 3 - 2 * np.sqrt(2)
    alpha = (np.sqrt(2 * beta) - np.sqrt(beta)) / k - np.sqrt(gamma / k)
    spread = 2 * (np.exp(alpha) - 1) / (1 + np.exp(alpha))
    return spread.clip(lower=0)


def summary_table(df: pd.DataFrame) -> pd.DataFrame:
    """One row per ticker with all liquidity metrics + composite score."""
    g = df.groupby("ticker")
    out = pd.DataFrame({
        "ADV (shares)": g["volume"].mean(),
        "ADTV (Rs cr)": g["turnover_cr"].mean(),
        "Amihud": g["amihud_daily"].mean(),
        "CS Spread (%)": g["cs_spread"].mean() * 100,
        "Volume CV": g["volume"].std() / g["volume"].mean(),
        "Zero-vol days (%)": g["volume"].apply(lambda v: (v == 0).mean() * 100),
        "Avg Price": g["close"].mean(),
        "Volatility (ann. %)": g["ret"].std() * np.sqrt(252) * 100,
    })
    # Percentile ranks: 1.0 = best liquidity
    r = pd.DataFrame({
        "adtv": out["ADTV (Rs cr)"].rank(pct=True),
        "amihud": 1 - out["Amihud"].rank(pct=True) + 1 / len(out),
        "spread": 1 - out["CS Spread (%)"].rank(pct=True) + 1 / len(out),
        "cv": 1 - out["Volume CV"].rank(pct=True) + 1 / len(out),
    })
    out["Liquidity Score"] = (
        0.40 * r["adtv"] + 0.25 * r["amihud"] + 0.25 * r["spread"] + 0.10 * r["cv"]
    ).clip(0, 1) * 100
    out["Bucket"] = pd.cut(
        out["Liquidity Score"], [-1, 40, 70, 101], labels=["Low", "Medium", "High"]
    )
    return out.sort_values("Liquidity Score", ascending=False)


def rolling_metrics(df_t: pd.DataFrame, window: int = 20) -> pd.DataFrame:
    """Rolling liquidity metrics for ONE ticker."""
    d = df_t.sort_values("date").set_index("date")
    return pd.DataFrame({
        "ADTV (Rs cr)": d["turnover_cr"].rolling(window).mean(),
        "Amihud": d["amihud_daily"].rolling(window).mean(),
        "CS Spread (%)": d["cs_spread"].rolling(window).mean() * 100,
        "Volume": d["volume"],
        "Volume MA": d["volume"].rolling(window).mean(),
    })


def correlation_matrix(df: pd.DataFrame) -> pd.DataFrame:
    """Correlation of daily traded value across stocks (liquidity co-movement)."""
    return df.pivot(index="date", columns="ticker", values="turnover_cr").corr()

"""Alpha-stock screener (Screener.in style) with a live-price layer.

Pipeline
--------
1. price_stats()    : price-based numbers from the OHLCV history already loaded (200 DMA base, 52w high, avg volume)
2. stage1()         : cheap pre-filter on those, so fundamentals are only downloaded for a few hundred stocks
3. fundamentals     : Yahoo Finance (or synthetic for offline demo)
4. apply_screen()   : evaluates all 16 criteria; price-driven ones use the LIVE price

Data limits (Yahoo Finance vs Screener.in) - be aware:
  * Yahoo gives only ~4 years of annual statements, so "5-year growth" is a CAGR over the years available (3-4).
  * Yahoo has no FII-only holding; "institutional holding %" (FII + DII) is used.
  * ROCE is computed:  EBIT / (Total assets - Current liabilities).
  * Debtor days = Receivables / Revenue * 365, compared with the value 3 years earlier.
  * "Is SME = 0": the NSE list used is the main-board EQ series, so SME stocks are already excluded.
"""
import os
import pickle
import time
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

IST = timezone(timedelta(hours=5, minutes=30))
CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache")

CRIT_DEFAULTS = dict(
    mcap_min=1000, mcap_max=100000, roce_min=20, qsales_min=12, qprofit_min=10,
    sales5_min=20, profit5_min=15, np_min=0, vol_min=50000, fii_min=0,
    pe_max=110, price_max=9000, down52_max=20,
)

LABELS = [
    ("mcap", "Market cap (Rs cr) in range"), ("roce", "ROCE"),
    ("qsales", "Qtr sales growth YoY"), ("qprofit", "Qtr profit growth YoY"),
    ("sales5", "Sales growth (multi-yr CAGR)"), ("profit5", "Profit growth (multi-yr CAGR)"),
    ("np", "Net profit last year"), ("vol", "Avg volume (20d)"),
    ("fii", "Institutional holding"), ("sme", "Is SME = 0"),
    ("pe", "Price to earning"), ("price", "Current price"),
    ("debtor", "Debtor days < 3 yrs back"), ("dma", "Price > 200 DMA"),
    ("down", "Down from 52w high"),
]
FUNDAMENTAL_KEYS = ["mcap", "roce", "qsales", "qprofit", "sales5", "profit5", "np", "fii", "sme", "pe", "debtor"]


# ---------------------------------------------------------------- market clock
def market_status(now=None):
    now = now or datetime.now(IST)
    open_ = now.weekday() < 5 and (9, 15) <= (now.hour, now.minute) <= (15, 30)
    return ("OPEN" if open_ else "CLOSED"), now


# ---------------------------------------------------------------- price stats
def price_stats(data: pd.DataFrame) -> pd.DataFrame:
    """Per-ticker numbers needed for the price-driven criteria."""
    rows = {}
    for t, g in data.sort_values("date").groupby("ticker"):
        close = g["close"].to_numpy()
        n = len(close)
        rows[t] = dict(
            last_close=close[-1],
            base199=close[-200:-1].sum() if n >= 200 else np.nan,   # 199 closes; live price is the 200th
            high52_prior=g["high"].tail(252).iloc[:-1].max() if n > 1 else np.nan,
            avg_vol20=g["volume"].tail(20).mean(),
            n_days=n,
        )
    return pd.DataFrame.from_dict(rows, orient="index")


def stage1(stats: pd.DataFrame, crit: dict, margin: float = 0.10) -> pd.Index:
    """Loose pre-filter on price/volume (10% margin so intraday moves can still bring a stock in)."""
    p = stats["last_close"]
    dma = (stats["base199"] + p) / 200
    down = (stats["high52_prior"] - p) / stats["high52_prior"] * 100
    m = ((stats["avg_vol20"] > crit["vol_min"]) & (p < crit["price_max"] * (1 + margin))
         & (p > dma * (1 - margin)) & (down < crit["down52_max"] + 10))
    return stats.index[m.fillna(False)]


# ---------------------------------------------------------------- fundamentals
def _row(df, names):
    if df is None or df.empty:
        return None
    df = df.sort_index(axis=1, ascending=False)          # newest column first
    for n in names:
        if n in df.index:
            return df.loc[n].dropna()
    return None


def _cagr(s):
    if s is None or len(s) < 2:
        return np.nan
    v0, vn, n = s.iloc[0], s.iloc[-1], len(s) - 1
    return ((v0 / vn) ** (1 / n) - 1) * 100 if v0 > 0 and vn > 0 else np.nan


def _yoy(s, fallback):
    if s is not None and len(s) >= 5 and s.iloc[4] > 0:
        return (s.iloc[0] / s.iloc[4] - 1) * 100
    return fallback * 100 if fallback is not None else np.nan


def _one_ticker(t):
    import yfinance as yf
    tk = yf.Ticker(f"{t}.NS")
    info = tk.info or {}
    inc, qinc, bs = tk.income_stmt, tk.quarterly_income_stmt, tk.balance_sheet
    rev = _row(inc, ["Total Revenue", "Operating Revenue"])
    ni = _row(inc, ["Net Income", "Net Income Common Stockholders"])
    ebit = _row(inc, ["EBIT", "Operating Income"])
    ta = _row(bs, ["Total Assets"])
    cl = _row(bs, ["Current Liabilities", "Total Current Liabilities"])
    rec = _row(bs, ["Accounts Receivable", "Receivables", "Net Receivables"])
    roce = np.nan
    if ebit is not None and ta is not None and cl is not None and (ta.iloc[0] - cl.iloc[0]) > 0:
        roce = ebit.iloc[0] / (ta.iloc[0] - cl.iloc[0]) * 100
    dd_now = dd_old = np.nan
    if rec is not None and rev is not None and len(rec) >= 4 and len(rev) >= 4:
        dd_now, dd_old = rec.iloc[0] / rev.iloc[0] * 365, rec.iloc[3] / rev.iloc[3] * 365
    mcap = info.get("marketCap")
    inst = info.get("heldPercentInstitutions")
    return dict(
        mcap_cr=mcap / 1e7 if mcap else np.nan,
        roce=roce,
        qsales_yoy=_yoy(_row(qinc, ["Total Revenue", "Operating Revenue"]), info.get("revenueGrowth")),
        qprofit_yoy=_yoy(_row(qinc, ["Net Income", "Net Income Common Stockholders"]), info.get("earningsQuarterlyGrowth")),
        sales_cagr=_cagr(rev), profit_cagr=_cagr(ni),
        np_last_cr=ni.iloc[0] / 1e7 if ni is not None and len(ni) else np.nan,
        fii_pct=inst * 100 if inst is not None else np.nan,
        pe=info.get("trailingPE", np.nan) or np.nan,
        debtor_days=dd_now, debtor_days_3y=dd_old,
    )


def fetch_fundamentals_yahoo(tickers, progress=None, ttl_days=3, workers=8):
    """Download fundamentals (parallel, disk-cached for `ttl_days`)."""
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = os.path.join(CACHE_DIR, "fundamentals.pkl")
    cache = pickle.load(open(path, "rb")) if os.path.exists(path) else {}
    now = time.time()
    todo = [t for t in tickers if t not in cache or now - cache[t][0] > ttl_days * 86400]
    done = 0
    with ThreadPoolExecutor(workers) as ex:
        futs = {ex.submit(_one_ticker, t): t for t in todo}
        for f in as_completed(futs):
            t = futs[f]
            try:
                cache[t] = (now, f.result())
            except Exception:
                cache[t] = (now, {})
            done += 1
            if progress:
                progress(done / max(len(todo), 1), f"Fundamentals: {done} / {len(todo)} stocks")
    pickle.dump(cache, open(path, "wb"))
    df = pd.DataFrame({t: cache[t][1] for t in tickers if t in cache}).T
    for c in ["mcap_cr", "roce", "qsales_yoy", "qprofit_yoy", "sales_cagr", "profit_cagr",
              "np_last_cr", "fii_pct", "pe", "debtor_days", "debtor_days_3y"]:
        df[c] = pd.to_numeric(df.get(c), errors="coerce")
    return df


def synthetic_fundamentals(tickers):
    """Random but plausible fundamentals so the screener works offline (DEMO ONLY).
    About 45% of stocks get a 'quality' profile so the demo shows matches."""
    rows = {}
    for t in tickers:
        r = np.random.default_rng(zlib.crc32(t.encode()))
        dd = r.uniform(30, 120)
        if r.random() < 0.45:   # quality profile
            mcap = float(np.exp(r.uniform(np.log(1500), np.log(60000))))
            rows[t] = dict(
                mcap_cr=mcap, roce=r.uniform(22, 40), qsales_yoy=r.uniform(14, 35), qprofit_yoy=r.uniform(12, 40),
                sales_cagr=r.uniform(21, 35), profit_cagr=r.uniform(16, 35), np_last_cr=mcap / r.uniform(15, 50),
                fii_pct=r.uniform(1, 25), pe=r.uniform(12, 90), debtor_days=dd, debtor_days_3y=dd * r.uniform(1.05, 1.4))
        else:
            mcap = float(np.exp(r.uniform(np.log(300), np.log(300000))))
            rows[t] = dict(
                mcap_cr=mcap, roce=r.uniform(5, 45), qsales_yoy=r.normal(16, 14), qprofit_yoy=r.normal(16, 20),
                sales_cagr=r.normal(20, 12), profit_cagr=r.normal(18, 14),
                np_last_cr=mcap / r.uniform(10, 60) * (1 if r.random() > 0.08 else -1),
                fii_pct=r.uniform(0, 30) * (r.random() > 0.08), pe=r.uniform(8, 140),
                debtor_days=dd, debtor_days_3y=dd * r.uniform(0.8, 1.4))
    return pd.DataFrame.from_dict(rows, orient="index")


# ---------------------------------------------------------------- live prices
def fetch_live_yahoo(tickers) -> pd.Series:
    """Latest 1-minute price for each ticker (one batched request)."""
    import yfinance as yf
    syms = [f"{t}.NS" for t in tickers]
    raw = yf.download(syms, period="1d", interval="1m", group_by="ticker", progress=False, threads=True)
    out = {}
    for t, s in zip(tickers, syms):
        try:
            sub = (raw[s] if len(syms) > 1 else raw).dropna(subset=["Close"])
            if len(sub):
                out[t] = float(sub["Close"].iloc[-1])
        except Exception:
            pass
    return pd.Series(out, dtype=float)


def simulate_live(prev: pd.Series, vol=0.0007) -> pd.Series:
    """Offline demo: random-walk tick around the previous price."""
    return prev * np.exp(np.random.normal(0, vol, len(prev)))


# ---------------------------------------------------------------- screening
def apply_screen(fund, stats, live_px, crit, missing_pass=False):
    d = fund.join(stats, how="inner")
    d["price"] = live_px.reindex(d.index).fillna(d["last_close"])
    d["dma200"] = (d["base199"] + d["price"]) / 200
    d["high52"] = np.maximum(d["high52_prior"], d["price"])
    d["down52"] = (d["high52"] - d["price"]) / d["high52"] * 100

    def ok(cond, missing):
        return (cond | missing) if missing_pass else cond

    na = lambda *cols: d[list(cols)].isna().any(axis=1)
    f = pd.DataFrame(index=d.index)
    f["f_mcap"] = ok((d.mcap_cr > crit["mcap_min"]) & (d.mcap_cr < crit["mcap_max"]), na("mcap_cr"))
    f["f_roce"] = ok(d.roce > crit["roce_min"], na("roce"))
    f["f_qsales"] = ok(d.qsales_yoy > crit["qsales_min"], na("qsales_yoy"))
    f["f_qprofit"] = ok(d.qprofit_yoy > crit["qprofit_min"], na("qprofit_yoy"))
    f["f_sales5"] = ok(d.sales_cagr > crit["sales5_min"], na("sales_cagr"))
    f["f_profit5"] = ok(d.profit_cagr > crit["profit5_min"], na("profit_cagr"))
    f["f_np"] = ok(d.np_last_cr > crit["np_min"], na("np_last_cr"))
    f["f_vol"] = d.avg_vol20 > crit["vol_min"]
    f["f_fii"] = ok(d.fii_pct > crit["fii_min"], na("fii_pct"))
    f["f_sme"] = True
    f["f_pe"] = ok(d.pe < crit["pe_max"], na("pe"))
    f["f_price"] = d.price < crit["price_max"]
    f["f_debtor"] = ok(d.debtor_days < d.debtor_days_3y, na("debtor_days", "debtor_days_3y"))
    f["f_dma"] = d.price > d.dma200
    f["f_down"] = d.down52 < crit["down52_max"]
    f = f.fillna(False).astype(bool)
    d = pd.concat([d, f], axis=1)
    d["criteria_met"] = f.sum(axis=1)
    d["passes"] = f.all(axis=1)
    return d


def funnel(d: pd.DataFrame) -> pd.DataFrame:
    """How many stocks pass each criterion alone, and cumulatively."""
    rows, mask = [], pd.Series(True, index=d.index)
    for k, label in LABELS:
        mask &= d[f"f_{k}"]
        rows.append({"Criterion": label, "Pass alone": int(d[f"f_{k}"].sum()), "Pass cumulative": int(mask.sum())})
    return pd.DataFrame(rows)

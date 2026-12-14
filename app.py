"""NSE Equity Liquidity Analysis Dashboard  --  run:  streamlit run app.py"""
from datetime import date, datetime, timedelta

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

import data_loader as dl
import liquidity as lq
import screener
import theme

st.set_page_config(page_title="EQUITYVEDH", page_icon="📊", layout="wide")
APP_NAME = "EQUITYVEDH"   # <- change to your own brand / project name
APP_TAGLINE = "NSE Equity Liquidity Analysis & Alpha Screener"
theme.apply_theme()
theme.header(APP_NAME, APP_TAGLINE, screener.market_status()[0])

COLORS = {"High": "#2e7d32", "Medium": "#f9a825", "Low": "#c62828"}


@st.cache_data(ttl=86400, show_spinner="Fetching NSE stock list...")
def nse_symbols():
    return dl.get_nse_symbols()


@st.cache_data(show_spinner="Preparing data...")
def make_sample(tickers, start, end):
    return dl.generate_sample(list(tickers), start, end)


@st.cache_data
def read_csv(file):
    return dl.load_csv(file)


@st.cache_data(ttl=60, show_spinner=False)
def get_live_quote(ticker):
    """Best-effort Yahoo quote; returns None when a quote is unavailable."""
    try:
        q = screener.fetch_live_yahoo([ticker])
        return float(q.iloc[0]) if not q.empty else None
    except Exception:
        return None


@st.cache_data(ttl=900, show_spinner=False)
def get_stock_news(ticker):
    """Fetch recent headlines from Yahoo Finance. News availability varies by ticker."""
    import yfinance as yf
    items = yf.Ticker(f"{ticker}.NS").news or []
    rows = []
    for item in items:
        content = item.get("content", item)
        title = content.get("title")
        if not title:
            continue
        provider = content.get("provider", {}) or {}
        canonical = content.get("canonicalUrl", {}) or content.get("clickThroughUrl", {}) or {}
        pub = content.get("pubDate")
        rows.append({
            "Headline": title,
            "Publisher": provider.get("displayName", "Yahoo Finance"),
            "Published": pub or "Date unavailable",
            "URL": canonical.get("url", ""),
        })
    return rows


def make_recommendations(summary, data):
    """Rank alpha-screen candidates using alpha criteria, liquidity and momentum."""
    state = st.session_state.get("scr")
    if not state or not state.get("cand"):
        return pd.DataFrame(), False
    candidates = state["cand"]
    fund = state["fund"].reindex(candidates)
    stats = state["stats"]
    probe = screener.apply_screen(fund, stats, stats["last_close"], state["crit"], state["missing"])
    probe = probe.join(summary[["Liquidity Score", "Bucket", "ADTV (Rs cr)", "CS Spread (%)"]], how="inner")
    momentum = data.sort_values("date").groupby("ticker").tail(64).groupby("ticker").apply(
        lambda g: (g["close"].iloc[-1] / g["close"].iloc[0] - 1) * 100 if len(g) > 1 and g["close"].iloc[0] else 0
    )
    probe["63d Return %"] = momentum.reindex(probe.index)
    alpha_score = probe["criteria_met"].fillna(0) / 15 * 100
    liquidity_score = probe["Liquidity Score"].fillna(0)
    momentum_score = probe["63d Return %"].rank(pct=True).fillna(0.5) * 100
    probe["Recommendation Score"] = (0.45 * liquidity_score + 0.40 * alpha_score + 0.15 * momentum_score).clip(0, 100)
    probe["Screen passed"] = probe["passes"]
    # Prefer stocks passing every live criterion; if none, show strongest partial matches transparently.
    passed = probe[probe["passes"]]
    ranked = passed if not passed.empty else probe
    return ranked.sort_values(["Recommendation Score", "criteria_met"], ascending=False).head(5), not passed.empty


@st.cache_data(ttl=300, show_spinner=False)
def calculate_rsi(close, period=14):
    delta = close.diff()
    gain = delta.clip(lower=0).rolling(period).mean()
    loss = -delta.clip(upper=0).rolling(period).mean()
    rs = gain / loss.replace(0, float("nan"))
    return 100 - (100 / (1 + rs))


# ---------------- Sidebar ----------------
st.sidebar.header("Data")
source = st.sidebar.radio("Source", ["Sample (offline)", "Yahoo Finance (live NSE)", "Upload CSV"])

all_syms, sym_status = nse_symbols()
universe = st.sidebar.radio("Stock universe", ["NIFTY 50 sample (20)", "All NSE listed stocks", "Pick my own"])
if universe.startswith("NIFTY"):
    tickers = dl.NIFTY_SAMPLE
elif universe.startswith("All"):
    limit = st.sidebar.number_input("Max stocks (0 = all)", 0, len(all_syms), 0, step=100)
    tickers = all_syms[:limit] if limit else all_syms
    msg = {"live": "NSE list fetched live", "cached": "NSE list from local cache",
           "fallback": "Could not reach NSE - using a small fallback list"}[sym_status]
    st.sidebar.caption(f"{len(tickers)} stocks · {msg}")
    if source.startswith("Yahoo") and len(tickers) > 300:
        st.sidebar.warning("Downloading this many stocks can take several minutes the first time "
                           "(it is cached afterwards).")
else:
    tickers = st.sidebar.multiselect("Stocks", all_syms, default=dl.NIFTY_SAMPLE[:10])

end = st.sidebar.date_input("End date", date.today())
start = st.sidebar.date_input("Start date", end - timedelta(days=365))
window = st.sidebar.slider("Rolling window (days)", 5, 60, 20)
min_days = st.sidebar.slider("Min trading days required", 10, 200, 60)
uploaded = st.sidebar.file_uploader("CSV (date,ticker,open,high,low,close,volume)", type="csv") \
    if source == "Upload CSV" else None

# ---------------- Load data ----------------
failed = []
if source == "Upload CSV":
    if not uploaded:
        st.info("Upload a CSV to begin.")
        st.stop()
    raw = read_csv(uploaded)
elif source.startswith("Sample"):
    if not tickers:
        st.info("Select at least one stock in the sidebar.")
        st.stop()
    raw = make_sample(tuple(tickers), start, end)
    st.caption("⚠️ Showing synthetic sample data. Switch to 'Yahoo Finance' for real NSE data.")
else:
    if not tickers:
        st.info("Select at least one stock in the sidebar.")
        st.stop()
    key = (tuple(tickers), str(start), str(end))
    if st.session_state.get("yahoo_key") != key:
        if not st.sidebar.button("⬇️ Load data from Yahoo", type="primary"):
            st.info("Choose your stocks and dates, then click **Load data from Yahoo** in the sidebar.")
            st.stop()
        bar = st.progress(0.0, "Starting download...")
        try:
            raw, failed = dl.fetch_yahoo_chunked(list(tickers), start, end,
                                                 progress=lambda f, m: bar.progress(f, m))
        except Exception as e:
            bar.empty()
            st.error(f"Could not load data: {e}")
            st.stop()
        bar.empty()
        st.session_state.update(yahoo_key=key, yahoo_raw=raw, yahoo_failed=failed)
    raw, failed = st.session_state["yahoo_raw"], st.session_state["yahoo_failed"]
    if failed:
        with st.expander(f"⚠️ {len(failed)} stocks returned no data (delisted / suspended / new)"):
            st.write(", ".join(failed))

# keep only stocks with enough history
counts = raw.groupby("ticker")["date"].count()
raw = raw[raw["ticker"].isin(counts[counts >= min_days].index)]
if raw.empty:
    st.warning("No stocks have enough trading days. Lower 'Min trading days required' or widen the dates.")
    st.stop()

data = lq.add_base_columns(raw)
summary = lq.summary_table(data)

# ---------------- Quote strip + KPIs ----------------
quote_ticker = st.selectbox("Stock quote", summary.index.tolist(), key="quote_ticker")
quote_history = data[data["ticker"] == quote_ticker].sort_values("date").tail(252)
last_close = float(quote_history["close"].iloc[-1])
current_quote = get_live_quote(quote_ticker) if source.startswith("Yahoo") else None
current_price = current_quote if current_quote is not None else last_close
quote_low = float(quote_history["low"].min())
quote_high = float(quote_history["high"].max())
quote_source = "Yahoo latest quote" if current_quote is not None else ("Historical last close" if source.startswith("Yahoo") else "Sample / uploaded / last close")
q1, q2, q3, q4 = st.columns(4)
q1.metric(f"{quote_ticker} · Current price", f"₹{current_price:,.2f}",
          f"{(current_price / last_close - 1) * 100:+.2f}% vs last close" if last_close else None)
q2.metric("52-week low", f"₹{quote_low:,.2f}")
q3.metric("52-week high", f"₹{quote_high:,.2f}")
q4.metric("Last historical close", f"₹{last_close:,.2f}")
st.caption(f"Quote source: {quote_source}. 52-week range is calculated from the loaded daily history; it may be shorter than 52 weeks if your selected date range is shorter.")

k1, k2, k3, k4 = st.columns(4)
k1.metric("Stocks analysed", len(summary))
k2.metric("Most liquid", summary.index[0], f"Score {summary['Liquidity Score'].iloc[0]:.0f}")
k3.metric("Least liquid", summary.index[-1], f"Score {summary['Liquidity Score'].iloc[-1]:.0f}")
k4.metric("Median ADTV", f"Rs {summary['ADTV (Rs cr)'].median():,.1f} cr")

theme.ticker_tape(summary)

# Compact recommendation panel at the right side of the dashboard header.
head_left, head_right = st.columns([3.2, 1.3])
with head_left:
    st.markdown("### Market overview")
    st.caption("Use the tabs below for liquidity analysis, the alpha screener, advanced charts and market news.")
with head_right:
    st.markdown("### ⭐ Top 5 picks")
    top_preview, has_full_pass = make_recommendations(summary, data)
    if top_preview.empty:
        st.info("Run the Alpha Screener to generate recommendations using both fundamentals and liquidity.")
    else:
        for rank, (symbol, row) in enumerate(top_preview.iterrows(), 1):
            st.markdown(f"**{rank}. {symbol}** · {row['Recommendation Score']:.0f}/100")
        st.caption("Passing all criteria" if has_full_pass else "Best partial matches · review failed criteria")

tab1, tabL, tab2, tab3, tabS, tabRec, tabCharts, tabNews, tab4 = st.tabs(
    ["🏆 Ranking", "💧 Liquidity Info", "🔍 Stock deep-dive", "⚖️ Compare", "🎯 Alpha Screener",
     "⭐ Top 5 Picks", "📈 Advanced Charts", "📰 Stock News", "🗂️ Data"])

# ---------------- Tab 1: ranking ----------------
with tab1:
    f1, f2, f3 = st.columns([2, 2, 2])
    buckets = f1.multiselect("Liquidity bucket", ["High", "Medium", "Low"], default=["High", "Medium", "Low"])
    search = f2.text_input("Search symbol", "").upper().strip()
    top_n = f3.slider("Stocks shown in charts", 5, min(100, len(summary)), min(25, len(summary)))
    view = summary[summary["Bucket"].isin(buckets)]
    if search:
        view = view[view.index.str.contains(search)]
    if view.empty:
        st.warning("No stocks match the filters.")
    else:
        order = st.radio("Chart shows", ["Most liquid", "Least liquid"], horizontal=True)
        shown = view.head(top_n) if order == "Most liquid" else view.tail(top_n).iloc[::-1]
        left, right = st.columns([3, 2])
        with left:
            fig = px.bar(shown.reset_index(), x="Liquidity Score", y="ticker", orientation="h",
                         color="Bucket", color_discrete_map=COLORS,
                         title=f"Composite Liquidity Score - {order.lower()} {len(shown)}")
            fig.update_layout(yaxis=dict(autorange="reversed"), height=max(420, 22 * len(shown)))
            st.plotly_chart(fig, width="stretch")
        with right:
            sc = view.reset_index()
            sc["label"] = sc["ticker"].where(sc["ticker"].isin(shown.index), "")
            fig = px.scatter(sc, x="ADTV (Rs cr)", y="CS Spread (%)", color="Bucket", text="label",
                             log_x=True, color_discrete_map=COLORS, hover_name="ticker",
                             title="Traded value vs. spread (log x)")
            fig.update_traces(textposition="top center")
            fig.update_layout(height=max(420, 22 * len(shown)))
            st.plotly_chart(fig, width="stretch")

        st.subheader(f"Metrics table ({len(view)} stocks)")
        st.dataframe(
            view.style.format({
                "ADV (shares)": "{:,.0f}", "ADTV (Rs cr)": "{:,.1f}", "Amihud": "{:.2e}",
                "CS Spread (%)": "{:.3f}", "Volume CV": "{:.2f}", "Zero-vol days (%)": "{:.1f}",
                "Avg Price": "{:,.1f}", "Volatility (ann. %)": "{:.1f}", "Liquidity Score": "{:.1f}",
            }).background_gradient(subset=["Liquidity Score"], cmap="RdYlGn"),
            width="stretch", height=450,
        )
        st.download_button("Download metrics (CSV)", view.to_csv().encode(), "liquidity_summary.csv")


# ---------------- Tab 2: deep dive ----------------
with tab2:
    t = st.selectbox("Select stock", summary.index.tolist())
    d = data[data["ticker"] == t]
    roll = lq.rolling_metrics(d, window)

    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.6, 0.4],
                        vertical_spacing=0.04, subplot_titles=("Price", "Volume"))
    fig.add_trace(go.Candlestick(x=d["date"], open=d["open"], high=d["high"], low=d["low"],
                                 close=d["close"], name="Price"), row=1, col=1)
    fig.add_trace(go.Bar(x=roll.index, y=roll["Volume"], name="Volume", marker_color="#90a4ae"), row=2, col=1)
    fig.add_trace(go.Scatter(x=roll.index, y=roll["Volume MA"], name=f"{window}d avg",
                             line=dict(color="#d84315")), row=2, col=1)
    fig.update_layout(height=560, xaxis_rangeslider_visible=False, showlegend=False)
    st.plotly_chart(fig, width="stretch")

    a, b, c = st.columns(3)
    for col, m in zip((a, b, c), ("ADTV (Rs cr)", "CS Spread (%)", "Amihud")):
        f = px.line(roll.reset_index(), x="date", y=m, title=f"Rolling {window}d {m}")
        f.update_layout(height=300)
        col.plotly_chart(f, width="stretch")

    r = summary.loc[t]
    st.success(f"**{t}** - Liquidity score **{r['Liquidity Score']:.0f}/100** ({r['Bucket']}). "
               f"Trades about Rs {r['ADTV (Rs cr)']:,.1f} cr/day with an estimated spread of {r['CS Spread (%)']:.3f}%.")

# ---------------- Tab 3: compare ----------------
with tab3:
    metric = st.selectbox("Metric", ["ADTV (Rs cr)", "Amihud", "CS Spread (%)", "Volume"])
    picks = st.multiselect("Stocks to compare", summary.index.tolist(), default=summary.index[:4].tolist())
    if picks:
        fr = pd.concat([lq.rolling_metrics(data[data.ticker == p], window)[metric].rename(p) for p in picks], axis=1)
        st.plotly_chart(px.line(fr.reset_index().melt("date", var_name="Stock", value_name=metric),
                                x="date", y=metric, color="Stock", title=f"{metric} - rolling {window}d"),
                        width="stretch")
        if len(picks) > 1:
            corr = lq.correlation_matrix(data[data.ticker.isin(picks)])
            st.plotly_chart(px.imshow(corr, text_auto=".2f", color_continuous_scale="RdBu_r", zmin=-1, zmax=1,
                                      title="Correlation of daily traded value"), width="stretch")


# ---------------- Liquidity Info tab ----------------
with tabL:
    theme.section("💧", "Liquidity information")
    n_all = len(summary)
    k1, k2, k3 = st.columns(3)
    for col, b in zip((k1, k2, k3), ("High", "Medium", "Low")):
        n_b = int((summary["Bucket"] == b).sum())
        col.metric(f"{b} liquidity stocks", n_b, f"{n_b / n_all * 100:.0f}% of {n_all}", delta_color="off")

    st.markdown("""
| Metric | What it tells you | Better when |
|---|---|---|
| **ADTV (Rs cr)** | Average money traded per day (`close x volume`) | Higher |
| **ADV (shares)** | Average shares traded per day | Higher |
| **Amihud illiquidity** | Price move caused per Rs crore traded (`mean(abs(return) / traded value)`) | Lower |
| **Corwin-Schultz spread (%)** | Bid-ask spread estimated from daily High/Low - your approximate cost to buy and sell immediately | Lower |
| **Volume CV** | How erratic daily volume is (std / mean) | Lower |
| **Zero-volume days (%)** | Days with no trading at all | Lower |
| **Liquidity score** | Percentile-rank blend across loaded stocks: ADTV 40%, Amihud 25%, Spread 25%, Volume CV 10% | Higher |

**Buckets:** High >= 70 · Medium 40-70 · Low < 40. Scores are *relative* to the stocks currently loaded.
    """)
    hist = px.histogram(summary.reset_index(), x="Liquidity Score", color="Bucket", nbins=30,
                        color_discrete_map=COLORS, title="Distribution of liquidity scores")
    hist.update_layout(height=320)
    st.plotly_chart(hist, width="stretch")

    st.markdown("#### Check one stock")
    lc1, lc2 = st.columns([2, 1])
    pick = lc1.selectbox("Stock", summary.index.tolist(), key="liq_pick")
    pos_lakh = lc2.number_input("Your position size (Rs lakh)", 0.1, 100000.0, 10.0, step=5.0)
    r = summary.loc[pick]
    rank = int(summary.index.get_loc(pick)) + 1
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Liquidity score", f"{r['Liquidity Score']:.0f}/100", f"{r['Bucket']} · rank {rank}/{n_all}", delta_color="off")
    m2.metric("ADTV", f"Rs {r['ADTV (Rs cr)']:,.1f} cr")
    m3.metric("Est. spread", f"{r['CS Spread (%)']:.3f}%")
    m4.metric("Volume CV", f"{r['Volume CV']:.2f}")
    adtv = r["ADTV (Rs cr)"]
    max_order_lakh = adtv                                     # 1% of ADTV (cr) == adtv lakh
    days_exit = (pos_lakh / 100) / (0.10 * adtv) if adtv > 0 else float("inf")
    st.info(
        f"**{pick}** trades about Rs {adtv:,.1f} cr a day. A single order up to roughly **Rs {max_order_lakh:,.1f} lakh** "
        f"(1% of daily value) should have little market impact. At a 10% participation rate, a Rs {pos_lakh:,.1f} lakh position "
        f"would take about **{days_exit:,.2f} trading day(s)** to exit. Estimated spread: {r['CS Spread (%)']:.3f}%. "
        f"These are rules of thumb from historical data, not guarantees."
    )
    st.dataframe(summary[["Liquidity Score", "Bucket", "ADTV (Rs cr)", "ADV (shares)", "CS Spread (%)", "Amihud",
                          "Volume CV", "Zero-vol days (%)"]].style.format({
        "Liquidity Score": "{:.1f}", "ADTV (Rs cr)": "{:,.1f}", "ADV (shares)": "{:,.0f}",
        "CS Spread (%)": "{:.3f}", "Amihud": "{:.2e}", "Volume CV": "{:.2f}", "Zero-vol days (%)": "{:.1f}"}),
        width="stretch", height=300)

# ---------------- Alpha Screener tab ----------------
with tabS:
    theme.section("🎯", "Alpha Stock Screener")
    if source == "Upload CSV":
        st.info("The screener needs the **Sample (offline)** or **Yahoo Finance** source (it needs fundamentals).")
    else:
        use_yahoo = source.startswith("Yahoo")
        st.caption("Fundamentals come from Yahoo Finance (approximations - see 'Data notes'). Price-driven criteria "
                   "(price, 200 DMA, distance from 52-week high) are recalculated on every live refresh."
                   if use_yahoo else "⚠️ Offline demo: fundamentals and live ticks are SIMULATED. Use Yahoo Finance for real data.")

        with st.expander("⚙️ Screen criteria (editable)"):
            cc = screener.CRIT_DEFAULTS
            a1, a2, a3 = st.columns(3)
            crit = dict(
                mcap_min=a1.number_input("Market cap > (Rs cr)", value=cc["mcap_min"]),
                mcap_max=a1.number_input("Market cap < (Rs cr)", value=cc["mcap_max"]),
                roce_min=a1.number_input("ROCE > (%)", value=cc["roce_min"]),
                qsales_min=a1.number_input("Qtr sales growth YoY > (%)", value=cc["qsales_min"]),
                qprofit_min=a2.number_input("Qtr profit growth YoY > (%)", value=cc["qprofit_min"]),
                sales5_min=a2.number_input("Sales growth multi-yr > (%)", value=cc["sales5_min"]),
                profit5_min=a2.number_input("Profit growth multi-yr > (%)", value=cc["profit5_min"]),
                np_min=a2.number_input("Net profit last year > (Rs cr)", value=cc["np_min"]),
                vol_min=a3.number_input("Avg volume (20d) >", value=cc["vol_min"]),
                fii_min=a3.number_input("Institutional holding > (%)", value=cc["fii_min"]),
                pe_max=a3.number_input("P/E <", value=cc["pe_max"]),
                price_max=a3.number_input("Current price < (Rs)", value=cc["price_max"]),
                down52_max=a3.number_input("Down from 52w high < (%)", value=cc["down52_max"]),
            )
            st.caption("Fixed rules: Is SME = 0 · Debtor days < debtor days 3 years back · Price > 200 DMA")
        o1, o2, o3 = st.columns([1.2, 1, 1.4])
        missing_pass = o1.checkbox("Count missing data as pass", False,
                                   help="Yahoo has gaps for many Indian stocks. Off = strict.")
        live_on = o2.toggle("Live updates", True)
        interval = o3.select_slider("Refresh every", [1, 2, 5, 10, 30, 60], value=1, format_func=lambda x: f"{x} s")
        show_all = st.checkbox("Also show stocks that pass fundamentals but miss a price rule right now", False)
        stats = screener.price_stats(raw)
        if (stats["n_days"] < 200).all():
            st.warning("Need at least 200 trading days of history for the 200 DMA - set a start date ~1 year back.")

        if st.button("▶ Run screener", type="primary"):
            stage = screener.stage1(stats, crit)
            bar = st.progress(0.0, "Fetching fundamentals...")
            try:
                fund = screener.fetch_fundamentals_yahoo(list(stage), progress=lambda f, m: bar.progress(f, m)) \
                    if use_yahoo else screener.synthetic_fundamentals(list(stage))
            except Exception as e:
                bar.empty()
                st.error(f"Could not fetch fundamentals: {e}")
                st.stop()
            bar.empty()
            probe = screener.apply_screen(fund, stats, stats["last_close"], crit, missing_pass)
            fkeys = [f"f_{k}" for k in screener.FUNDAMENTAL_KEYS]
            cand = probe.index[probe[fkeys].all(axis=1)].tolist()
            st.session_state["scr"] = dict(
                fund=fund, stats=stats, crit=crit, missing=missing_pass, cand=cand, stage_n=len(stage),
                funnel=screener.funnel(probe), sim_px=stats["last_close"].reindex(cand).copy())
            st.toast(f"Screener finished: {len(cand)} stocks passed the fundamental filters", icon="🎯")

        if "scr" not in st.session_state:
            st.info("Set your criteria and click **Run screener**. Only stocks that pass the price/volume pre-filter "
                    "have their fundamentals downloaded, which keeps it fast.")
        else:
            S = st.session_state["scr"]
            run_every = f"{interval}s" if live_on else None

            @st.fragment(run_every=run_every)
            def live_panel():
                cand = S["cand"]
                status, now = screener.market_status()
                h1, h2, h3 = st.columns(3)
                h1.markdown(theme.live_badge(status), unsafe_allow_html=True)
                h2.metric("Last update (IST)", now.strftime("%H:%M:%S"))
                if not cand:
                    h3.metric("Stocks matching", 0)
                    st.warning("No stock passes the fundamental filters. Loosen the criteria or tick "
                               "'Count missing data as pass'.")
                    return
                note = ""
                if use_yahoo:
                    try:
                        px_ = screener.fetch_live_yahoo(cand)
                    except Exception:
                        px_, note = S["stats"]["last_close"], "Live feed failed - showing last close."
                    if px_.empty:
                        px_, note = S["stats"]["last_close"], "No live quotes returned - showing last close."
                else:
                    px_ = screener.simulate_live(S["sim_px"])
                    S["sim_px"] = px_
                res = screener.apply_screen(S["fund"].loc[cand], S["stats"], px_, S["crit"], S["missing"])
                h3.metric("Stocks matching ALL criteria", int(res["passes"].sum()), f"of {len(cand)} fundamental passes",
                          delta_color="off")
                if note:
                    st.caption(note)
                out = res if show_all else res[res["passes"]]
                if out.empty:
                    st.info("No stock matches every criterion at this moment.")
                    return
                liq = summary.reindex(out.index)[["Liquidity Score", "Bucket", "ADTV (Rs cr)", "CS Spread (%)"]]
                tbl = pd.concat([out[["price", "mcap_cr", "roce", "qsales_yoy", "qprofit_yoy", "sales_cagr", "profit_cagr",
                                      "pe", "fii_pct", "debtor_days", "debtor_days_3y", "dma200", "down52", "avg_vol20",
                                      "criteria_met"]], liq], axis=1)
                tbl.columns = ["Price", "Mcap (cr)", "ROCE %", "Qtr Sales YoY %", "Qtr Profit YoY %", "Sales CAGR %",
                               "Profit CAGR %", "P/E", "Inst. hold %", "Debtor days", "Debtor days (3y ago)", "200 DMA",
                               "Down from 52w high %", "Avg vol (20d)", "Criteria met (of 15)", "Liquidity Score",
                               "Bucket", "ADTV (Rs cr)", "Spread %"]
                tbl = tbl.sort_values(["Criteria met (of 15)", "Liquidity Score"], ascending=False)
                st.dataframe(tbl.style.format({
                    "Price": "{:,.2f}", "Mcap (cr)": "{:,.0f}", "ROCE %": "{:.1f}", "Qtr Sales YoY %": "{:.1f}",
                    "Qtr Profit YoY %": "{:.1f}", "Sales CAGR %": "{:.1f}", "Profit CAGR %": "{:.1f}", "P/E": "{:.1f}",
                    "Inst. hold %": "{:.1f}", "Debtor days": "{:.0f}", "Debtor days (3y ago)": "{:.0f}",
                    "200 DMA": "{:,.2f}", "Down from 52w high %": "{:.1f}", "Avg vol (20d)": "{:,.0f}",
                    "Liquidity Score": "{:.0f}", "ADTV (Rs cr)": "{:,.1f}", "Spread %": "{:.3f}"}, na_rep="-"),
                    width="stretch", height=420)

            live_panel()

            with st.expander("📉 Screening funnel (how many stocks pass each criterion)"):
                st.caption(f"{len(stats)} stocks loaded → {S['stage_n']} passed the price/volume pre-filter → "
                           f"fundamentals checked. Evaluated at last close.")
                st.dataframe(S["funnel"], width="stretch", hide_index=True)
            with st.expander("ℹ️ Data notes"):
                st.markdown("""
- **Live updates:** Yahoo Finance quotes are free and can be delayed; one request can take 1-3 s, so a 1-second refresh is best-effort.
  For true tick-by-tick NSE data you need a broker API (Zerodha Kite, Upstox, Angel One).
- **Multi-year growth:** Yahoo has ~4 years of annual data, so this is a 3-4 year CAGR, not a strict 5-year figure.
- **Institutional holding** = FII + DII (Yahoo does not split out FII).
- **ROCE** = EBIT / (Total assets - Current liabilities). **Debtor days** = Receivables / Revenue x 365.
- **Volume** uses the 20-day average (a partial intraday volume would wrongly fail stocks in the morning).
- Not investment advice - always verify on Screener.in / company filings.
                """)

# ---------------- Top 5 recommendations ----------------
with tabRec:
    theme.section("⭐", "Top 5 stock recommendations")
    recs, all_pass = make_recommendations(summary, data)
    if recs.empty:
        st.info("No alpha-screen results are available yet. Open the Alpha Screener tab, choose your criteria and click **Run screener**.")
    else:
        st.caption("Ranking formula: 45% liquidity score + 40% alpha-screen criteria + 15% 63-trading-day momentum. This is a research shortlist, not a guarantee of returns.")
        if not all_pass:
            st.warning("No candidate currently passes every alpha criterion. These are the strongest partial matches; check the criteria and missing data before using this list.")
        display = recs[["Recommendation Score", "Liquidity Score", "Bucket", "ADTV (Rs cr)", "CS Spread (%)",
                        "criteria_met", "63d Return %", "price", "passes"]].copy()
        display.columns = ["Combined score", "Liquidity score", "Liquidity", "ADTV (Rs cr)", "Spread %",
                           "Alpha criteria met", "63d return %", "Current/last price", "Passes all rules"]
        st.dataframe(display.style.format({"Combined score": "{:.1f}", "Liquidity score": "{:.1f}",
            "ADTV (Rs cr)": "{:,.2f}", "Spread %": "{:.3f}", "63d return %": "{:+.2f}",
            "Current/last price": "₹{:,.2f}"}, na_rep="-"), width="stretch", hide_index=False)
        selected_rec = st.selectbox("Open a recommended stock", recs.index.tolist(), key="recommended_stock")
        st.write(f"**{selected_rec}** — Alpha criteria: {int(recs.loc[selected_rec, 'criteria_met'])}/15 · "
                 f"Liquidity: {recs.loc[selected_rec, 'Liquidity Score']:.1f}/100 · "
                 f"63-day return: {recs.loc[selected_rec, '63d Return %']:+.2f}%")
        st.caption("The alpha screener uses Yahoo Finance fundamentals, which may be incomplete or delayed. Verify financial statements and current prices independently.")

# ---------------- Advanced chart workspace ----------------
with tabCharts:
    theme.section("📈", "Advanced stock charts")
    chart_ticker = st.selectbox("Choose NSE stock", summary.index.tolist(), key="chart_ticker")
    chart_data = data[data["ticker"] == chart_ticker].sort_values("date").copy()
    chart_kind = st.radio("Chart style", ["Candlestick", "Line", "Area"], horizontal=True)
    ind1, ind2, ind3, ind4 = st.columns(4)
    show_ma20 = ind1.checkbox("MA 20", True, key="ma20")
    show_ma50 = ind2.checkbox("MA 50", True, key="ma50")
    show_ma200 = ind3.checkbox("MA 200", False, key="ma200")
    show_rsi = ind4.checkbox("RSI 14", True, key="rsi14")
    chart_data["MA20"] = chart_data["close"].rolling(20).mean()
    chart_data["MA50"] = chart_data["close"].rolling(50).mean()
    chart_data["MA200"] = chart_data["close"].rolling(200).mean()
    fig = go.Figure()
    if chart_kind == "Candlestick":
        fig.add_trace(go.Candlestick(x=chart_data["date"], open=chart_data["open"], high=chart_data["high"],
                                     low=chart_data["low"], close=chart_data["close"], name=chart_ticker))
    elif chart_kind == "Line":
        fig.add_trace(go.Scatter(x=chart_data["date"], y=chart_data["close"], mode="lines", name="Close"))
    else:
        fig.add_trace(go.Scatter(x=chart_data["date"], y=chart_data["close"], mode="lines", fill="tozeroy", name="Close"))
    for enabled, col, label in [(show_ma20, "MA20", "20-day MA"), (show_ma50, "MA50", "50-day MA"),
                                (show_ma200, "MA200", "200-day MA")]:
        if enabled:
            fig.add_trace(go.Scatter(x=chart_data["date"], y=chart_data[col], mode="lines", name=label))
    fig.update_layout(height=560, title=f"{chart_ticker} · Price and moving averages", xaxis_rangeslider_visible=True,
                      hovermode="x unified", legend_orientation="h")
    st.plotly_chart(fig, width="stretch")
    vol_fig = go.Figure(go.Bar(x=chart_data["date"], y=chart_data["volume"], name="Volume"))
    vol_fig.update_layout(height=230, title="Daily traded volume", hovermode="x unified")
    st.plotly_chart(vol_fig, width="stretch")
    if show_rsi:
        rsi = calculate_rsi(chart_data["close"])
        rsi_fig = go.Figure(go.Scatter(x=chart_data["date"], y=rsi, name="RSI 14", mode="lines"))
        rsi_fig.add_hline(y=70, line_dash="dash")
        rsi_fig.add_hline(y=30, line_dash="dash")
        rsi_fig.update_layout(height=250, title="Relative Strength Index (14)", yaxis_range=[0, 100])
        st.plotly_chart(rsi_fig, width="stretch")
    st.caption("Charts use the daily OHLCV history loaded in the sidebar. This is a Plotly-based chart workspace, not the TradingView data/feed or broker terminal.")

# ---------------- Stock news ----------------
with tabNews:
    theme.section("📰", "Latest stock updates")
    news_ticker = st.selectbox("News for stock", summary.index.tolist(), key="news_ticker")
    auto_news = st.checkbox("Automatically check for updates every 15 minutes", value=True)
    if st.button("↻ Refresh news now", key="refresh_news"):
        get_stock_news.clear()
    if source.startswith("Sample"):
        st.info("Switch to Yahoo Finance (live NSE) to retrieve real stock news. Sample mode contains synthetic prices and no real news feed.")
    else:
        @st.fragment(run_every="15m" if auto_news else None)
        def news_panel():
            try:
                news_items = get_stock_news(news_ticker)
                st.caption(f"Last checked: {datetime.now().strftime('%d %b %Y, %H:%M:%S')} · Cached for up to 15 minutes")
                if not news_items:
                    st.info("No recent headlines were returned for this ticker. Try another stock or refresh later.")
                for item in news_items[:15]:
                    st.markdown(f"**{item['Headline']}**")
                    st.caption(f"{item['Publisher']} · {item['Published']}")
                    if item["URL"]:
                        st.markdown(f"[Read full update]({item['URL']})")
                    st.divider()
            except Exception as exc:
                st.warning(f"Could not load news right now: {exc}")
        news_panel()
    st.caption("Headlines are provided by Yahoo Finance and may not cover every NSE announcement. For material corporate disclosures, verify the NSE/BSE filing.")

# ---------------- Tab 4: data ----------------
with tab4:
    st.dataframe(data.tail(500), width="stretch")
    st.download_button("Download full processed data (CSV)", data.to_csv(index=False).encode(), "processed_data.csv")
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

# ---------------- KPIs ----------------
c1, c2, c3, c4 = st.columns(4)
c1.metric("Stocks analysed", len(summary))
c2.metric("Most liquid", summary.index[0], f"Score {summary['Liquidity Score'].iloc[0]:.0f}")
c3.metric("Least liquid", summary.index[-1], f"Score {summary['Liquidity Score'].iloc[-1]:.0f}")
c4.metric("Median ADTV", f"Rs {summary['ADTV (Rs cr)'].median():,.1f} cr")

theme.ticker_tape(summary)

tab1, tabL, tab2, tab3, tabS, tab4 = st.tabs(
    ["🏆 Ranking", "💧 Liquidity Info", "🔍 Stock deep-dive", "⚖️ Compare", "🎯 Alpha Screener", "🗂️ Data"])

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

# ---------------- Tab 4: data ----------------
with tab4:
    st.dataframe(data.tail(500), width="stretch")
    st.download_button("Download full processed data (CSV)", data.to_csv(index=False).encode(), "processed_data.csv")
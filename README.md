# NSE Equity Liquidity & Alpha Screener Dashboard

Python · Pandas · Plotly · Streamlit

## Run (Windows)
Double-click `run.bat` (first run installs packages), or in a terminal:
```
python -m venv venv
venv\Scripts\python.exe -m pip install -r requirements.txt
venv\Scripts\python.exe -m streamlit run app.py
```

## Tabs
- Ranking - liquidity score, charts, filterable metrics table (all NSE-listed stocks supported)
- Liquidity Info - metric definitions, bucket counts, per-stock order-size / exit-time check
- Stock deep-dive - candlestick + rolling ADTV, spread, Amihud
- Compare - multi-stock rolling metrics + correlation
- Alpha Screener - Screener.in-style fundamental and price screen
- Top 5 Picks - combined ranking using alpha criteria, liquidity and 63-day momentum
- Advanced Charts - candlestick, line/area, moving averages, volume and RSI
- Stock News - Yahoo Finance headlines with 15-minute refresh option
- Quote strip - latest available price and loaded-history 52-week low/high
- Data - processed data export

## Data sources
Sample (offline, synthetic) · Yahoo Finance (live NSE) · CSV upload

## Files
app.py (UI) · data_loader.py (data) · liquidity.py (metrics) · screener.py (alpha screen)


## New recommendation logic
The Top 5 Picks panel is generated after running the Alpha Screener. The combined score is 45% liquidity score, 40% alpha-screen criteria passed, and 15% 63-trading-day price momentum. Stocks passing all screen criteria are preferred; if none pass, the app labels the results as partial matches. This is a research ranking, not investment advice.

## Live-data notes
- Current quotes and headlines are best-effort Yahoo Finance data and may be delayed or unavailable.
- The 52-week range is calculated from the loaded daily history, so select at least one year of history for a meaningful range.
- Sample mode is synthetic and must not be used to make trading decisions.
- For exchange-grade real-time quotes and official corporate announcements, integrate a licensed broker/data provider and NSE/BSE disclosures.

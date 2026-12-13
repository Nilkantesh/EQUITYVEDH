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
- Alpha Screener - Screener.in-style 16-criteria screen with live price refresh and liquidity columns
- Data - processed data export

## Data sources
Sample (offline, synthetic) · Yahoo Finance (live NSE) · CSV upload

## Files
app.py (UI) · data_loader.py (data) · liquidity.py (metrics) · screener.py (alpha screen)

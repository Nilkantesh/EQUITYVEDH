"""Visual theme: animated header, gradient cards, ticker tape, animated section icons.
Pure CSS / inline SVG - no extra packages, works offline.
Optional: Lottie animations via lottie() (pip install streamlit-lottie)."""
import html

import streamlit as st

CSS = """
<style>
:root{--c1:#6366f1;--c2:#06b6d4;--c3:#10b981;}
@keyframes gradientShift{0%{background-position:0% 50%}100%{background-position:300% 50%}}
@keyframes fadeUp{from{opacity:0;transform:translateY(14px)}to{opacity:1;transform:translateY(0)}}
@keyframes floaty{0%,100%{transform:translateY(0) rotate(-6deg)}50%{transform:translateY(-6px) rotate(6deg)}}
@keyframes pulse{0%{box-shadow:0 0 0 0 rgba(34,197,94,.7)}70%{box-shadow:0 0 0 12px rgba(34,197,94,0)}100%{box-shadow:0 0 0 0 rgba(34,197,94,0)}}
@keyframes marquee{0%{transform:translateX(0)}100%{transform:translateX(-100%)}}
@keyframes barGrow{from{transform:scaleY(.5)}to{transform:scaleY(1)}}
@keyframes draw{to{stroke-dashoffset:0}}

.stApp{background-image:radial-gradient(900px 480px at 8% -8%,rgba(99,102,241,.20),transparent 60%),radial-gradient(800px 420px at 100% 0%,rgba(16,185,129,.16),transparent 60%);}
footer{visibility:hidden;}
[data-testid="stAppDeployButton"],.stDeployButton{display:none;}

/* hero header */
.hero{display:flex;align-items:center;gap:18px;padding:6px 0 4px;animation:fadeUp .7s ease both;flex-wrap:wrap}
.hero svg{width:64px;height:64px;filter:drop-shadow(0 4px 14px rgba(99,102,241,.5))}
.hero h1{margin:0;padding:0;font-size:2.7rem;font-weight:800;letter-spacing:.5px;line-height:1.1;
  background:linear-gradient(90deg,#6366f1,#06b6d4,#10b981,#6366f1);background-size:300% 100%;
  -webkit-background-clip:text;background-clip:text;color:transparent;-webkit-text-fill-color:transparent;
  animation:gradientShift 8s linear infinite}
.hero p{margin:2px 0 0;opacity:.75;font-size:1rem}
.bar{transform-origin:center bottom;transform-box:fill-box;animation:barGrow 1.8s ease-in-out infinite alternate}
.b2{animation-delay:.2s}.b3{animation-delay:.4s}.b4{animation-delay:.6s}
.trend{stroke-dasharray:80;stroke-dashoffset:80;animation:draw 2.4s ease-in-out infinite alternate}

/* live badge */
.badge{margin-left:auto;display:inline-flex;align-items:center;gap:8px;padding:6px 14px;border-radius:999px;
  border:1px solid rgba(128,128,128,.3);background:rgba(128,128,128,.10);font-weight:600;font-size:.85rem}
.dot{width:10px;height:10px;border-radius:50%;background:#22c55e;animation:pulse 1.6s infinite}
.dot.off{background:#ef4444;animation:none}

/* animated section titles */
.sec{display:flex;align-items:center;gap:12px;margin:6px 0 12px;animation:fadeUp .6s ease both}
.sec h2{margin:0;padding:0;font-size:1.7rem}
.ico{display:inline-block;font-size:1.9rem;animation:floaty 2.6s ease-in-out infinite}

/* ticker tape */
.ticker-wrap{overflow:hidden;border-radius:12px;border:1px solid rgba(128,128,128,.2);background:rgba(128,128,128,.07);padding:9px 0;margin:12px 0 8px}
.ticker{display:inline-block;white-space:nowrap;padding-left:100%;animation:marquee 50s linear infinite}
.ticker-wrap:hover .ticker{animation-play-state:paused}
.tk{display:inline-block;margin:0 24px;font-weight:700;font-size:.92rem}
.tk .s{opacity:.75;font-weight:500;margin-left:6px}
.up{color:#22c55e}.mid{color:#f59e0b}.low{color:#ef4444}

/* cards */
[data-testid="stMetric"]{background:rgba(128,128,128,.08);border:1px solid rgba(128,128,128,.22);border-radius:16px;
  padding:14px 18px;backdrop-filter:blur(6px);animation:fadeUp .6s ease both;transition:transform .2s ease,box-shadow .2s ease,border-color .2s ease}
[data-testid="stMetric"]:hover{transform:translateY(-4px);box-shadow:0 10px 26px rgba(99,102,241,.25);border-color:rgba(99,102,241,.55)}
[data-testid="stDataFrame"]{border-radius:14px;overflow:hidden;border:1px solid rgba(128,128,128,.22)}
[data-testid="stExpander"]{border-radius:14px;border:1px solid rgba(128,128,128,.22)}
[data-testid="stSidebar"]{border-right:1px solid rgba(128,128,128,.2);background-image:linear-gradient(180deg,rgba(99,102,241,.12),transparent 45%)}

/* tabs */
button[data-baseweb="tab"]{border-radius:10px 10px 0 0;padding:10px 16px;transition:all .2s ease}
button[data-baseweb="tab"]:hover{background:rgba(99,102,241,.14);transform:translateY(-2px)}
button[data-baseweb="tab"][aria-selected="true"]{background:linear-gradient(180deg,rgba(99,102,241,.20),transparent)}

/* primary buttons */
button[kind="primary"],[data-testid="stBaseButton-primary"]{background-image:linear-gradient(90deg,#6366f1,#06b6d4);border:none;border-radius:12px;
  font-weight:700;color:#fff;transition:transform .15s ease,box-shadow .15s ease}
button[kind="primary"]:hover,[data-testid="stBaseButton-primary"]:hover{transform:translateY(-2px);box-shadow:0 8px 20px rgba(99,102,241,.45)}

@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
</style>
"""

LOGO = (
    '<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg">'
    '<defs><linearGradient id="lg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#6366f1"/>'
    '<stop offset="1" stop-color="#10b981"/></linearGradient></defs>'
    '<rect x="2" y="2" width="60" height="60" rx="15" fill="url(#lg)" opacity=".18"/>'
    '<rect class="bar b1" x="11" y="34" width="8" height="18" rx="2" fill="url(#lg)"/>'
    '<rect class="bar b2" x="23" y="25" width="8" height="27" rx="2" fill="url(#lg)"/>'
    '<rect class="bar b3" x="35" y="30" width="8" height="22" rx="2" fill="url(#lg)"/>'
    '<rect class="bar b4" x="47" y="15" width="8" height="37" rx="2" fill="url(#lg)"/>'
    '<polyline class="trend" points="10,40 24,28 36,34 53,12" fill="none" stroke="url(#lg)" stroke-width="3" '
    'stroke-linecap="round" stroke-linejoin="round"/></svg>'
)


def _html(s: str):
    st.markdown(" ".join(line.strip() for line in s.splitlines()), unsafe_allow_html=True)


def apply_theme():
    _html(CSS)


def live_badge(status: str) -> str:
    on = status == "OPEN"
    return (f'<span class="badge"><span class="dot{"" if on else " off"}"></span>'
            f'NSE MARKET {status}</span>')


def header(name: str, tagline: str, status: str = "CLOSED"):
    _html(f'<div class="hero">{LOGO}<div><h1>{html.escape(name)}</h1><p>{html.escape(tagline)}</p></div>'
          f'{live_badge(status)}</div>')


def section(icon: str, title: str):
    """Heading with an animated (floating) emoji icon."""
    _html(f'<div class="sec"><span class="ico">{icon}</span><h2>{html.escape(title)}</h2></div>')


def ticker_tape(summary, n: int = 15):
    """Scrolling tape of the most liquid stocks (hover to pause)."""
    cls = {"High": "up", "Medium": "mid", "Low": "low"}
    items = "".join(
        f'<span class="tk"><span class="{cls.get(str(r["Bucket"]), "mid")}">●</span> {html.escape(str(t))}'
        f'<span class="s">score {r["Liquidity Score"]:.0f} · Rs {r["ADTV (Rs cr)"]:,.0f} cr/day</span></span>'
        for t, r in summary.head(n).iterrows())
    _html(f'<div class="ticker-wrap"><div class="ticker">{items}</div></div>')


def lottie(url: str, height: int = 140, key=None):
    """Optional Lottie animation. Needs: pip install streamlit-lottie. Silently skipped if unavailable."""
    try:
        import requests
        from streamlit_lottie import st_lottie
        st_lottie(requests.get(url, timeout=10).json(), height=height, key=key)
    except Exception:
        pass
import hmac
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import yfinance as yf

st.set_page_config(page_title="Snowman Shark Trendline Test", page_icon="⛄", layout="wide")
st.title("⛄🦈 Ascending / Descending Trendline Test")
st.caption("Separate test app — does not change the live Snowman Shark screener.")

# Reuse the same OWNER_PASSWORD value in Streamlit Secrets.
OWNER_PASSWORD = str(st.secrets.get("OWNER_PASSWORD", ""))
if "trendline_owner_ok" not in st.session_state:
    st.session_state["trendline_owner_ok"] = False

if not OWNER_PASSWORD:
    st.error("OWNER_PASSWORD is not set in this app's Streamlit Secrets.")
    st.stop()

if not st.session_state["trendline_owner_ok"]:
    entered = st.text_input("Owner password", type="password")
    if st.button("Unlock trendline test"):
        if hmac.compare_digest(entered, OWNER_PASSWORD):
            st.session_state["trendline_owner_ok"] = True
            st.rerun()
        else:
            st.error("Incorrect password.")
    st.stop()

with st.sidebar:
    st.subheader("Chart settings")
    ticker = st.text_input("Ticker", value="SPY").strip().upper()
    timeframe = st.selectbox("Timeframe", ["1HR", "2HR", "Daily"])
    bars = st.slider("Bars to display", 60, 250, 120)
    pivot_window = st.slider("Swing confirmation bars", 2, 8, 4)

@st.cache_data(ttl=240, show_spinner=False)
def load_prices(symbol: str, tf: str) -> pd.DataFrame:
    if tf == "Daily":
        df = yf.download(symbol, period="1y", interval="1d", auto_adjust=False, progress=False)
    else:
        df = yf.download(symbol, period="60d", interval="1h", auto_adjust=False, progress=False)
    if df is None or df.empty:
        return pd.DataFrame()
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    required = ["Open", "High", "Low", "Close", "Volume"]
    if not all(c in df.columns for c in required):
        return pd.DataFrame()
    df = df[required].dropna(subset=["Open", "High", "Low", "Close"]).copy()
    if tf == "2HR":
        df = df.resample("2h", label="left", closed="left").agg({
            "Open": "first", "High": "max", "Low": "min",
            "Close": "last", "Volume": "sum"
        }).dropna(subset=["Open", "High", "Low", "Close"])
    return df

def find_pivots(series: pd.Series, window: int, is_high: bool):
    values = series.to_numpy(dtype=float)
    points = []
    # Symmetric window means a pivot is only marked after it is confirmed.
    for i in range(window, len(values) - window):
        segment = values[i-window:i+window+1]
        value = values[i]
        if is_high and value == np.nanmax(segment) and np.count_nonzero(segment == value) == 1:
            points.append(i)
        elif not is_high and value == np.nanmin(segment) and np.count_nonzero(segment == value) == 1:
            points.append(i)
    return points

def line_y(x1, y1, x2, y2, x):
    if x2 == x1:
        return y2
    return y1 + (y2-y1) * ((x-x1)/(x2-x1))

df = load_prices(ticker, timeframe)
if df.empty:
    st.warning(f"No price data returned for {ticker}. Check the symbol and try again.")
    st.stop()

df = df.tail(bars).copy()
if len(df) < pivot_window * 2 + 10:
    st.warning("Not enough bars to identify confirmed swing points.")
    st.stop()

highs = find_pivots(df["High"], pivot_window, True)
lows = find_pivots(df["Low"], pivot_window, False)
x = np.arange(len(df))
last_x = len(df) - 1

fig = go.Figure(data=[go.Candlestick(
    x=df.index, open=df["Open"], high=df["High"], low=df["Low"], close=df["Close"],
    name=ticker
)])

def add_trendline(points, series, color, label):
    if len(points) < 2:
        return None
    a, b = points[-2], points[-1]
    ya, yb = float(series.iloc[a]), float(series.iloc[b])
    projected = line_y(a, ya, b, yb, last_x)
    fig.add_trace(go.Scatter(
        x=[df.index[a], df.index[b], df.index[last_x]],
        y=[ya, yb, projected],
        mode="lines+markers",
        line=dict(color=color, width=2, dash="solid"),
        marker=dict(size=6),
        name=label
    ))
    return projected, (yb - ya) / max(1, b - a)

resistance = add_trendline(highs, df["High"], "#e74c3c", "Swing-high resistance")
support = add_trendline(lows, df["Low"], "#2ecc71", "Swing-low support")

close_now = float(df["Close"].iloc[-1])
status = "No confirmed trendline pattern yet"
if support and resistance:
    support_slope = support[1]
    resistance_slope = resistance[1]
    if support_slope > 0 and resistance_slope > 0:
        status = "Ascending structure"
    elif support_slope < 0 and resistance_slope < 0:
        status = "Descending structure"
    else:
        status = "Mixed / converging structure"

    if close_now > resistance[0]:
        status += " — possible breakout"
    elif close_now < support[0]:
        status += " — possible breakdown"
elif support:
    status = "Support line only — waiting for confirmed swing highs"
elif resistance:
    status = "Resistance line only — waiting for confirmed swing lows"

if highs:
    fig.add_trace(go.Scatter(
        x=df.index[highs], y=df["High"].iloc[highs],
        mode="markers", marker=dict(color="#f1c40f", size=7, symbol="triangle-down"),
        name="Confirmed swing highs"
    ))
if lows:
    fig.add_trace(go.Scatter(
        x=df.index[lows], y=df["Low"].iloc[lows],
        mode="markers", marker=dict(color="#f1c40f", size=7, symbol="triangle-up"),
        name="Confirmed swing lows"
    ))

fig.update_layout(
    title=f"{ticker} — {timeframe} trendline analysis",
    xaxis_title="Date / time", yaxis_title="Price",
    height=700, xaxis_rangeslider_visible=False,
    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0)
)
st.metric("Pattern read", status)
st.plotly_chart(fig, use_container_width=True)
st.caption(
    "Prototype note: swing points are confirmed only after the selected number of bars on both sides. "
    "Trendlines are based on the latest two confirmed swing highs/lows; this is a visual analysis aid, "
    "not a trade signal."
)

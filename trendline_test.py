import hmac
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import yfinance as yf

st.set_page_config(page_title="Snowman Shark Trendline Test", page_icon="⛄", layout="wide")
st.title("⛄🦈 Ascending / Descending Trendline Scanner — Private Test")
st.caption("Separate owner-only test app. Your live Snowman Shark screener is not changed.")

OWNER_PASSWORD = str(st.secrets.get("OWNER_PASSWORD", ""))
if "trendline_owner_ok" not in st.session_state:
    st.session_state["trendline_owner_ok"] = False
if not OWNER_PASSWORD:
    st.error("OWNER_PASSWORD is missing from this app's Streamlit Secrets.")
    st.stop()
if not st.session_state["trendline_owner_ok"]:
    entered = st.text_input("Owner password", type="password")
    if st.button("Unlock trendline scanner"):
        if hmac.compare_digest(entered, OWNER_PASSWORD):
            st.session_state["trendline_owner_ok"] = True
            st.rerun()
        else:
            st.error("Incorrect password.")
    st.stop()

with st.sidebar:
    st.subheader("Scanner settings")
    ticker = st.text_input("Ticker", value="SPY").strip().upper()
    timeframe = st.selectbox("Timeframe", ["1HR", "2HR", "Daily"])
    bars = st.slider("Bars to display", 60, 250, 120)
    pivot_window = st.slider("Swing confirmation bars", 2, 8, 4)

@st.cache_data(ttl=240, show_spinner=False)
def load_prices(symbol: str, tf: str) -> pd.DataFrame:
    if tf == "Daily":
        raw = yf.download(symbol, period="1y", interval="1d", auto_adjust=False, progress=False)
    else:
        raw = yf.download(symbol, period="60d", interval="1h", auto_adjust=False, progress=False)
    if raw is None or raw.empty:
        return pd.DataFrame()
    if isinstance(raw.columns, pd.MultiIndex):
        raw.columns = raw.columns.get_level_values(0)
    needed = ["Open", "High", "Low", "Close", "Volume"]
    if not all(col in raw.columns for col in needed):
        return pd.DataFrame()
    raw = raw[needed].dropna(subset=["Open", "High", "Low", "Close"]).copy()
    if tf == "2HR":
        raw = raw.resample("2h", label="left", closed="left").agg({
            "Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"
        }).dropna(subset=["Open", "High", "Low", "Close"])
    return raw

def pivots(series: pd.Series, window: int, want_high: bool):
    vals = series.to_numpy(dtype=float)
    found = []
    for i in range(window, len(vals) - window):
        block = vals[i-window:i+window+1]
        if want_high and vals[i] == np.nanmax(block) and np.count_nonzero(block == vals[i]) == 1:
            found.append(i)
        if not want_high and vals[i] == np.nanmin(block) and np.count_nonzero(block == vals[i]) == 1:
            found.append(i)
    return found

def projected_line(points, series, last_index):
    if len(points) < 2:
        return None
    i1, i2 = points[-2], points[-1]
    y1, y2 = float(series.iloc[i1]), float(series.iloc[i2])
    slope = (y2-y1) / (i2-i1)
    return {"value": y2 + slope * (last_index-i2), "slope": slope,
            "x1": i1, "x2": i2, "y1": y1, "y2": y2}

with st.spinner(f"Loading {ticker or 'ticker'} price data..."):
    df = load_prices(ticker, timeframe)
if df.empty:
    st.error(f"No Yahoo Finance data was returned for {ticker}. Check the ticker symbol.")
    st.stop()

df = df.tail(bars).copy()
if len(df) < pivot_window * 2 + 10:
    st.warning("Not enough bars to calculate confirmed swing points. Choose a smaller confirmation window.")
    st.stop()

hi_points = pivots(df["High"], pivot_window, True)
lo_points = pivots(df["Low"], pivot_window, False)
last = len(df)-1
last_close = float(df["Close"].iloc[-1])
res = projected_line(hi_points, df["High"], last)
sup = projected_line(lo_points, df["Low"], last)

# Determine structure and whether price has closed beyond the projected trendline.
if sup and res:
    if sup["slope"] > 0 and res["slope"] > 0:
        trend = "🟢 ASCENDING STRUCTURE"
    elif sup["slope"] < 0 and res["slope"] < 0:
        trend = "🔴 DESCENDING STRUCTURE"
    else:
        trend = "🟡 MIXED / CONVERGING STRUCTURE"
else:
    trend = "🟡 WAITING — NEED TWO CONFIRMED SWING POINTS ON EACH SIDE"

signal = "🟡 NO CONFIRMED BREAKOUT OR BREAKDOWN"
if res and last_close > res["value"]:
    signal = "🟢 BULLISH BREAKOUT — CLOSE ABOVE PROJECTED RESISTANCE"
elif sup and last_close < sup["value"]:
    signal = "🔴 BEARISH BREAKDOWN — CLOSE BELOW PROJECTED SUPPORT"

st.subheader(f"{ticker} · {timeframe} Signal Panel")
st.info("Signals use the latest completed bar in the downloaded data. A trendline break is a technical condition, not a guaranteed trade entry.")
st.markdown(f"### {trend}")
st.markdown(f"### {signal}")
c1, c2, c3, c4 = st.columns(4)
c1.metric("Latest close", f"${last_close:,.2f}")
c2.metric("Projected resistance", f"${res['value']:,.2f}" if res else "Not available")
c3.metric("Projected support", f"${sup['value']:,.2f}" if sup else "Not available")
if signal.startswith("🟢") and res:
    entry_ref = res["value"]
    stop_ref = sup["value"] if sup else float(df["Low"].iloc[-1])
elif signal.startswith("🔴") and sup:
    entry_ref = sup["value"]
    stop_ref = res["value"] if res else float(df["High"].iloc[-1])
else:
    entry_ref = last_close
    stop_ref = sup["value"] if sup else float(df["Low"].iloc[-1])
c4.metric("Reference entry", f"${entry_ref:,.2f}")
st.caption(f"Reference stop level: ${stop_ref:,.2f} · For planning only; wait for your own confirmation and risk rules.")

fig = go.Figure(data=[go.Candlestick(
    x=df.index, open=df["Open"], high=df["High"], low=df["Low"], close=df["Close"], name=ticker
)])
for line, color, name in [(res, "#e74c3c", "Swing-high resistance"), (sup, "#2ecc71", "Swing-low support")]:
    if line:
        xx = [line["x1"], line["x2"], last]
        yy = [line["y1"], line["y2"], line["value"]]
        fig.add_trace(go.Scatter(x=[df.index[i] for i in xx], y=yy, mode="lines+markers",
            line=dict(color=color, width=2), marker=dict(size=6), name=name))
if hi_points:
    fig.add_trace(go.Scatter(x=df.index[hi_points], y=df["High"].iloc[hi_points], mode="markers",
        marker=dict(color="#f1c40f", size=8, symbol="triangle-down"), name="Confirmed swing highs"))
if lo_points:
    fig.add_trace(go.Scatter(x=df.index[lo_points], y=df["Low"].iloc[lo_points], mode="markers",
        marker=dict(color="#f1c40f", size=8, symbol="triangle-up"), name="Confirmed swing lows"))
fig.update_layout(title=f"{ticker} — {timeframe} trendline chart", xaxis_title="Date / time",
    yaxis_title="Price", height=680, xaxis_rangeslider_visible=False,
    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0))
st.plotly_chart(fig, use_container_width=True)

with st.expander("How to read these signals"):
    st.write("**Ascending:** the latest two confirmed swing lows and highs are both rising.")
    st.write("**Descending:** the latest two confirmed swing lows and highs are both falling.")
    st.write("**Bullish breakout:** latest close is above the projected swing-high resistance line.")
    st.write("**Bearish breakdown:** latest close is below the projected swing-low support line.")
    st.write("**Reference entry/stop:** informational levels derived from the trendlines, not personalized trade instructions.")
st.caption("Prototype only. Swing points are confirmed after the selected number of bars on both sides. Validate signals before considering any trade.")

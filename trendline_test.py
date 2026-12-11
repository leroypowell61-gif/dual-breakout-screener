import hmac
import time

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import yfinance as yf

st.set_page_config(
    page_title="Snowman Shark Trendline Scanner",
    page_icon="⛄",
    layout="wide",
)
st.title("⛄🦈 Ascending / Descending Trendline Scanner")
st.caption(
    "Private owner-only test app. This is separate from your live Snowman Shark screener."
)

# Reuse the OWNER_PASSWORD secret already used by the main app.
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

# Exact DEFAULT_STOCKS list copied from the current main app.py,
# plus the three symbols requested: SPY, QQQ, and ^SPX.
DEFAULT_STOCKS = (
    "NVDA,AMD,TSLA,AAPL,MSFT,AMZN,META,GOOGL,AVGO,MU,"
    "MRVL,ALAB,LLY,TER,LRCX,ASML,APP,GS,UNH,COST,"
    "SPOT,DELL,TSM,AMAT,MDB,QCOM,ARM,INTC,SMCI,ORCL,"
    "CRM,NFLX,PLTR,JPM,COIN,XOM,CRWD,CAT,BA,SNOW,"
    "RDDT,GOOG,BRK-B,WMT,HD,LOW,TGT,MCD,SBUX,NKE,"
    "DIS,UBER,LYFT,ABNB,BKNG,SHOP,NOW,PANW,ZS,NET,"
    "DDOG,SNPS,CDNS,KLAC,AMKR,ON,TXN,ADI,NXPI,HON,"
    "GE,RTX,LMT,NOC,DE,CMI,F,GM,BAC,WFC,"
    "C,MS,BLK,V,MA,PYPL,HOOD,SCHW,PFE,MRK,"
    "ABBV,JNJ,^SPX,ISRG,AMGN,CVX,COP,SLB,TSCO,TMO"
)
STOCKS = list(dict.fromkeys(
    [s.strip().upper() for s in DEFAULT_STOCKS.split(",") if s.strip()]
    + ["SPY", "QQQ", "^SPX"]
))

with st.sidebar:
    st.subheader("Scanner settings")
    timeframe = st.selectbox("Timeframe", ["1HR", "2HR", "Daily"])
    pivot_window = st.slider("Swing confirmation bars", 2, 8, 4)
    chart_bars = st.slider("Chart bars to display", 60, 250, 120)
    st.caption(f"Automatic universe: {len(STOCKS)} symbols")

st.write(
    f"Scanning **{len(STOCKS)} symbols** from your main screener list, "
    "plus **SPY, QQQ, and ^SPX**."
)


def empty_ohlcv():
    return pd.DataFrame(columns=["Open", "High", "Low", "Close", "Volume"])


def extract_symbol_frame(raw, symbol):
    """Extract one ticker from yfinance's single- or multi-ticker result."""
    if raw is None or raw.empty:
        return empty_ohlcv()

    frame = None
    if isinstance(raw.columns, pd.MultiIndex):
        # yfinance may put ticker at either level depending on version/options.
        for level in range(raw.columns.nlevels):
            try:
                if symbol in raw.columns.get_level_values(level):
                    frame = raw.xs(symbol, axis=1, level=level, drop_level=True)
                    break
            except (KeyError, ValueError):
                pass
    else:
        frame = raw.copy()

    if frame is None or frame.empty:
        return empty_ohlcv()

    # If extraction left another MultiIndex, flatten it safely.
    if isinstance(frame.columns, pd.MultiIndex):
        frame.columns = frame.columns.get_level_values(0)

    needed = ["Open", "High", "Low", "Close", "Volume"]
    if not all(col in frame.columns for col in needed):
        return empty_ohlcv()

    frame = frame[needed].copy()
    for col in needed:
        frame[col] = pd.to_numeric(frame[col], errors="coerce")
    frame = frame.dropna(subset=["Open", "High", "Low", "Close"])
    return frame.sort_index()


@st.cache_data(ttl=300, show_spinner=False)
def download_all_prices(symbols, tf):
    """Download in small batches to reduce the chance of Yahoo rejecting a huge request."""
    period, interval = ("1y", "1d") if tf == "Daily" else ("60d", "1h")
    output = {}
    batch_size = 10

    for start in range(0, len(symbols), batch_size):
        batch = list(symbols[start:start + batch_size])
        try:
            raw = yf.download(
                tickers=batch,
                period=period,
                interval=interval,
                auto_adjust=False,
                progress=False,
                group_by="ticker",
                threads=False,
            )
        except Exception:
            raw = pd.DataFrame()

        if len(batch) == 1 and raw is not None and not raw.empty:
            output[batch[0]] = extract_symbol_frame(raw, batch[0])
        else:
            for symbol in batch:
                output[symbol] = extract_symbol_frame(raw, symbol)

        # Small pause between batches helps avoid hammering Yahoo Finance.
        if start + batch_size < len(symbols):
            time.sleep(0.15)

    return output


def apply_timeframe(frame, tf):
    if frame.empty or tf != "2HR":
        return frame
    return frame.resample("2h", label="left", closed="left").agg({
        "Open": "first",
        "High": "max",
        "Low": "min",
        "Close": "last",
        "Volume": "sum",
    }).dropna(subset=["Open", "High", "Low", "Close"])


def find_pivots(series, window, want_high):
    values = series.to_numpy(dtype=float)
    points = []
    for i in range(window, len(values) - window):
        section = values[i - window:i + window + 1]
        if want_high:
            if values[i] == np.nanmax(section) and np.count_nonzero(section == values[i]) == 1:
                points.append(i)
        else:
            if values[i] == np.nanmin(section) and np.count_nonzero(section == values[i]) == 1:
                points.append(i)
    return points


def projected_line(points, series, last_index):
    if len(points) < 2:
        return None
    a, b = points[-2], points[-1]
    ya, yb = float(series.iloc[a]), float(series.iloc[b])
    slope = (yb - ya) / max(1, b - a)
    return {
        "value": yb + slope * (last_index - b),
        "slope": slope,
        "a": a,
        "b": b,
        "ya": ya,
        "yb": yb,
    }


def analyze_frame(frame, window):
    if frame.empty or len(frame) < window * 2 + 12:
        return None

    high_points = find_pivots(frame["High"], window, True)
    low_points = find_pivots(frame["Low"], window, False)
    last_index = len(frame) - 1
    resistance = projected_line(high_points, frame["High"], last_index)
    support = projected_line(low_points, frame["Low"], last_index)
    close = float(frame["Close"].iloc[-1])

    if resistance and support:
        if resistance["slope"] > 0 and support["slope"] > 0:
            structure = "🟢 ASCENDING"
        elif resistance["slope"] < 0 and support["slope"] < 0:
            structure = "🔴 DESCENDING"
        else:
            structure = "🟡 MIXED / CONVERGING"
    else:
        structure = "⚪ WAITING FOR SWING POINTS"

    if resistance and close > resistance["value"]:
        signal = "🟢 BULLISH BREAKOUT"
    elif support and close < support["value"]:
        signal = "🔴 BEARISH BREAKDOWN"
    else:
        signal = "🟡 NO CONFIRMED BREAK"

    return {
        "structure": structure,
        "signal": signal,
        "price": close,
        "resistance": resistance,
        "support": support,
        "high_points": high_points,
        "low_points": low_points,
    }


if st.button("🔄 Scan all symbols again"):
    download_all_prices.clear()
    st.rerun()

with st.spinner(f"Downloading and scanning {len(STOCKS)} symbols..."):
    price_data = download_all_prices(tuple(STOCKS), timeframe)

scan_rows = []
unavailable = []
for symbol in STOCKS:
    frame = apply_timeframe(price_data.get(symbol, empty_ohlcv()), timeframe)
    result = analyze_frame(frame, pivot_window)
    if result is None:
        unavailable.append(symbol)
        continue
    scan_rows.append({
        "Ticker": symbol,
        "Structure": result["structure"],
        "Trendline Signal": result["signal"],
        "Price": round(result["price"], 2),
    })

if not scan_rows:
    st.error(
        "Yahoo Finance did not return enough usable data for this scan. "
        "Wait a minute and press Scan all symbols again."
    )
    st.stop()

scan_table = pd.DataFrame(scan_rows)
priority = {
    "🔴 BEARISH BREAKDOWN": 0,
    "🟢 BULLISH BREAKOUT": 1,
    "🔴 DESCENDING": 2,
    "🟢 ASCENDING": 3,
    "🟡 MIXED / CONVERGING": 4,
    "⚪ WAITING FOR SWING POINTS": 5,
}
scan_table["_priority"] = scan_table["Trendline Signal"].map({
    "🔴 BEARISH BREAKDOWN": 0,
    "🟢 BULLISH BREAKOUT": 1,
}).fillna(scan_table["Structure"].map(priority)).fillna(6)
scan_table = scan_table.sort_values(
    ["_priority", "Ticker"]
).drop(columns=["_priority"])

st.subheader(f"Scan results · {timeframe}")
st.dataframe(scan_table, use_container_width=True, hide_index=True)
st.caption(
    f"Symbols with usable data: {len(scan_rows)} of {len(STOCKS)} · "
    f"No usable data: {len(unavailable)}"
)

if unavailable:
    with st.expander(f"Symbols with no usable data ({len(unavailable)})"):
        st.write(", ".join(unavailable))

available_symbols = [row["Ticker"] for row in scan_rows]
default_ticker = "SPY" if "SPY" in available_symbols else available_symbols[0]
selected_ticker = st.selectbox(
    "Choose a scanned ticker to open its chart",
    available_symbols,
    index=available_symbols.index(default_ticker),
)

selected_frame = apply_timeframe(
    price_data.get(selected_ticker, empty_ohlcv()), timeframe
).tail(chart_bars).copy()
chart_result = analyze_frame(selected_frame, pivot_window)

if chart_result is None:
    st.warning(f"Not enough chart history for {selected_ticker}.")
    st.stop()

st.subheader(f"{selected_ticker} · {timeframe} trendline chart")
st.markdown(
    f"### {chart_result['structure']}  ·  {chart_result['signal']}"
)

col1, col2, col3 = st.columns(3)
col1.metric("Latest close", f"${chart_result['price']:,.2f}")
resistance = chart_result["resistance"]
support = chart_result["support"]
col2.metric(
    "Projected resistance",
    f"${resistance['value']:,.2f}" if resistance else "Not available",
)
col3.metric(
    "Projected support",
    f"${support['value']:,.2f}" if support else "Not available",
)

fig = go.Figure(data=[go.Candlestick(
    x=selected_frame.index,
    open=selected_frame["Open"],
    high=selected_frame["High"],
    low=selected_frame["Low"],
    close=selected_frame["Close"],
    name=selected_ticker,
    increasing_line_width=2,
    decreasing_line_width=2,
)])

for line, color, label in [
    (resistance, "#e74c3c", "Swing-high resistance"),
    (support, "#2ecc71", "Swing-low support"),
]:
    if line:
        x_values = [
            selected_frame.index[line["a"]],
            selected_frame.index[line["b"]],
            selected_frame.index[-1],
        ]
        y_values = [line["ya"], line["yb"], line["value"]]
        fig.add_trace(go.Scatter(
            x=x_values,
            y=y_values,
            mode="lines+markers",
            line=dict(color=color, width=3),
            marker=dict(size=7),
            name=label,
        ))

if chart_result["high_points"]:
    points = chart_result["high_points"]
    fig.add_trace(go.Scatter(
        x=selected_frame.index[points],
        y=selected_frame["High"].iloc[points],
        mode="markers",
        marker=dict(color="#f1c40f", size=9, symbol="triangle-down"),
        name="Confirmed swing highs",
    ))

if chart_result["low_points"]:
    points = chart_result["low_points"]
    fig.add_trace(go.Scatter(
        x=selected_frame.index[points],
        y=selected_frame["Low"].iloc[points],
        mode="markers",
        marker=dict(color="#f1c40f", size=9, symbol="triangle-up"),
        name="Confirmed swing lows",
    ))

fig.update_layout(
    title=f"{selected_ticker} — {timeframe} trendline chart",
    xaxis_title="Date / time",
    yaxis_title="Price",
    height=720,
    xaxis_rangeslider_visible=False,
    xaxis=dict(type="date", showgrid=True),
    yaxis=dict(autorange=True, fixedrange=False, showgrid=True),
    margin=dict(l=10, r=10, t=70, b=20),
    legend=dict(
        orientation="h",
        yanchor="bottom",
        y=1.02,
        xanchor="left",
        x=0,
    ),
)
st.plotly_chart(
    fig,
    use_container_width=True,
    config={"scrollZoom": True, "displaylogo": False},
)

with st.expander("How to read the scanner"):
    st.write(
        "**Ascending:** the latest confirmed swing highs and lows are both rising."
    )
    st.write(
        "**Descending:** the latest confirmed swing highs and lows are both falling."
    )
    st.write(
        "**Bullish breakout:** the latest close is above projected swing-high resistance."
    )
    st.write(
        "**Bearish breakdown:** the latest close is below projected swing-low support."
    )
    st.write(
        "Swing points are confirmed only after the selected number of bars on both "
        "sides. These are technical conditions, not guaranteed trade entries."
    )

st.caption(
    "Private prototype only. Your main screener, its membership gate, alerts, "
    "existing signal colors, and private 8 scanner have not been edited."
)

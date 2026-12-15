import hmac
import time
from zoneinfo import ZoneInfo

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
    "Private owner-only test app. Separate from your live Snowman Shark screener."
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
    "ABBV,JNJ,ISRG,AMGN,CVX,COP,SLB,TSCO,TMO"
)
STOCKS = list(dict.fromkeys(
    [s.strip().upper() for s in DEFAULT_STOCKS.split(",") if s.strip()]
    + ["SPY", "QQQ", "^SPX"]
))

with st.sidebar:
    st.subheader("Scanner settings")
    scan_timeframe = st.selectbox("Scanner table timeframe", ["1HR", "2HR", "Daily"])
    pivot_window = st.slider("Swing confirmation bars", 2, 8, 4)
    chart_bars = st.slider("Chart bars to display (each chart)", 40, 160, 70)
    st.caption(f"Automatic universe: {len(STOCKS)} symbols")
    st.caption("Use fewer bars on a phone for easier candle reading.")

st.write(
    f"Scanning **{len(STOCKS)} symbols** from your main screener list, "
    "plus SPY, QQQ, and ^SPX."
)
st.info(
    "Choose one ticker below to view its 1HR, 2HR, and Daily charts together. "
    "The scanner table timeframe remains independently selectable."
)


def empty_ohlcv():
    return pd.DataFrame(columns=["Open", "High", "Low", "Close", "Volume"])


def extract_symbol_frame(raw, symbol):
    """Extract one ticker from yfinance's single- or multi-ticker result."""
    if raw is None or raw.empty:
        return empty_ohlcv()

    frame = None
    if isinstance(raw.columns, pd.MultiIndex):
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


def session_date(index_value):
    """Convert an index value to its US market-session date."""
    ts = pd.Timestamp(index_value)
    if ts.tzinfo is not None:
        ts = ts.tz_convert(ZoneInfo("America/New_York"))
    return ts.date()


def reconcile_daily_with_hourly(daily, hourly):
    """
    Yahoo's daily candle can occasionally lag or disagree with its hourly feed.
    Rebuild matching daily-session OHLCV from the hourly bars so the latest
    Daily close agrees with the latest completed hourly session data.
    """
    if daily.empty or hourly.empty:
        return daily

    result = daily.copy()
    hourly_by_date = {}
    for date_key, group in hourly.groupby(
        [session_date(idx) for idx in hourly.index]
    ):
        group = group.sort_index()
        hourly_by_date[date_key] = {
            "Open": float(group["Open"].iloc[0]),
            "High": float(group["High"].max()),
            "Low": float(group["Low"].min()),
            "Close": float(group["Close"].iloc[-1]),
            "Volume": float(group["Volume"].sum()),
        }

    for idx in result.index:
        values = hourly_by_date.get(session_date(idx))
        if values:
            for col, value in values.items():
                result.loc[idx, col] = value

    return result.sort_index()


@st.cache_data(ttl=120, show_spinner=False)
def download_price_sets(symbols):
    """
    Download hourly and daily prices in small batches.
    Daily bars are reconciled against same-session hourly OHLCV where available.
    """
    hourly_output = {}
    daily_output = {}
    batch_size = 10

    for start in range(0, len(symbols), batch_size):
        batch = list(symbols[start:start + batch_size])

        try:
            raw_hourly = yf.download(
                tickers=batch,
                period="60d",
                interval="1h",
                auto_adjust=False,
                repair=True,
                prepost=False,
                progress=False,
                group_by="ticker",
                threads=False,
            )
        except Exception:
            raw_hourly = pd.DataFrame()

        for symbol in batch:
            hourly_output[symbol] = extract_symbol_frame(raw_hourly, symbol)

        try:
            raw_daily = yf.download(
                tickers=batch,
                period="1y",
                interval="1d",
                auto_adjust=False,
                repair=True,
                prepost=False,
                progress=False,
                group_by="ticker",
                threads=False,
            )
        except Exception:
            raw_daily = pd.DataFrame()

        for symbol in batch:
            daily_output[symbol] = extract_symbol_frame(raw_daily, symbol)
            daily_output[symbol] = reconcile_daily_with_hourly(
                daily_output[symbol], hourly_output[symbol]
            )

        if start + batch_size < len(symbols):
            time.sleep(0.2)

    return hourly_output, daily_output


def apply_timeframe(frame, timeframe):
    if frame.empty or timeframe != "2HR":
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
        if not np.isfinite(section).all():
            continue

        if want_high:
            if values[i] == np.max(section) and np.count_nonzero(section == values[i]) == 1:
                points.append(i)
        else:
            if values[i] == np.min(section) and np.count_nonzero(section == values[i]) == 1:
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


def build_timeframe_frame(symbol, timeframe, hourly_data, daily_data):
    if timeframe == "Daily":
        return daily_data.get(symbol, empty_ohlcv()).copy()

    hourly = hourly_data.get(symbol, empty_ohlcv()).copy()
    return apply_timeframe(hourly, timeframe)


def render_chart(symbol, timeframe, frame, window, bars):
    chart_frame = frame.tail(bars).copy()
    result = analyze_frame(chart_frame, window)

    st.markdown(f"### {timeframe} CHART")
    if result is None:
        st.warning(f"Not enough usable {timeframe} history for {symbol}.")
        return

    st.markdown(f"**{result['structure']}**  ·  **{result['signal']}**")
    st.caption(
        f"Last candle: {pd.Timestamp(chart_frame.index[-1]).strftime('%b %d, %Y %I:%M %p')}"
    )

    resistance = result["resistance"]
    support = result["support"]

    metric1, metric2, metric3 = st.columns(3)
    metric1.metric("Latest close", f"${result['price']:,.2f}")
    metric2.metric(
        "Projected resistance",
        f"${resistance['value']:,.2f}" if resistance else "Not available",
    )
    metric3.metric(
        "Projected support",
        f"${support['value']:,.2f}" if support else "Not available",
    )

    fig = go.Figure(data=[go.Candlestick(
        x=chart_frame.index,
        open=chart_frame["Open"],
        high=chart_frame["High"],
        low=chart_frame["Low"],
        close=chart_frame["Close"],
        name=f"{symbol} {timeframe}",
        increasing_line=dict(color="#16a34a", width=2),
        decreasing_line=dict(color="#dc2626", width=2),
        whiskerwidth=0.8,
    )])

    for line, color, label in [
        (resistance, "#ef4444", "Resistance"),
        (support, "#16a34a", "Support"),
    ]:
        if line:
            x_values = [
                chart_frame.index[line["a"]],
                chart_frame.index[line["b"]],
                chart_frame.index[-1],
            ]
            y_values = [line["ya"], line["yb"], line["value"]]
            fig.add_trace(go.Scatter(
                x=x_values,
                y=y_values,
                mode="lines+markers",
                line=dict(color=color, width=4),
                marker=dict(size=8),
                name=label,
            ))

    if result["high_points"]:
        points = result["high_points"]
        fig.add_trace(go.Scatter(
            x=chart_frame.index[points],
            y=chart_frame["High"].iloc[points],
            mode="markers",
            marker=dict(color="#eab308", size=9, symbol="triangle-down"),
            name="Swing highs",
        ))

    if result["low_points"]:
        points = result["low_points"]
        fig.add_trace(go.Scatter(
            x=chart_frame.index[points],
            y=chart_frame["Low"].iloc[points],
            mode="markers",
            marker=dict(color="#eab308", size=9, symbol="triangle-up"),
            name="Swing lows",
        ))

    if result["signal"] == "🟢 BULLISH BREAKOUT" and resistance:
        fig.add_annotation(
            x=chart_frame.index[-1], y=result["price"],
            text="BULLISH BREAKOUT",
            showarrow=True, arrowhead=2, ax=-55, ay=-45,
            bgcolor="#166534", font=dict(color="white", size=12),
        )
    elif result["signal"] == "🔴 BEARISH BREAKDOWN" and support:
        fig.add_annotation(
            x=chart_frame.index[-1], y=result["price"],
            text="BEARISH BREAKDOWN",
            showarrow=True, arrowhead=2, ax=-55, ay=45,
            bgcolor="#991b1b", font=dict(color="white", size=12),
        )

    fig.update_layout(
        title=dict(text=f"{symbol} — {timeframe}", x=0.02),
        yaxis_title="Price",
        height=620,
        xaxis_rangeslider_visible=False,
        xaxis=dict(type="date", showgrid=True, fixedrange=False),
        yaxis=dict(autorange=True, fixedrange=False, showgrid=True),
        margin=dict(l=8, r=8, t=55, b=25),
        showlegend=False,
        dragmode="pan",
    )
    fig.update_xaxes(showspikes=True, spikemode="across", spikesnap="cursor")
    fig.update_yaxes(tickformat="$.2f")

    st.plotly_chart(
        fig,
        use_container_width=True,
        config={
            "scrollZoom": True,
            "displaylogo": False,
            "responsive": True,
            "modeBarButtonsToRemove": ["lasso2d", "select2d"],
        },
    )
    st.caption("Green line = projected support · Red line = projected resistance · Yellow markers = confirmed swing points")


if st.button("🔄 Scan all symbols again"):
    download_price_sets.clear()
    st.rerun()

with st.spinner(f"Downloading hourly and daily prices for {len(STOCKS)} symbols..."):
    hourly_data, daily_data = download_price_sets(tuple(STOCKS))

scan_rows = []
unavailable = []

for symbol in STOCKS:
    frame = build_timeframe_frame(symbol, scan_timeframe, hourly_data, daily_data)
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
scan_table = scan_table.sort_values(["_priority", "Ticker"]).drop(columns=["_priority"])

st.subheader(f"Scanner results · {scan_timeframe}")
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
    "Choose a ticker — all three charts will update together",
    available_symbols,
    index=available_symbols.index(default_ticker),
)

st.divider()
st.header(f"📊 {selected_ticker} — ALL THREE TIMEFRAMES")

for timeframe in ["1HR", "2HR", "Daily"]:
    frame = build_timeframe_frame(selected_ticker, timeframe, hourly_data, daily_data)
    render_chart(selected_ticker, timeframe, frame, pivot_window, chart_bars)
    st.divider()

with st.expander("How to read the scanner"):
    st.write("**Ascending:** the latest confirmed swing highs and swing lows are both rising.")
    st.write("**Descending:** the latest confirmed swing highs and swing lows are both falling.")
    st.write("**Bullish breakout:** the latest close is above projected swing-high resistance.")
    st.write("**Bearish breakdown:** the latest close is below projected swing-low support.")
    st.write(
        "Swing points are confirmed only after the selected number of bars on both "
        "sides. These are technical conditions, not guaranteed trade entries."
    )
    st.write(
        "**Timeframes:** 1HR uses hourly candles; 2HR combines hourly candles; "
        "Daily uses daily candles, with same-session hourly OHLCV used to correct "
        "a mismatched daily candle when hourly data is available."
    )

st.caption(
    "Private prototype only. Your main screener, membership gate, alerts, "
    "existing signal colors, and private 8 scanner have not been edited."
)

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
    "Private owner-only test app. Separate from your live Snowman Shark screener."
)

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
    chart_bars = st.slider("Chart bars to display (each chart)", 40, 250, 70)
    st.caption(f"Automatic universe: {len(STOCKS)} symbols")

st.write(
    f"Scanning **{len(STOCKS)} symbols** from your main screener list, "
    "plus SPY, QQQ, and ^SPX."
)
st.info(
    "Choose one ticker below to view its 1HR, 2HR, and Daily charts together. "
    "The scanner table timeframe remains independently selectable in the sidebar."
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


@st.cache_data(ttl=300, show_spinner=False)
def download_price_sets(symbols):
    """Download hourly and daily data in small batches."""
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
                repair=False,
                progress=False,
                group_by="ticker",
                threads=False,
            )
        except Exception:
            raw_hourly = pd.DataFrame()

        for symbol in batch:
            hourly_output[symbol] = extract_symbol_frame(raw_hourly, symbol)

        # Fetch Daily bars one symbol at a time. Yahoo can return inconsistent
        # multi-ticker daily columns/rows; individual requests avoid assigning
        # another ticker's close or a malformed daily series to this symbol.
        for symbol in batch:
            try:
                raw_daily = yf.download(
                    tickers=symbol,
                    period="1y",
                    interval="1d",
                    auto_adjust=False,
                    repair=False,
                    progress=False,
                    threads=False,
                )
                daily_frame = extract_symbol_frame(raw_daily, symbol)
                if not daily_frame.empty:
                    daily_frame = daily_frame.loc[~daily_frame.index.duplicated(keep="last")]
                    daily_frame = daily_frame.sort_index()
                daily_output[symbol] = daily_frame
            except Exception:
                daily_output[symbol] = empty_ohlcv()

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
            if (
                values[i] == np.max(section)
                and np.count_nonzero(section == values[i]) == 1
            ):
                points.append(i)
        else:
            if (
                values[i] == np.min(section)
                and np.count_nonzero(section == values[i]) == 1
            ):
                points.append(i)

    return points


def projected_line(points, series, close_series, last_index, is_resistance):
    """
    Return the newest valid projected trendline.

    Resistance must remain above the latest close; support must remain below
    it. A line is rejected if any later candle close has already broken it.
    """
    if len(points) < 2:
        return None

    latest_close = float(close_series.iloc[last_index])

    # Try the newest swing-point pairs first, then progressively older pairs.
    for b_position in range(len(points) - 1, 0, -1):
        b = points[b_position]
        yb = float(series.iloc[b])

        for a_position in range(b_position - 1, -1, -1):
            a = points[a_position]
            ya = float(series.iloc[a])

            if b <= a:
                continue

            slope = (yb - ya) / (b - a)

            def line_at(index):
                return yb + slope * (index - b)

            projected_value = line_at(last_index)

            # Do not label a line below price as resistance or above price
            # as support. This directly prevents the stale-line problem.
            if is_resistance and projected_value <= latest_close:
                continue
            if not is_resistance and projected_value >= latest_close:
                continue

            # Reject the candidate if a later candle already closed through it.
            broken = False
            for i in range(b + 1, last_index + 1):
                candle_close = float(close_series.iloc[i])
                projected_at_i = line_at(i)

                if is_resistance and candle_close > projected_at_i * 1.001:
                    broken = True
                    break
                if not is_resistance and candle_close < projected_at_i * 0.999:
                    broken = True
                    break

            if broken:
                continue

            return {
                "value": projected_value,
                "slope": slope,
                "a": a,
                "b": b,
                "ya": ya,
                "yb": yb,
            }

    return None


def analyze_frame(frame, window):
    """Analyze projected trendlines and classify close/volume-based setups."""
    if frame.empty or len(frame) < window * 2 + 22:
        return None

    high_points = find_pivots(frame["High"], window, True)
    low_points = find_pivots(frame["Low"], window, False)
    last_index = len(frame) - 1

    resistance = projected_line(
        high_points, frame["High"], frame["Close"], last_index,
        is_resistance=True,
    )
    support = projected_line(
        low_points, frame["Low"], frame["Close"], last_index,
        is_resistance=False,
    )

    close = float(frame["Close"].iloc[-1])
    previous_close = float(frame["Close"].iloc[-2])
    latest_high = float(frame["High"].iloc[-1])
    latest_low = float(frame["Low"].iloc[-1])

    if resistance and support:
        if resistance["slope"] > 0 and support["slope"] > 0:
            structure = "🟢 ASCENDING"
        elif resistance["slope"] < 0 and support["slope"] < 0:
            structure = "🔴 DESCENDING"
        else:
            structure = "🟡 MIXED / CONVERGING"
    else:
        structure = "⚪ WAITING FOR VALID TRENDLINES"

    previous_resistance = None
    previous_support = None
    if resistance:
        previous_resistance = (
            resistance["yb"]
            + resistance["slope"] * ((last_index - 1) - resistance["b"])
        )
    if support:
        previous_support = (
            support["yb"]
            + support["slope"] * ((last_index - 1) - support["b"])
        )

    previous_close_series = frame["Close"].shift(1)
    true_range = pd.concat(
        [
            frame["High"] - frame["Low"],
            (frame["High"] - previous_close_series).abs(),
            (frame["Low"] - previous_close_series).abs(),
        ],
        axis=1,
    ).max(axis=1)
    atr = float(true_range.rolling(14).mean().iloc[-1])
    if not np.isfinite(atr) or atr <= 0:
        atr = 0.0

    volume = pd.to_numeric(frame["Volume"], errors="coerce").fillna(0)
    prior_volume = volume.iloc[-21:-1]
    average_volume = float(prior_volume.mean()) if len(prior_volume) else 0.0
    latest_volume = float(volume.iloc[-1])
    volume_ratio = latest_volume / average_volume if average_volume > 0 else 0.0
    volume_confirmed = volume_ratio >= 1.2

    signal = "⚪ WAIT — NO SETUP"
    setup_detail = "No confirmed close beyond a valid projected trendline."

    bullish_cross = bool(
        resistance and previous_resistance is not None
        and previous_close <= previous_resistance
        and close > resistance["value"]
    )
    bearish_cross = bool(
        support and previous_support is not None
        and previous_close >= previous_support
        and close < support["value"]
    )

    bullish_retest = bool(
        resistance and previous_resistance is not None
        and previous_close > previous_resistance
        and latest_low <= resistance["value"] * 1.003
        and close > resistance["value"]
    )
    bearish_retest = bool(
        support and previous_support is not None
        and previous_close < previous_support
        and latest_high >= support["value"] * 0.997
        and close < support["value"]
    )

    if bullish_cross:
        if volume_confirmed:
            signal = "🟢 CONFIRMED BULLISH BREAKOUT"
            setup_detail = (
                "Latest candle closed above resistance with volume at least "
                "1.2× its prior 20-bar average."
            )
        else:
            signal = "🟡 BULLISH BREAK — VOLUME NOT CONFIRMED"
            setup_detail = (
                "Close crossed above resistance, but volume confirmation is "
                "missing. Wait; do not treat as confirmed."
            )
    elif bearish_cross:
        if volume_confirmed:
            signal = "🔴 CONFIRMED BEARISH BREAKDOWN"
            setup_detail = (
                "Latest candle closed below support with volume at least "
                "1.2× its prior 20-bar average."
            )
        else:
            signal = "🟡 BEARISH BREAK — VOLUME NOT CONFIRMED"
            setup_detail = (
                "Close crossed below support, but volume confirmation is "
                "missing. Wait; do not treat as confirmed."
            )
    elif bullish_retest:
        if structure.startswith("🔴 DESCENDING"):
            signal = "🟢 BULLISH RETEST — POSSIBLE TREND REVERSAL"
            setup_detail = (
                "Price retested resistance from above and held, while the "
                "broader swing structure is still descending. This may be an "
                "early bullish trend change; wait for follow-through."
            )
        else:
            signal = "🟢 BULLISH RETEST HOLD"
            setup_detail = "Price retested resistance from above and closed back above it."
    elif bearish_retest:
        if structure.startswith("🟢 ASCENDING"):
            signal = "🔴 BEARISH RETEST — POSSIBLE TREND REVERSAL"
            setup_detail = (
                "Price retested support from below and failed, while the "
                "broader swing structure is still ascending. This may be an "
                "early bearish trend change; wait for follow-through."
            )
        else:
            signal = "🔴 BEARISH RETEST REJECTION"
            setup_detail = "Price retested support from below and closed back below it."
    else:
        distances = []
        if resistance and resistance["value"] > 0:
            distances.append((
                abs(close - resistance["value"]) / resistance["value"],
                "resistance",
            ))
        if support and support["value"] > 0:
            distances.append((
                abs(close - support["value"]) / support["value"],
                "support",
            ))

        if distances:
            distance, nearest = min(distances)
            if distance <= 0.005:
                signal = "🟠 APPROACHING " + nearest.upper()
                setup_detail = (
                    f"Price is within 0.5% of projected {nearest}. "
                    "Wait for a candle close through the line."
                )

    direction = "bullish" if "BULLISH" in signal else (
        "bearish" if "BEARISH" in signal else None
    )
    entry_reference = None
    stop = target1 = target2 = None
    breakout_breakdown_level = None
    retest_level = None

    if direction == "bullish":
        breakout_breakdown_level = float(resistance["value"]) if resistance else None
        retest_level = breakout_breakdown_level
    elif direction == "bearish":
        breakout_breakdown_level = float(support["value"]) if support else None
        retest_level = breakout_breakdown_level

    if direction == "bullish" and atr > 0:
        entry_reference = close
        stop = entry_reference - atr
        target1 = entry_reference + atr
        target2 = entry_reference + (2 * atr)
    elif direction == "bearish" and atr > 0:
        entry_reference = close
        stop = entry_reference + atr
        target1 = entry_reference - atr
        target2 = entry_reference - (2 * atr)

    return {
        "structure": structure,
        "signal": signal,
        "setup_detail": setup_detail,
        "price": close,
        "atr": atr,
        "direction": direction,
        "entry_reference": entry_reference,
        "breakout_breakdown_level": breakout_breakdown_level,
        "retest_level": retest_level,
        "stop": stop,
        "target1": target1,
        "target2": target2,
        "resistance": resistance,
        "support": support,
        "high_points": high_points,
        "low_points": low_points,
        "volume_ratio": volume_ratio,
        "volume_confirmed": volume_confirmed,
    }


def build_timeframe_frame(symbol, timeframe, hourly_data, daily_data):
    if timeframe == "Daily":
        return daily_data.get(symbol, empty_ohlcv()).copy()

    hourly = hourly_data.get(symbol, empty_ohlcv()).copy()
    return apply_timeframe(hourly, timeframe)


def render_chart(symbol, timeframe, frame, window, bars):
    chart_frame = frame.tail(bars).copy()
    result = analyze_frame(chart_frame, window)

    st.markdown(f"### {symbol} · {timeframe} CHART")
    if result is None:
        st.warning(f"Not enough usable {timeframe} history for {symbol}.")
        return

    st.markdown(f"**{result['structure']}**  ·  **{result['signal']}**")
    st.caption(result["setup_detail"])

    resistance = result["resistance"]
    support = result["support"]

    metric1, metric2, metric3, metric4 = st.columns(4)
    metric1.metric("Latest close", f"${result['price']:,.2f}")
    metric2.metric(
        "Projected resistance",
        f"${resistance['value']:,.2f}" if resistance else "Not available",
    )
    metric3.metric(
        "Projected support",
        f"${support['value']:,.2f}" if support else "Not available",
    )
    metric4.metric("Volume vs. 20-bar avg.", f"{result['volume_ratio']:.2f}×")

    st.markdown("#### 🎯 Trade planning levels")
    if result["entry_reference"] is not None:
        plan_cols = st.columns(5)
        plan_cols[0].metric("Entry · signal close", f"${result['entry_reference']:,.2f}")
        plan_cols[1].metric("Stop reference", f"${result['stop']:,.2f}")
        plan_cols[2].metric("Target 1 · 1R", f"${result['target1']:,.2f}")
        plan_cols[3].metric("Target 2 · 2R", f"${result['target2']:,.2f}")
        plan_cols[4].metric("ATR (14)", f"${result['atr']:,.2f}")
        if result["breakout_breakdown_level"] is not None:
            st.caption(
                f"Breakout / Breakdown Level: "
                f"${result['breakout_breakdown_level']:,.2f} "
                "(bullish = resistance to cross; bearish = support to cross)."
            )
        if result["retest_level"] is not None:
            st.caption(f"Retest Level to watch: ${result['retest_level']:,.2f}")
        st.caption(
            "Matches the main screener's calculation: entry is the latest "
            "signal-candle close, stop is 1 ATR, Target 1 is 1 ATR, and "
            "Target 2 is 2 ATR. The direction-aware breakout/breakdown and "
            "retest levels are shown separately. These are planning levels, "
            "not guaranteed fills or price forecasts."
        )
    else:
        st.info("No directional entry plan yet. Wait for a clearer bullish or bearish setup.")

    x_positions = np.arange(len(chart_frame))
    date_labels = [
        pd.Timestamp(value).strftime("%b %d<br>%I:%M %p")
        if timeframe != "Daily"
        else pd.Timestamp(value).strftime("%b %d")
        for value in chart_frame.index
    ]
    custom_dates = np.array(date_labels, dtype=object)

    tick_count = min(6, len(chart_frame))
    tick_positions = np.unique(
        np.linspace(0, len(chart_frame) - 1, tick_count, dtype=int)
    )
    tick_text = [date_labels[position] for position in tick_positions]

    fig = go.Figure(data=[go.Candlestick(
        x=x_positions,
        open=chart_frame["Open"],
        high=chart_frame["High"],
        low=chart_frame["Low"],
        close=chart_frame["Close"],
        customdata=custom_dates,
        name=f"{symbol} {timeframe}",
        increasing_line_color="#20c878",
        decreasing_line_color="#ff6268",
        increasing_line_width=2,
        decreasing_line_width=2,
        whiskerwidth=0.8,
        hovertemplate=(
            "%{customdata}<br>"
            "Open: %{open:.2f}<br>"
            "High: %{high:.2f}<br>"
            "Low: %{low:.2f}<br>"
            "Close: %{close:.2f}<extra></extra>"
        ),
    )])

    for line, color, label in [
        (resistance, "#e74c3c", "Resistance"),
        (support, "#2ecc71", "Support"),
    ]:
        if line:
            x_values = [line["a"], line["b"], len(chart_frame) - 1]
            y_values = [line["ya"], line["yb"], line["value"]]
            fig.add_trace(go.Scatter(
                x=x_values,
                y=y_values,
                mode="lines+markers",
                line=dict(color=color, width=3),
                marker=dict(size=7),
                name=label,
                hovertemplate=f"{label}: $%{{y:,.2f}}<extra></extra>",
            ))

    if result["high_points"]:
        points = result["high_points"]
        fig.add_trace(go.Scatter(
            x=points,
            y=chart_frame["High"].iloc[points],
            mode="markers",
            marker=dict(color="#f1c40f", size=9, symbol="triangle-down"),
            name="Swing highs",
            hovertemplate="Swing high: $%{y:,.2f}<extra></extra>",
        ))

    if result["low_points"]:
        points = result["low_points"]
        fig.add_trace(go.Scatter(
            x=points,
            y=chart_frame["Low"].iloc[points],
            mode="markers",
            marker=dict(color="#f1c40f", size=9, symbol="triangle-up"),
            name="Swing lows",
            hovertemplate="Swing low: $%{y:,.2f}<extra></extra>",
        ))

    if resistance:
        fig.add_annotation(
            x=len(chart_frame) - 1,
            y=resistance["value"],
            text=f"Resistance ${resistance['value']:,.2f}",
            showarrow=True,
            arrowhead=2,
            ax=-55,
            ay=-25,
            font=dict(size=11, color="#e74c3c"),
            bgcolor="rgba(255,255,255,0.85)",
        )
    if support:
        fig.add_annotation(
            x=len(chart_frame) - 1,
            y=support["value"],
            text=f"Support ${support['value']:,.2f}",
            showarrow=True,
            arrowhead=2,
            ax=-55,
            ay=25,
            font=dict(size=11, color="#2ecc71"),
            bgcolor="rgba(255,255,255,0.85)",
        )

    fig.update_layout(
        title=None,
        height=560,
        autosize=True,
        xaxis_title=None,
        yaxis_title="Price",
        xaxis_rangeslider_visible=False,
        xaxis=dict(
            type="linear",
            tickmode="array",
            tickvals=tick_positions,
            ticktext=tick_text,
            showgrid=False,
            automargin=True,
            range=[-1, len(chart_frame)],
        ),
        yaxis=dict(
            autorange=True,
            fixedrange=False,
            showgrid=True,
            automargin=True,
        ),
        margin=dict(l=12, r=12, t=20, b=105),
        legend=dict(
            orientation="h",
            yanchor="top",
            y=-0.24,
            xanchor="center",
            x=0.5,
            bgcolor="rgba(0,0,0,0)",
            font=dict(size=10),
        ),
        hovermode="x unified",
    )

    st.plotly_chart(
        fig,
        width="stretch",
        config={
            "scrollZoom": True,
            "displaylogo": False,
            "responsive": True,
        },
    )


if st.button("🔄 Scan all symbols again"):
    download_price_sets.clear()
    st.rerun()

with st.spinner(
    f"Downloading hourly and daily prices for {len(STOCKS)} symbols..."
):
    hourly_data, daily_data = download_price_sets(tuple(STOCKS))

scan_rows = []
unavailable = []

for symbol in STOCKS:
    frame = build_timeframe_frame(
        symbol, scan_timeframe, hourly_data, daily_data
    ).tail(chart_bars)
    result = analyze_frame(frame, pivot_window)

    if result is None:
        unavailable.append(symbol)
        continue

    scan_rows.append({
        "Ticker": symbol,
        "Structure": result["structure"],
        "Entry Setup": result["signal"],
        "Price": round(result["price"], 2),
        "Entry (Signal Close)": round(result["entry_reference"], 2) if result["entry_reference"] is not None else None,
        "Breakout / Breakdown Level": round(result["breakout_breakdown_level"], 2) if result["breakout_breakdown_level"] is not None else None,
        "Retest Level": round(result["retest_level"], 2) if result["retest_level"] is not None else None,
        "Stop (1 ATR)": round(result["stop"], 2) if result["stop"] is not None else None,
        "Target 1": round(result["target1"], 2) if result["target1"] is not None else None,
        "Target 2": round(result["target2"], 2) if result["target2"] is not None else None,
        "ATR (14)": round(result["atr"], 2) if result["atr"] else None,
        "Resistance": round(result["resistance"]["value"], 2) if result["resistance"] else None,
        "Support": round(result["support"]["value"], 2) if result["support"] else None,
        "Volume / Avg.": round(result["volume_ratio"], 2),
    })

if not scan_rows:
    st.error(
        "Yahoo Finance did not return enough usable data for this scan. "
        "Yahoo may be temporarily rate-limiting requests. Wait a minute "
        "and press Scan all symbols again."
    )
    st.stop()

scan_table = pd.DataFrame(scan_rows)

priority = {
    "🟢 CONFIRMED BULLISH BREAKOUT": 0,
    "🔴 CONFIRMED BEARISH BREAKDOWN": 1,
    "🟢 BULLISH RETEST HOLD": 2,
    "🔴 BEARISH RETEST REJECTION": 3,
    "🟢 BULLISH RETEST — POSSIBLE TREND REVERSAL": 4,
    "🔴 BEARISH RETEST — POSSIBLE TREND REVERSAL": 5,
    "🟡 BULLISH BREAK — VOLUME NOT CONFIRMED": 6,
    "🟡 BEARISH BREAK — VOLUME NOT CONFIRMED": 7,
    "🟠 APPROACHING RESISTANCE": 8,
    "🟠 APPROACHING SUPPORT": 9,
    "🟡 ABOVE RESISTANCE — WAIT FOR RETEST": 10,
    "🟡 BELOW SUPPORT — WAIT FOR RETEST": 11,
    "⚪ WAIT — NO SETUP": 12,
}
scan_table["_priority"] = scan_table["Entry Setup"].map(priority).fillna(11)
scan_table = scan_table.sort_values(["_priority", "Ticker"]).drop(columns=["_priority"])

st.subheader(f"Scanner results · {scan_timeframe}")
st.caption(
    "Trade levels use the main screener's method: entry at signal-candle "
    "close, stop 1 ATR away, Target 1 at 1 ATR, Target 2 at 2 ATR. "
    "Breakout / Breakdown Level is resistance for bullish setups or support "
    "for bearish setups; Retest Level is shown separately. Each selected "
    "timeframe calculates its own ATR and price. Estimates only; volume "
    "confirmation uses the prior 20 bars."
)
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
    frame = build_timeframe_frame(
        selected_ticker, timeframe, hourly_data, daily_data
    )
    render_chart(
        selected_ticker,
        timeframe,
        frame,
        pivot_window,
        chart_bars,
    )
    st.divider()

with st.expander("How to read the scanner"):
    st.write(
        "**Confirmed breakout/breakdown:** the latest candle closes across "
        "the projected line AND volume is at least 1.2× the previous "
        "20-bar average."
    )
    st.write(
        "**Volume not confirmed:** price closed across the line, but volume "
        "did not meet the threshold. Wait for more evidence."
    )
    st.write(
        "**Approaching:** price is within 0.5% of support or resistance. "
        "This is a watch condition, not an entry."
    )
    st.write(
        "**Retest hold/rejection:** price revisits the broken line and closes "
        "back on the breakout side."
    )
    st.write(
        "**Possible trend reversal:** a bullish retest while swing structure "
        "is still descending, or a bearish retest while swing structure is "
        "still ascending. Wait for follow-through."
    )
    st.write(
        "**Above/below — wait for retest:** price was already beyond the "
        "line; it is not a fresh breakout signal."
    )
    st.write(
        "**Entry/stop/targets:** entry is the latest signal-candle close; "
        "stop is 1 ATR from entry; Target 1 is 1 ATR and Target 2 is 2 ATR. "
        "The direction-aware Breakout / Breakdown Level and Retest Level "
        "are displayed separately. These are planning references, not "
        "price predictions or guaranteed fills."
    )
    st.write(
        "Signals use the latest downloaded candle. Confirm that candle has "
        "finished before acting; intraday data can include an unfinished "
        "candle. Volume and trendlines are filters, not guarantees."
    )
    st.write(
        "Swing points are confirmed only after the selected number of bars "
        "on both sides, so pivots are intentionally delayed."
    )
    st.write(
        "**Timeframes:** 1HR uses hourly candles; 2HR is built by combining "
        "hourly candles; Daily uses daily candles. Each chart calculates its "
        "own trendlines."
    )
    st.write(
        "**Trendline validity:** resistance is only displayed above the "
        "latest close and support only below it. A candidate line is discarded "
        "if a later candle close has already broken through it."
    )

st.caption(
    "Private prototype only. Your main screener, membership gate, alerts, "
    "existing signal colors, and private 8 scanner have not been edited."
)

# -------------------- Trendline scanner (VIP section) --------------------
def pivot_indices(values, window=3, high=True):
    found = []
    for i in range(window, len(values) - window):
        segment = values[i-window:i+window+1]
        if values[i] == (max(segment) if high else min(segment)):
            found.append(i)
    return found


def fit_line(points, values, end_index):
    if len(points) < 2:
        return None

    p1, p2 = points[-2], points[-1]
    if p2 <= p1:
        return None

    slope = (values[p2] - values[p1]) / (p2 - p1)
    end_value = values[p2] + slope * (end_index - p2)

    return {
        "x1": p1,
        "x2": end_index,
        "y1": values[p1],
        "y2": end_value,
        "slope": slope
    }


def trendline_analysis(frame):
    if frame is None or len(frame) < 35:
        return None

    chart = frame.tail(100).copy()

    highs = chart.High.astype(float).to_numpy()
    lows = chart.Low.astype(float).to_numpy()

    hi_pts = pivot_indices(highs, 3, True)
    lo_pts = pivot_indices(lows, 3, False)

    resistance = fit_line(hi_pts, highs, len(chart) - 1)
    support = fit_line(lo_pts, lows, len(chart) - 1)

    close = float(chart.Close.iloc[-1])

    res_value = resistance["y2"] if resistance else np.nan
    sup_value = support["y2"] if support else np.nan

    structure = "⚪ RANGE / NOT ENOUGH PIVOTS"

    if support and resistance:
        if support["slope"] > 0 and resistance["slope"] > 0:
            structure = "🟢 ASCENDING STRUCTURE"
        elif support["slope"] < 0 and resistance["slope"] < 0:
            structure = "🔴 DESCENDING STRUCTURE"

    signal = "⚪ WAIT — NO SETUP"

    if pd.notna(res_value) and close > res_value:
        signal = "🟢 BREAKOUT ABOVE RESISTANCE"
    elif pd.notna(sup_value) and close < sup_value:
        signal = "🔴 BREAKDOWN BELOW SUPPORT"
    elif pd.notna(res_value) and abs(close-res_value)/max(abs(res_value), 0.01) < 0.005:
        signal = "🟡 APPROACHING RESISTANCE"
    elif pd.notna(sup_value) and abs(close-sup_value)/max(abs(sup_value), 0.01) < 0.005:
        signal = "🟡 APPROACHING SUPPORT"

    return {
        "chart": chart,
        "resistance": resistance,
        "support": support,
        "close": close,
        "res_value": res_value,
        "sup_value": sup_value,
        "structure": structure,
        "signal": signal
    }


st.divider()
st.header("📈 Ascending / Descending Trendline Scanner")
st.caption(
    "VIP trendline scanner. Chart and breakout/breakdown watchlist "
    "are calculated independently for the selected timeframe."
)

trend_ticker = st.selectbox(
    "Trendline chart ticker",
    stocks,
    index=stocks.index("SPY") if "SPY" in stocks else 0,
    key="trend_ticker"
)

trend_tf = st.selectbox(
    "Trendline timeframe",
    ["1HR", "2HR", "Daily"],
    key="trend_tf"
)


def get_trend_frame(ticker, timeframe):
    if timeframe == "Daily":
        return get_data(ticker, "1d", "6mo")

    hourly_data = get_data(ticker, "1h", "3mo")

    if timeframe == "2HR":
        return build_2hr(hourly_data)

    return hourly_data


# Selected ticker chart
trend_frame = get_trend_frame(trend_ticker, trend_tf)
trend_result = trendline_analysis(trend_frame)

if trend_result:
    chart = trend_result["chart"]
    resistance = trend_result["resistance"]
    support = trend_result["support"]

    st.markdown(
        f"**{trend_ticker} · {trend_tf}** — "
        f"{trend_result['structure']} · "
        f"**{trend_result['signal']}**"
    )

    st.metric("Latest Close", f"${trend_result['close']:,.2f}")

    fig = go.Figure()

    fig.add_trace(go.Scatter(
        x=chart.index,
        y=chart.Close,
        mode="lines",
        name="Close"
    ))

    if resistance:
        fig.add_trace(go.Scatter(
            x=[
                chart.index[resistance["x1"]],
                chart.index[-1]
            ],
            y=[
                resistance["y1"],
                resistance["y2"]
            ],
            mode="lines",
            name="Resistance / Breakout Level"
        ))

    if support:
        fig.add_trace(go.Scatter(
            x=[
                chart.index[support["x1"]],
                chart.index[-1]
            ],
            y=[
                support["y1"],
                support["y2"]
            ],
            mode="lines",
            name="Support / Breakdown Level"
        ))

    fig.update_layout(
        height=470,
        xaxis_title="Date",
        yaxis_title="Price",
        xaxis_rangeslider_visible=False
    )

    st.plotly_chart(fig, width="stretch")

    st.caption(
        "Trendlines are projected from swing pivots. "
        "A breakout or breakdown is provisional until candle-close confirmation."
    )

else:
    st.info("Not enough data to calculate the selected chart's trendlines.")


# All-ticker breakout / breakdown table
st.subheader("📋 Trendline Breakout / Breakdown Watchlist")
st.caption(
    f"All loaded tickers · {trend_tf} · "
    "Projected breakout and breakdown levels"
)

trend_rows = []

with st.spinner("Checking trendlines across your watchlist..."):
    for ticker in stocks:
        frame = get_trend_frame(ticker, trend_tf)
        result = trendline_analysis(frame)

        if result is None:
            continue

        trend_rows.append({
            "Ticker": ticker,
            "Timeframe": trend_tf,
            "Signal": result["signal"],
            "Breakout Level": (
                round(float(result["res_value"]), 2)
                if pd.notna(result["res_value"]) else None
            ),
            "Breakdown Level": (
                round(float(result["sup_value"]), 2)
                if pd.notna(result["sup_value"]) else None
            ),
            "Current Price": round(result["close"], 2),
            "Structure": result["structure"]
        })


if trend_rows:
    trend_table = pd.DataFrame(trend_rows)

    signal_order = {
        "🟢 BREAKOUT ABOVE RESISTANCE": 0,
        "🔴 BREAKDOWN BELOW SUPPORT": 1,
        "🟡 APPROACHING RESISTANCE": 2,
        "🟡 APPROACHING SUPPORT": 3,
        "⚪ WAIT — NO SETUP": 4
    }

    trend_table["_order"] = (
        trend_table["Signal"].map(signal_order).fillna(5)
    )

    trend_table = (
        trend_table
        .sort_values(["_order", "Ticker"])
        .drop(columns="_order")
    )

    st.dataframe(
        trend_table,
        width="stretch",
        hide_index=True
    )

else:
    st.info(
        "No tickers currently have enough data "
        "to calculate trendline levels."
    )


if st.button("🧪 Send Trendline TEST Alert", key="trendline_test"):
    test_message = (
        "⛄🦈 **TRENDLINE SCANNER TEST ALERT**\n"
        "Ticker: TEST\n"
        "Signal: SAMPLE TRENDLINE BREAK\n"
        "Delivery test only — not a live market signal."
    )

    ok, detail = send_trendline_test(test_message)

    if ok:
        st.success("Trendline test alert sent.")
    else:
        st.error(detail)
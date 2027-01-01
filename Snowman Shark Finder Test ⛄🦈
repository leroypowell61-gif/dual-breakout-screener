import streamlit as st
import json
import urllib.request
import urllib.error
import hmac
from datetime import datetime, time
from zoneinfo import ZoneInfo

import yfinance as yf
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from streamlit_autorefresh import st_autorefresh

# ============================================================
# SNOWMAN SHARK FINDER — SEPARATE TEST BUILD
# Does not replace or modify production app.py.
# ============================================================
st.set_page_config(
    page_title="⛄🦈 Snowman Shark Finder — TEST",
    page_icon="⛄",
    layout="wide",
)
st.title("⛄🦈 Snowman Shark Finder Screener")
st.warning("SEPARATE TEST BUILD — alerts are marked TEST. Do not use test alerts as live trade signals.")
st_autorefresh(interval=300000, key="auto_refresh")

# -------------------- Discord delivery --------------------
def post_webhook(url, message):
    if not url:
        return False, "Webhook is not configured in Streamlit Secrets."
    try:
        payload = json.dumps({"content": message}).encode("utf-8")
        req = urllib.request.Request(
            url + ("&" if "?" in url else "?") + "wait=true",
            data=payload,
            headers={"Content-Type": "application/json", "User-Agent": "SnowmanSharkFinder-Test"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as response:
            return response.status in (200, 204), f"Discord returned HTTP {response.status}."
    except urllib.error.HTTPError as exc:
        return False, f"Discord HTTP error {exc.code}: {exc.read().decode('utf-8', errors='replace')[:300]}"
    except Exception as exc:
        return False, f"Discord connection error: {exc}"

def send_main_test(message):
    return post_webhook(str(st.secrets.get("DISCORD_WEBHOOK_URL", "")), message)

def send_trendline_test(message):
    return post_webhook(str(st.secrets.get("TRENDLINE_DISCORD_WEBHOOK_URL", "")), message)

# -------------------- Owner-only tools --------------------
OWNER_PASSWORD = str(st.secrets.get("OWNER_PASSWORD", ""))
if "owner_authenticated" not in st.session_state:
    st.session_state.owner_authenticated = False

with st.expander("🔐 Owner Controls — A+ Scorecard & 8HR Scanner", expanded=False):
    if not OWNER_PASSWORD:
        st.warning("Add OWNER_PASSWORD to Streamlit Secrets to enable private owner tools.")
    elif not st.session_state.owner_authenticated:
        with st.form("owner_login"):
            entered = st.text_input("Owner password", type="password")
            submitted = st.form_submit_button("Unlock Owner Tools")
        if submitted:
            if hmac.compare_digest(entered, OWNER_PASSWORD):
                st.session_state.owner_authenticated = True
                st.rerun()
            else:
                st.error("Incorrect password.")
    else:
        st.success("Owner tools unlocked.")
        if st.button("🔒 Lock Owner Tools"):
            st.session_state.owner_authenticated = False
            st.rerun()

# -------------------- Watchlist --------------------
DEFAULT_STOCKS = (
    "NVDA,AMD,TSLA,AAPL,MSFT,AMZN,META,GOOGL,AVGO,MU,MRVL,ALAB,"
    "LLY,TER,LRCX,ASML,APP,GS,UNH,COST,SPOT,DELL,TSM,AMAT,MDB,"
    "QCOM,ARM,INTC,SMCI,ORCL,CRM,NFLX,PLTR,JPM,COIN,XOM,CRWD,"
    "CAT,BA,SNOW,RDDT,GOOG,BRK-B,WMT,HD,LOW,TGT,MCD,SBUX,NKE,"
    "DIS,UBER,LYFT,ABNB,BKNG,SHOP,NOW,PANW,ZS,NET,DDOG,SNPS,"
    "CDNS,KLAC,AMKR,ON,TXN,ADI,NXPI,HON,GE,RTX,LMT,NOC,DE,CMI,"
    "QQQ,GM,BAC,WFC,C,MS,BLK,SPY,MA,PYPL,HOOD,SCHW,PFE,MRK,"
    "ABBV,JNJ,^SPX,ISRG,AMGN,CVX,COP,SLB,TSCO,TMO"
)
stocks_input = st.text_area("Stocks to scan (comma-separated)", value=DEFAULT_STOCKS, height=100)
stocks = list(dict.fromkeys(x.strip().upper() for x in stocks_input.split(",") if x.strip()))
c1, c2 = st.columns(2)
with c1:
    if st.button("🔄 Scan Now"):
        st.rerun()
with c2:
    if st.button("Clear Cached Data"):
        st.cache_data.clear()
        st.rerun()

# -------------------- Market data --------------------
@st.cache_data(ttl=240, show_spinner=False)
def get_data(ticker, interval, period):
    try:
        frame = yf.download(
            ticker, period=period, interval=interval,
            auto_adjust=True, progress=False, threads=False,
        )
        if frame is None or frame.empty:
            return None
        if isinstance(frame.columns, pd.MultiIndex):
            frame.columns = frame.columns.get_level_values(0)
        cols = ["Open", "High", "Low", "Close", "Volume"]
        if not all(c in frame.columns for c in cols):
            return None
        frame = frame[cols].dropna(subset=["Close"]).sort_index()
        return None if frame.empty else frame
    except Exception:
        return None

def trend_state(frame, exclude_last=False):
    if frame is None or len(frame) < 25:
        return "⚪ INSUFFICIENT DATA"
    x = frame.iloc[:-1].copy() if exclude_last and len(frame) > 25 else frame.copy()
    close = x["Close"].astype(float)
    if len(close) < 25:
        return "⚪ INSUFFICIENT DATA"
    e9 = close.ewm(span=9, adjust=False).mean().iloc[-1]
    e21 = close.ewm(span=21, adjust=False).mean().iloc[-1]
    if e9 > e21 and close.iloc[-1] > e21:
        return "🟢 BULLISH CONTINUATION"
    if e9 < e21 and close.iloc[-1] < e21:
        return "🔴 BEARISH CONTINUATION"
    return "🟡 MIXED / WAIT"

def daily_state(frame):
    if frame is None:
        return "⚪ INSUFFICIENT DATA"
    x = frame.copy()
    try:
        now = datetime.now(ZoneInfo("America/New_York"))
        if pd.Timestamp(x.index[-1]).date() == now.date() and now.hour < 16 and len(x) > 25:
            x = x.iloc[:-1]
    except Exception:
        pass
    return trend_state(x)

def atr_values(frame):
    close, high, low = frame["Close"].astype(float), frame["High"].astype(float), frame["Low"].astype(float)
    tr = pd.concat([high-low, (high-close.shift()).abs(), (low-close.shift()).abs()], axis=1).max(axis=1)
    value = float(tr.rolling(14).mean().iloc[-1])
    price = float(close.iloc[-1])
    return value if np.isfinite(value) and value > 0 else max(price * .01, .01)

def analyze_timeframe(frame, prefix):
    blank = {f"{prefix} Signal":"⚪ INSUFFICIENT DATA"}
    if frame is None or len(frame) < 25:
        return blank
    close, high, low, volume = [frame[c].astype(float) for c in ["Close","High","Low","Volume"]]
    price = float(close.iloc[-1])
    prior_high, prior_low = float(high.iloc[-21:-1].max()), float(low.iloc[-21:-1].min())
    e9, e21 = close.ewm(span=9, adjust=False).mean(), close.ewm(span=21, adjust=False).mean()
    avg_vol = float(volume.iloc[-21:-1].mean())
    vol_ok = avg_vol > 0 and float(volume.iloc[-1]) >= avg_vol * 1.2
    atr = atr_values(frame)
    bull_break = price > prior_high and e9.iloc[-1] > e21.iloc[-1] and vol_ok
    bear_break = price < prior_low and e9.iloc[-1] < e21.iloc[-1] and vol_ok
    bull_trend = e9.iloc[-1] > e21.iloc[-1] and price > e21.iloc[-1]
    bear_trend = e9.iloc[-1] < e21.iloc[-1] and price < e21.iloc[-1]
    if bear_break:
        signal, trigger, stop, t1, t2 = "🔴 BEARISH BREAKDOWN", prior_low, price+atr, price-atr, price-2*atr
    elif bull_break:
        signal, trigger, stop, t1, t2 = "🟢 BULLISH BREAKOUT", prior_high, price-atr, price+atr, price+2*atr
    elif bear_trend:
        signal, trigger, stop, t1, t2 = "🟠 BEARISH TREND", float(e9.iloc[-1]), price+atr, price-atr, price-2*atr
    elif bull_trend:
        signal, trigger, stop, t1, t2 = "🔵 BULLISH TREND", float(e9.iloc[-1]), price-atr, price+atr, price+2*atr
    else:
        signal, trigger, stop, t1, t2 = "⚪ NO SIGNAL", np.nan, np.nan, np.nan, np.nan
    def val(v):
        return round(float(v), 2) if pd.notna(v) else None
    return {
        f"{prefix} Signal": signal, f"{prefix} Entry": val(price),
        f"{prefix} Trigger": val(trigger), f"{prefix} Stop": val(stop),
        f"{prefix} Target 1": val(t1), f"{prefix} Target 2": val(t2),
        f"{prefix} Volume Confirmed": "Yes" if vol_ok else "No",
    }

def build_2hr(hourly):
    if hourly is None: return None
    return hourly.resample("2h", label="left", closed="left").agg({
        "Open":"first","High":"max","Low":"min","Close":"last","Volume":"sum"
    }).dropna(subset=["Close"])

def build_4hr(hourly):
    """Experimental 4HR: first four regular-session hourly bars per day.
    The final 2.5-hour session stub is excluded to avoid partial 4HR candles.
    Validate Yahoo timestamp alignment before relying on these signals.
    """
    if hourly is None or hourly.empty: return None
    x = hourly.copy()
    try:
        if x.index.tz is None:
            x.index = x.index.tz_localize("UTC")
        x.index = x.index.tz_convert("America/New_York")
    except Exception:
        return None
    x = x[(x.index.time >= time(9,30)) & (x.index.time < time(16,0))]
    if x.empty: return None
    x["_day"] = [v.date() for v in x.index]
    rows = []
    for _, group in x.groupby("_day", sort=True):
        group = group.sort_index()
        if len(group) < 4: continue
        block = group.iloc[:4]
        rows.append({
            "Timestamp":block.index[0], "Open":float(block.Open.iloc[0]),
            "High":float(block.High.max()), "Low":float(block.Low.min()),
            "Close":float(block.Close.iloc[-1]), "Volume":float(block.Volume.sum())
        })
    if not rows: return None
    return pd.DataFrame(rows).set_index("Timestamp").sort_index()

def analyze_stock(ticker):
    hourly = get_data(ticker, "1h", "3mo")
    if hourly is None or len(hourly) < 25: return None
    one = analyze_timeframe(hourly, "1HR")
    two = build_2hr(hourly)
    two_state = trend_state(two, exclude_last=True)
    daily = get_data(ticker, "1d", "6mo")
    d_state = daily_state(daily)
    if "BULLISH CONTINUATION" in two_state and "BULLISH CONTINUATION" in d_state:
        swing = "🟢 BULLISH SWING WATCH"
    elif "BEARISH CONTINUATION" in two_state and "BEARISH CONTINUATION" in d_state:
        swing = "🔴 BEARISH SWING WATCH"
    elif "INSUFFICIENT" in two_state or "INSUFFICIENT" in d_state:
        swing = "⚪ NOT ENOUGH DATA"
    else:
        swing = "🟡 WAIT — TIMEFRAMES MIXED"
    return {
        "Ticker":ticker, "Price":round(float(hourly.Close.iloc[-1]),2),
        **one, "2HR Trend":two_state, "Daily Trend":d_state, "🎯 SWING SIGNAL":swing,
    }

# -------------------- Original VIP-style main screen --------------------
st.write(f"**Stocks loaded:** {len(stocks)}")
st.write("Scanning 1HR signals, 2HR continuation, and actual Daily trends. Automatic refresh every 5 minutes.")
st.caption("1HR = Entry Timing | 2HR + Daily Agreement = Swing Direction")
results = []
with st.spinner("Scanning stocks across timeframes..."):
    progress = st.progress(0)
    for i, ticker in enumerate(stocks):
        item = analyze_stock(ticker)
        if item: results.append(item)
        progress.progress((i+1)/max(len(stocks),1))
    progress.empty()

if results:
    df = pd.DataFrame(results)
    def rank(row):
        s, w = str(row["1HR Signal"]), str(row["🎯 SWING SIGNAL"])
        if "BEARISH SWING" in w: return 0
        if "BEARISH BREAKDOWN" in s: return 1
        if "BEARISH TREND" in s: return 2
        if "BULLISH SWING" in w: return 3
        if "BULLISH BREAKOUT" in s: return 4
        if "BULLISH TREND" in s: return 5
        return 6
    df["_rank"] = df.apply(rank, axis=1)
    df = df.sort_values("_rank").drop(columns="_rank")
    # Keep the 1HR automatic alert transition logic and existing webhook.
    current = {r["Ticker"]:r["1HR Signal"] for _,r in df.iterrows()
               if "BULLISH BREAKOUT" in r["1HR Signal"] or "BEARISH BREAKDOWN" in r["1HR Signal"]}
    if "previous_discord_signals" not in st.session_state:
        st.session_state.previous_discord_signals = current.copy()
    else:
        previous = st.session_state.previous_discord_signals
        for ticker, signal in current.items():
            if previous.get(ticker) != signal:
                row = df[df.Ticker == ticker].iloc[0]
                msg = (
                    "⛄🦈 **SNOWMAN SHARK FINDER** 🦈⛄\n"
                    + ("🟢🚀 **SNOWMAN BREAKOUT ALERT** 🚀🟢\n" if "BULLISH" in signal else "🔴🐋 **SHARK ATTACK — BREAKDOWN ALERT** 🐋🔴\n")
                    + f"📌 **TICKER:** {ticker}\n📈 **SIGNAL:** {signal}\n💰 **PRICE:** ${row['Price']}\n"
                    + f"🎯 **ENTRY:** {row.get('1HR Entry')}\n🔔 **TRIGGER:** {row.get('1HR Trigger')}\n"
                    + f"🛑 **STOP:** {row.get('1HR Stop')}\n🥇 **TARGET 1:** {row.get('1HR Target 1')}\n"
                    + f"🥈 **TARGET 2:** {row.get('1HR Target 2')}\n⏱️ **1HR:** {signal}\n"
                    + f"📊 **2HR:** {row['2HR Trend']}\n📅 **DAILY:** {row['Daily Trend']}\n🎯 **SWING:** {row['🎯 SWING SIGNAL']}"
                )
                send_main_test(msg)
        st.session_state.previous_discord_signals = current.copy()

    st.subheader("📊 Live Screener Results")
    st.dataframe(df, width="stretch", hide_index=True)
    st.subheader("🎯 Signal Summary")
    a,b,c,d,e = st.columns(5)
    a.metric("1HR Bullish", int(df["1HR Signal"].str.contains("BULLISH").sum()))
    b.metric("1HR Bearish", int(df["1HR Signal"].str.contains("BEARISH").sum()))
    c.metric("Bullish Swing", int(df["🎯 SWING SIGNAL"].str.contains("BULLISH SWING").sum()))
    d.metric("Bearish Swing", int(df["🎯 SWING SIGNAL"].str.contains("BEARISH SWING").sum()))
    e.metric("Mixed / Wait", int(df["🎯 SWING SIGNAL"].str.contains("WAIT|MIXED", regex=True).sum()))
else:
    st.warning("No stock data returned. Check ticker symbols or Yahoo Finance availability.")

# -------------------- Separate 4HR scanner (VIP section) --------------------
st.divider()
st.header("⏱️ 4HR Breakout / Breakdown Scanner")
st.caption("VIP scanner test. 4HR signals are calculated separately and do not alter the main 1HR/2HR/Daily screen.")
four_rows = []
with st.spinner("Building separate 4HR candles and scanning..."):
    for ticker in stocks:
        hourly = get_data(ticker, "1h", "3mo")
        four = build_4hr(hourly)
        if four is None or len(four) < 25: continue
        result = analyze_timeframe(four, "4HR")
        four_rows.append({"Ticker":ticker, "Price":round(float(four.Close.iloc[-1]),2), **result})
if four_rows:
    four_df = pd.DataFrame(four_rows)
    st.dataframe(four_df, width="stretch", hide_index=True)
else:
    st.info("No tickers currently have enough complete 4HR bars for analysis.")
if st.button("🧪 Send 4HR TEST Alert", key="four_hr_test"):
    ok, detail = send_main_test("⛄🦈 **4HR TEST ALERT**\nTicker: TEST\nSignal: SAMPLE 4HR BREAKOUT\nThis is a delivery test only — not a live market signal.")
    st.success("4HR test alert sent to the existing Snowman Shark Finder webhook.") if ok else st.error(detail)

# -------------------- Trendline scanner (VIP section) --------------------
def pivot_indices(values, window=3, high=True):
    found = []
    for i in range(window, len(values)-window):
        segment = values[i-window:i+window+1]
        value = values[i]
        if value == (max(segment) if high else min(segment)):
            found.append(i)
    return found

def fit_line(points, values, end_index):
    if len(points) < 2: return None
    p1, p2 = points[-2], points[-1]
    if p2 <= p1: return None
    slope = (values[p2]-values[p1])/(p2-p1)
    end_value = values[p2] + slope*(end_index-p2)
    return {"x1":p1,"x2":end_index,"y1":values[p1],"y2":end_value,"slope":slope}

st.divider()
st.header("📈 Ascending / Descending Trendline Scanner")
st.caption("VIP-accessible trendline test. This is a separate scanner and has its own Discord webhook setting.")
trend_ticker = st.selectbox("Trendline ticker", stocks, index=stocks.index("SPY") if "SPY" in stocks else 0, key="trend_ticker")
trend_tf = st.selectbox("Trendline timeframe", ["1HR","2HR","Daily"], key="trend_tf")
if trend_tf == "Daily":
    trend_frame = get_data(trend_ticker, "1d", "6mo")
elif trend_tf == "2HR":
    trend_frame = build_2hr(get_data(trend_ticker, "1h", "3mo"))
else:
    trend_frame = get_data(trend_ticker, "1h", "3mo")
if trend_frame is not None and len(trend_frame) >= 35:
    chart = trend_frame.tail(100).copy()
    highs, lows = chart.High.astype(float).to_numpy(), chart.Low.astype(float).to_numpy()
    hi_pts, lo_pts = pivot_indices(highs, 3, True), pivot_indices(lows, 3, False)
    resistance = fit_line(hi_pts, highs, len(chart)-1)
    support = fit_line(lo_pts, lows, len(chart)-1)
    close = float(chart.Close.iloc[-1])
    res_value = resistance["y2"] if resistance else None
    sup_value = support["y2"] if support else None
    structure = "⚪ RANGE / NOT ENOUGH PIVOTS"
    if support and support["slope"] > 0 and resistance and resistance["slope"] > 0:
        structure = "🟢 ASCENDING STRUCTURE"
    elif support and support["slope"] < 0 and resistance and resistance["slope"] < 0:
        structure = "🔴 DESCENDING STRUCTURE"
    signal = "⚪ WAIT — NO SETUP"
    if res_value and close > res_value:
        signal = "🟢 PRICE ABOVE PROJECTED RESISTANCE"
    elif sup_value and close < sup_value:
        signal = "🔴 PRICE BELOW PROJECTED SUPPORT"
    elif res_value and abs(close-res_value)/abs(res_value) < .005:
        signal = "🟠 APPROACHING RESISTANCE"
    elif sup_value and abs(close-sup_value)/abs(sup_value) < .005:
        signal = "🟠 APPROACHING SUPPORT"
    st.markdown(f"**{trend_ticker} · {trend_tf}** — {structure} · **{signal}**")
    st.metric("Latest close", f"${close:,.2f}")
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=chart.index, y=chart.Close, mode="lines", name="Close"))
    if resistance:
        fig.add_trace(go.Scatter(x=[chart.index[resistance["x1"]],chart.index[-1]], y=[resistance["y1"],resistance["y2"]], mode="lines", name="Descending/Ascending Resistance"))
    if support:
        fig.add_trace(go.Scatter(x=[chart.index[support["x1"]],chart.index[-1]], y=[support["y1"],support["y2"]], mode="lines", name="Support"))
    fig.update_layout(height=470, xaxis_title="Date", yaxis_title="Price", xaxis_rangeslider_visible=False)
    st.plotly_chart(fig, width="stretch")
    st.caption("Trendlines are projections from confirmed swing pivots. Treat projected levels as estimates; wait for candle-close confirmation.")
else:
    st.info("Not enough data to calculate trendlines for this selection.")
if st.button("🧪 Send Trendline TEST Alert", key="trendline_test"):
    ok, detail = send_trendline_test("⛄🦈 **TRENDLINE SCANNER TEST ALERT**\nTicker: TEST\nSignal: SAMPLE TRENDLINE BREAK\nDelivery test only — not a live market signal.")
    st.success("Trendline test alert sent to TRENDLINE_DISCORD_WEBHOOK_URL.") if ok else st.error(detail)

# -------------------- Owner-only A+ scorecard --------------------
def a_plus_score(frame):
    if frame is None or len(frame) < 30:
        return {"A+ Score":0,"A+ Direction":"⚪ INSUFFICIENT DATA","Squeeze":"⚪ INSUFFICIENT DATA"}
    close, high, low, volume = [frame[c].astype(float) for c in ["Close","High","Low","Volume"]]
    basis, std = close.rolling(20).mean(), close.rolling(20).std(ddof=0)
    tr = pd.concat([high-low,(high-close.shift()).abs(),(low-close.shift()).abs()],axis=1).max(axis=1)
    atr20 = tr.rolling(20).mean()
    kc = close.ewm(span=20,adjust=False).mean()
    squeeze = (basis+2*std < kc+1.5*atr20) & (basis-2*std > kc-1.5*atr20)
    squeeze_pts = 25 if bool(squeeze.iloc[-1]) or bool(squeeze.iloc[-2]) else 8
    mom = close-close.rolling(20).mean()
    mnow, mprev = float(mom.iloc[-1]-mom.iloc[-5]), float(mom.iloc[-2]-mom.iloc[-6])
    direction = "🟢 BULLISH" if mnow > 0 else ("🔴 BEARISH" if mnow < 0 else "⚪ NEUTRAL")
    momentum_pts = 25 if (mnow > 0 and mnow >= mprev) or (mnow < 0 and mnow <= mprev) else (18 if mnow != 0 else 0)
    e9, e21, price = close.ewm(span=9,adjust=False).mean().iloc[-1], close.ewm(span=21,adjust=False).mean().iloc[-1], float(close.iloc[-1])
    aligned = ("BULLISH" in direction and e9>e21 and price>e21) or ("BEARISH" in direction and e9<e21 and price<e21)
    trend_pts = 20 if aligned else 0
    avg = float(volume.iloc[-21:-1].mean())
    ratio = float(volume.iloc[-1]/avg) if avg>0 else 0
    volume_pts = 15 if ratio>=1.5 else (12 if ratio>=1.2 else (6 if ratio>=1 else 0))
    ph, pl = float(high.iloc[-21:-1].max()), float(low.iloc[-21:-1].min())
    structure_pts = 15 if (("BULLISH" in direction and price>ph) or ("BEARISH" in direction and price<pl)) else 4
    total = min(100, squeeze_pts+momentum_pts+trend_pts+volume_pts+structure_pts)
    label = ("🟢 A+ BULLISH" if "BULLISH" in direction else "🔴 A+ BEARISH") if total>=90 else ("🟢 STRONG BULLISH" if "BULLISH" in direction else "🔴 STRONG BEARISH") if total>=80 else "⚪ WATCH / NO TRADE"
    return {"A+ Score":int(total),"A+ Direction":label,"Squeeze":"🟡 BUILDING/FIRED" if squeeze_pts==25 else "⚪ OFF",
            "Momentum":direction,"Squeeze Pts":squeeze_pts,"Momentum Pts":momentum_pts,
            "Trend Pts":trend_pts,"Volume Pts":volume_pts,"Structure Pts":structure_pts,"Volume Ratio":round(ratio,2)}

st.divider()
st.header("🔒 Owner Tools")
if st.session_state.owner_authenticated:
    st.subheader("🧮 A+ Squeeze Scorecard")
    st.caption("Private owner-only scorecard. Scoring is an experimental screening rank, not a probability of success.")
    if st.button("Run A+ Scorecard"):
        a_rows=[]
        with st.spinner("Calculating A+ scores..."):
            for ticker in stocks:
                data=get_data(ticker,"1h","3mo")
                if data is not None:
                    a_rows.append({"Ticker":ticker,**a_plus_score(data)})
        if a_rows:
            a_df=pd.DataFrame(a_rows).sort_values(["A+ Score","Ticker"],ascending=[False,True])
            st.dataframe(a_df,width="stretch",hide_index=True)
        else:
            st.info("No usable hourly data returned.")
    if st.button("🧪 Send A+ TEST Alert"):
        ok,detail=send_main_test("⛄🦈 **A+ SCORECARD TEST ALERT**\nTicker: TEST\nA+ Score: 95/100\nDirection: SAMPLE BULLISH\nDelivery test only — not a live score.")
        st.success("A+ test alert sent to the existing Snowman Shark Finder webhook.") if ok else st.error(detail)

    st.subheader("🔒 Private 8HR Scanner")
    st.caption("Owner-only experimental 8-hour trend view.")
    if st.button("Run 8HR Scanner"):
        rows=[]
        for ticker in stocks:
            hourly=get_data(ticker,"1h","3mo")
            if hourly is None: continue
            eight=hourly.resample("8h",label="left",closed="left").agg({"Open":"first","High":"max","Low":"min","Close":"last","Volume":"sum"}).dropna(subset=["Close"])
            if len(eight)>=25:
                rows.append({"Ticker":ticker,"Price":round(float(eight.Close.iloc[-1]),2),"8HR Trend":trend_state(eight)})
        if rows: st.dataframe(pd.DataFrame(rows),width="stretch",hide_index=True)
        else: st.info("Not enough 8HR history for this scan.")
else:
    st.info("A+ Scorecard and 8HR Scanner are locked. Unlock Owner Controls above.")

st.caption("TEST BUILD ONLY. Production VIP app, membership settings, and production alert routing have not been edited.")

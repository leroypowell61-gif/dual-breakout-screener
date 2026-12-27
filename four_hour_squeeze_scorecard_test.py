import streamlit as st
import json
import urllib.request
import urllib.error
import smtplib
import ssl
import hmac
from email.message import EmailMessage
from datetime import datetime, time
from zoneinfo import ZoneInfo

import yfinance as yf
import pandas as pd
import numpy as np
from streamlit_autorefresh import st_autorefresh


# ============================================================
# SNOWMAN SHARK FINDER — SEPARATE 4HR TEST BUILD
# Production app.py remains untouched. Daily High/Low 8 scanner
# intentionally omitted from this test build.
# ============================================================

st.set_page_config(
    page_title="⛄🦈 Snowman Shark Finder — 4HR TEST",
    page_icon="⛄",
    layout="wide"
)
st.title("⛄🦈 Snowman Shark Finder — 4HR TEST")
st.warning(
    "TEST BUILD: 4HR signals and A+ Squeeze Scorecard are experimental. "
    "This app is separate from the live screener. The locked Daily 8 is not changed."
)
st_autorefresh(interval=300000, key="auto_refresh")


# ============================================================
# ALERT DELIVERY
# ============================================================

def send_discord_alert(message):
    try:
        webhook_url = st.secrets.get("DISCORD_WEBHOOK_URL", "")
        if not webhook_url:
            st.warning("DISCORD_WEBHOOK_URL is missing from Streamlit Secrets.")
            return False

        payload = json.dumps({"content": message}).encode("utf-8")
        request = urllib.request.Request(
            webhook_url + "?wait=true",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "User-Agent": "SnowmanSharkFinder/4HR-Test"
            },
            method="POST"
        )
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.status in (200, 204)
    except urllib.error.HTTPError as exc:
        st.error(f"Discord HTTP Error: {exc.code}")
        return False
    except Exception as exc:
        st.error(f"Discord connection error: {exc}")
        return False


def send_email_alert(subject, body):
    try:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = st.secrets["SENDER_EMAIL"]
        msg["To"] = st.secrets["ALERT_EMAIL"]
        msg.set_content(body)
        context = ssl.create_default_context()
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=context) as server:
            server.login(
                st.secrets["SENDER_EMAIL"],
                st.secrets["GMAIL_APP_PASSWORD"]
            )
            server.send_message(msg)
        return True
    except Exception as exc:
        st.error("Email error: " + str(exc))
        return False


# ============================================================
# OWNER CONTROLS
# ============================================================

OWNER_PASSWORD = str(st.secrets.get("OWNER_PASSWORD", ""))
if "owner_authenticated" not in st.session_state:
    st.session_state["owner_authenticated"] = False

with st.expander("🔐 Owner Controls", expanded=False):
    if not OWNER_PASSWORD:
        st.warning("Owner tools disabled. Add OWNER_PASSWORD to Streamlit Secrets.")
    elif not st.session_state["owner_authenticated"]:
        with st.form("owner_login_form"):
            entered = st.text_input("Owner password", type="password")
            clicked = st.form_submit_button("Unlock Owner Controls")
        if clicked:
            if hmac.compare_digest(entered, OWNER_PASSWORD):
                st.session_state["owner_authenticated"] = True
                st.success("Owner controls unlocked.")
                st.rerun()
            else:
                st.error("Incorrect password.")
    else:
        st.success("Owner controls are unlocked.")
        if st.button("🔒 Lock Owner Controls"):
            st.session_state["owner_authenticated"] = False
            st.rerun()

if st.session_state.get("owner_authenticated", False):
    st.subheader("📲 Discord Alert Template Tests")
    st.caption("Visible only after owner login.")
    test_cols = st.columns(3)
    templates = [
        ("🟢 Test Breakout Template", "BULLISH BREAKOUT"),
        ("🔴 Test Breakdown Template", "BEARISH BREAKDOWN"),
        ("🟡 Test Watch Template", "SETUP DEVELOPING — WATCH")
    ]
    for col, (label, signal) in zip(test_cols, templates):
        with col:
            if st.button(label, key="test_" + signal):
                msg = (
                    "⛄🦈 **SNOWMAN SHARK FINDER — TEST** 🦈⛄\n"
                    f"**SIGNAL:** {signal}\n**TICKER:** TEST\n"
                    "Example template only — no live market signal."
                )
                if send_discord_alert(msg):
                    st.success("Test alert sent.")


# ============================================================
# STOCK LIST
# ============================================================

DEFAULT_STOCKS = (
    "NVDA,AMD,TSLA,AAPL,MSFT,AMZN,META,GOOGL,AVGO,MU,"
    "MRVL,ALAB,LLY,TER,LRCX,ASML,APP,GS,UNH,COST,"
    "SPOT,DELL,TSM,AMAT,MDB,QCOM,ARM,INTC,SMCI,ORCL,"
    "CRM,NFLX,PLTR,JPM,COIN,XOM,CRWD,CAT,BA,SNOW,"
    "RDDT,GOOG,BRK-B,WMT,HD,LOW,TGT,MCD,SBUX,NKE,"
    "DIS,UBER,LYFT,ABNB,BKNG,SHOP,NOW,PANW,ZS,NET,"
    "DDOG,SNPS,CDNS,KLAC,AMKR,ON,TXN,ADI,NXPI,HON,"
    "GE,RTX,LMT,NOC,DE,CMI,qqq,GM,BAC,WFC,"
    "C,MS,BLK,spy,MA,PYPL,HOOD,SCHW,PFE,MRK,"
    "ABBV,JNJ,^SPX,ISRG,AMGN,CVX,COP,SLB,TSCO,TMO"
)
stocks_input = st.text_area(
    "Stocks to scan (comma-separated)", value=DEFAULT_STOCKS, height=100
)
stocks = list(dict.fromkeys(
    symbol.strip().upper()
    for symbol in stocks_input.split(",") if symbol.strip()
))
scan_col, clear_col = st.columns(2)
with scan_col:
    if st.button("🔄 Scan Now"):
        st.rerun()
with clear_col:
    if st.button("Clear Cached Data"):
        st.cache_data.clear()
        st.rerun()


# ============================================================
# MARKET DATA
# ============================================================

@st.cache_data(ttl=240, show_spinner=False)
def get_data(ticker, interval, period):
    try:
        data = yf.download(
            ticker, period=period, interval=interval,
            auto_adjust=True, progress=False, threads=False
        )
        if data is None or data.empty:
            return None
        if isinstance(data.columns, pd.MultiIndex):
            data.columns = data.columns.get_level_values(0)
        needed = ["Open", "High", "Low", "Close", "Volume"]
        if not all(col in data.columns for col in needed):
            return None
        data = data[needed].dropna(subset=["Close"]).sort_index()
        return None if data.empty else data
    except Exception:
        return None


def trend_state(data, timeframe, exclude_last=False):
    if data is None or len(data) < 25:
        return "⚪ INSUFFICIENT DATA"
    frame = data.copy()
    if exclude_last and len(frame) > 25:
        frame = frame.iloc[:-1]
    close = frame["Close"].astype(float)
    if len(close) < 25:
        return "⚪ INSUFFICIENT DATA"
    ema9 = close.ewm(span=9, adjust=False).mean()
    ema21 = close.ewm(span=21, adjust=False).mean()
    last = float(close.iloc[-1])
    if ema9.iloc[-1] > ema21.iloc[-1] and last > ema21.iloc[-1]:
        return "🟢 BULLISH CONTINUATION"
    if ema9.iloc[-1] < ema21.iloc[-1] and last < ema21.iloc[-1]:
        return "🔴 BEARISH CONTINUATION"
    return "🟡 MIXED / WAIT"


def daily_trend_state(data):
    if data is None or len(data) < 25:
        return "⚪ INSUFFICIENT DATA"
    frame = data.copy()
    try:
        now_et = datetime.now(ZoneInfo("America/New_York"))
        latest_date = pd.Timestamp(frame.index[-1]).date()
        if latest_date == now_et.date() and now_et.hour < 16 and len(frame) > 25:
            frame = frame.iloc[:-1]
    except Exception:
        pass
    return trend_state(frame, "Daily")


# ============================================================
# 4HR BAR BUILDER
# Use regular-session hourly bars. A normal US session is 6.5h:
# keep the first complete 4-bar block (09:30–13:30 ET) per day;
# ignore the 2.5h closing stub so partial bars don't create signals.
# ============================================================

def build_four_hour_bars(hourly):
    if hourly is None or hourly.empty:
        return None
    frame = hourly.copy()
    try:
        if frame.index.tz is None:
            frame.index = frame.index.tz_localize("UTC")
        frame.index = frame.index.tz_convert("America/New_York")
    except Exception:
        return None

    frame = frame[
        (frame.index.time >= time(9, 30)) &
        (frame.index.time < time(16, 0))
    ].copy()
    if frame.empty:
        return None

    frame["_session_date"] = [ts.date() for ts in frame.index]
    bars = []
    for _, group in frame.groupby("_session_date", sort=True):
        group = group.sort_index()
        # Yahoo hourly timestamps may vary slightly; take only four
        # consecutive regular-session hourly observations.
        if len(group) < 4:
            continue
        block = group.iloc[:4]
        if len(block) != 4:
            continue
        bars.append({
            "Timestamp": block.index[0],
            "Open": float(block["Open"].iloc[0]),
            "High": float(block["High"].max()),
            "Low": float(block["Low"].min()),
            "Close": float(block["Close"].iloc[-1]),
            "Volume": float(block["Volume"].sum())
        })

    if not bars:
        return None
    result = pd.DataFrame(bars).set_index("Timestamp")
    return result[["Open", "High", "Low", "Close", "Volume"]].sort_index()


# ============================================================
# SHARED BREAKOUT / BREAKDOWN ANALYSIS
# Same 21-bar range, EMA9/21, 1.2x volume and ATR14 rules.
# ============================================================

def analyze_timeframe(data, label):
    empty = {
        f"{label} Signal": "⚪ INSUFFICIENT DATA",
        f"{label} Entry": None,
        f"{label} Trigger": None,
        f"{label} Stop": None,
        f"{label} Target 1": None,
        f"{label} Target 2": None,
        f"{label} Previous High": None,
        f"{label} Previous Low": None,
        f"{label} Volume Confirmed": "No"
    }
    if data is None or len(data) < 25:
        return empty

    frame = data.copy()
    close = frame["Close"].astype(float)
    high = frame["High"].astype(float)
    low = frame["Low"].astype(float)
    volume = frame["Volume"].astype(float)
    price = float(close.iloc[-1])
    previous_high = float(high.iloc[-21:-1].max())
    previous_low = float(low.iloc[-21:-1].min())
    ema9 = close.ewm(span=9, adjust=False).mean()
    ema21 = close.ewm(span=21, adjust=False).mean()
    avg_volume = float(volume.iloc[-21:-1].mean())
    current_volume = float(volume.iloc[-1])
    volume_ok = avg_volume > 0 and current_volume >= avg_volume * 1.2

    bullish_breakout = (
        price > previous_high and ema9.iloc[-1] > ema21.iloc[-1] and volume_ok
    )
    bearish_breakdown = (
        price < previous_low and ema9.iloc[-1] < ema21.iloc[-1] and volume_ok
    )
    bullish_trend = ema9.iloc[-1] > ema21.iloc[-1] and price > ema21.iloc[-1]
    bearish_trend = ema9.iloc[-1] < ema21.iloc[-1] and price < ema21.iloc[-1]

    true_range = pd.concat([
        high - low,
        (high - close.shift(1)).abs(),
        (low - close.shift(1)).abs()
    ], axis=1).max(axis=1)
    atr = float(true_range.rolling(14).mean().iloc[-1])
    if not np.isfinite(atr) or atr <= 0:
        atr = max(price * 0.01, 0.01)

    if bullish_breakout:
        signal, trigger = "🟢 BULLISH BREAKOUT", previous_high
        entry, stop, target1, target2 = price, price-atr, price+atr, price+2*atr
    elif bearish_breakdown:
        signal, trigger = "🔴 BEARISH BREAKDOWN", previous_low
        entry, stop, target1, target2 = price, price+atr, price-atr, price-2*atr
    elif bullish_trend:
        signal, trigger = "🔵 BULLISH TREND", float(ema9.iloc[-1])
        entry, stop, target1, target2 = price, price-atr, price+atr, price+2*atr
    elif bearish_trend:
        signal, trigger = "🟠 BEARISH TREND", float(ema9.iloc[-1])
        entry, stop, target1, target2 = price, price+atr, price-atr, price-2*atr
    else:
        signal, trigger = "⚪ NO SIGNAL", np.nan
        entry = stop = target1 = target2 = np.nan

    def val(x):
        return round(float(x), 2) if pd.notna(x) else None

    return {
        f"{label} Signal": signal,
        f"{label} Entry": val(entry),
        f"{label} Trigger": val(trigger),
        f"{label} Stop": val(stop),
        f"{label} Target 1": val(target1),
        f"{label} Target 2": val(target2),
        f"{label} Previous High": val(previous_high),
        f"{label} Previous Low": val(previous_low),
        f"{label} Volume Confirmed": "Yes" if volume_ok else "No"
    }


# ============================================================
# A+ SQUEEZE SCORECARD — independent section, separate from Daily 8
# BB-inside-KC squeeze approximation; not a proprietary indicator.
# ============================================================
def squeeze_score(data, label):
    empty = {f"{label} Squeeze Status": "INSUFFICIENT DATA",
             f"{label} Squeeze Direction": "—", f"{label} A+ Score": 0,
             f"{label} Momentum": "—", f"{label} Score Detail": "—"}
    if data is None or len(data) < 35:
        return empty
    d = data.copy()
    c = d["Close"].astype(float); h=d["High"].astype(float); l=d["Low"].astype(float); v=d["Volume"].astype(float)
    mid = c.rolling(20).mean(); sd = c.rolling(20).std(ddof=0)
    bb_up, bb_dn = mid + 2*sd, mid - 2*sd
    tr = pd.concat([h-l, (h-c.shift()).abs(), (l-c.shift()).abs()], axis=1).max(axis=1)
    atr = tr.rolling(20).mean(); kc_mid = c.ewm(span=20, adjust=False).mean()
    kc_up, kc_dn = kc_mid + 1.5*atr, kc_mid - 1.5*atr
    on = bool((bb_up.iloc[-1] < kc_up.iloc[-1]) and (bb_dn.iloc[-1] > kc_dn.iloc[-1]))
    was_on = bool((bb_up.iloc[-2] < kc_up.iloc[-2]) and (bb_dn.iloc[-2] > kc_dn.iloc[-2]))
    status = "🟡 BUILDING" if on else ("🚀 FIRED" if was_on else "⚪ OFF")
    # Momentum uses close relative to the rolling range midpoint, smoothed over 20 bars.
    highest=h.rolling(20).max(); lowest=l.rolling(20).min()
    momentum = c - ((highest + lowest)/2 + mid)/2
    mom = float(momentum.iloc[-1]); mom_prev=float(momentum.iloc[-2])
    direction = "BULLISH" if mom >= 0 else "BEARISH"
    momentum_up = mom > mom_prev
    ema9=c.ewm(span=9,adjust=False).mean().iloc[-1]; ema21=c.ewm(span=21,adjust=False).mean().iloc[-1]
    trend_ok = (ema9>ema21 and c.iloc[-1]>ema21) if direction=="BULLISH" else (ema9<ema21 and c.iloc[-1]<ema21)
    avgvol=float(v.iloc[-21:-1].mean()); vol_ok=avgvol>0 and float(v.iloc[-1])>=avgvol*1.2
    # Directional structure: price in upper/lower half of its recent 20-bar range.
    rng_hi=float(highest.iloc[-1]); rng_lo=float(lowest.iloc[-1]); rng=max(rng_hi-rng_lo, 1e-9)
    structure_ok=(float(c.iloc[-1])-rng_lo)/rng >= .65 if direction=="BULLISH" else (rng_hi-float(c.iloc[-1]))/rng >= .65
    points = (25 if on or was_on else 8) + (25 if (mom>=0 if direction=="BULLISH" else mom<0) and momentum_up else 15) + (20 if trend_ok else 5) + (15 if vol_ok else 5) + (15 if structure_ok else 5)
    points=min(100,int(points))
    detail=f"Squeeze {25 if on or was_on else 8}/25 | Momentum {25 if momentum_up else 15}/25 | EMA {20 if trend_ok else 5}/20 | Volume {15 if vol_ok else 5}/15 | Structure {15 if structure_ok else 5}/15"
    return {f"{label} Squeeze Status":status, f"{label} Squeeze Direction":direction,
            f"{label} A+ Score":points, f"{label} Momentum":"Rising" if momentum_up else "Falling",
            f"{label} Score Detail":detail}


def score_grade(score):
    if score >= 90: return "A+ SETUP"
    if score >= 80: return "STRONG"
    if score >= 70: return "DEVELOPING"
    return "WATCH"

# ============================================================
# FULL STOCK ANALYSIS
# ============================================================

def analyze_stock(ticker):
    hourly = get_data(ticker, "1h", "3mo")
    if hourly is None or len(hourly) < 25:
        return None

    price = float(hourly["Close"].iloc[-1])
    one_hour = analyze_timeframe(hourly, "1HR")

    two_hour = hourly.resample(
        "2h", label="left", closed="left"
    ).agg({
        "Open": "first", "High": "max", "Low": "min",
        "Close": "last", "Volume": "sum"
    }).dropna(subset=["Close"])
    two_hour_state = trend_state(two_hour, "2HR", exclude_last=True)

    four_hour = build_four_hour_bars(hourly)
    four_hour_analysis = analyze_timeframe(four_hour, "4HR")
    four_hour_state = trend_state(four_hour, "4HR")

    daily = get_data(ticker, "1d", "6mo")
    daily_state = daily_trend_state(daily)

    if "BULLISH CONTINUATION" in two_hour_state and "BULLISH CONTINUATION" in daily_state:
        swing = "🟢 BULLISH SWING WATCH"
    elif "BEARISH CONTINUATION" in two_hour_state and "BEARISH CONTINUATION" in daily_state:
        swing = "🔴 BEARISH SWING WATCH"
    elif "INSUFFICIENT DATA" in two_hour_state or "INSUFFICIENT DATA" in daily_state:
        swing = "⚪ NOT ENOUGH DATA"
    else:
        swing = "🟡 WAIT — TIMEFRAMES MIXED"

    result = {
        "Ticker": ticker,
        "Price": round(price, 2),
        **one_hour,
        "2HR Trend": two_hour_state,
        "4HR Trend": four_hour_state,
        **four_hour_analysis,
        **squeeze_score(hourly, "1HR"),
        **squeeze_score(four_hour, "4HR"),
        "Daily Trend": daily_state,
        "🎯 SWING SIGNAL": swing
    }
    return result


# ============================================================
# MAIN SCREENER
# ============================================================

view_mode = st.radio("Display layout", ["📱 Phone Compact", "🖥️ Computer Full"], horizontal=True, key="display_layout")
st.write(f"**Stocks loaded:** {len(stocks)}")
st.write(
    "Scanning 1HR signals, additive 4HR test signals, 2HR continuation "
    "and Daily trends. Automatic refresh every 5 minutes."
)
st.caption(
    "1HR = entry timing | 4HR = independent test signals | "
    "2HR + Daily agreement = swing direction."
)
st.info(
    "4HR construction note: this test uses the first complete four "
    "regular-session hourly bars (09:30–13:30 ET) each trading day. "
    "The remaining 2.5-hour closing stub is excluded rather than treated "
    "as a complete 4HR candle. Signals therefore update when a full 4HR "
    "bar is available."
)

results = []
with st.spinner("Scanning stocks across timeframes..."):
    progress = st.progress(0)
    for i, ticker in enumerate(stocks):
        row = analyze_stock(ticker)
        if row:
            results.append(row)
        progress.progress((i + 1) / max(len(stocks), 1))
    progress.empty()

if results:
    df = pd.DataFrame(results)

    # A+ Scorecard is a separate scanner section; Daily 8 remains untouched/locked in production.
    st.subheader("🏆 A+ Squeeze Scorecard — Independent Test")
    st.caption("Experimental 100-point ranking: squeeze/compression 25, momentum 25, EMA alignment 20, volume 15, structure 15. This BB/Keltner calculation is an approximation, not a proprietary paid indicator or a probability of success.")
    score_tf = st.selectbox("Scorecard timeframe", ["1HR", "4HR"], index=0, key="scorecard_tf")
    score_col = f"{score_tf} A+ Score"
    status_col = f"{score_tf} Squeeze Status"
    direction_col = f"{score_tf} Squeeze Direction"
    mom_col = f"{score_tf} Momentum"
    score_view = df[["Ticker", "Price", score_col, direction_col, status_col, mom_col]].copy()
    score_view["Grade"] = score_view[score_col].apply(score_grade)
    score_view = score_view.sort_values(score_col, ascending=False)
    score_view = score_view[score_view[score_col] >= 70]
    if not score_view.empty:
        st.dataframe(score_view.rename(columns={score_col:"Score", direction_col:"Direction", status_col:"Squeeze", mom_col:"Momentum"}), use_container_width=True, hide_index=True)
        with st.expander("Score breakdown and methodology"):
            for _, sr in df.sort_values(score_col, ascending=False).head(10).iterrows():
                st.write(f"**{sr['Ticker']} — {int(sr[score_col])}/100:** {sr[f'{score_tf} Score Detail']}")
    else:
        st.info("No 70+ A+ candidates on this scan. Building squeezes and lower scores remain available in the full results.")

    def priority(row):
        swing = str(row["🎯 SWING SIGNAL"])
        sig1 = str(row["1HR Signal"])
        sig4 = str(row["4HR Signal"])
        if "BEARISH SWING WATCH" in swing: return 0
        if "BEARISH BREAKDOWN" in sig1: return 1
        if "BEARISH BREAKDOWN" in sig4: return 2
        if "BEARISH TREND" in sig1: return 3
        if "BEARISH TREND" in sig4: return 4
        if "BULLISH SWING WATCH" in swing: return 5
        if "BULLISH BREAKOUT" in sig1: return 6
        if "BULLISH BREAKOUT" in sig4: return 7
        if "BULLISH TREND" in sig1: return 8
        if "BULLISH TREND" in sig4: return 9
        return 10

    df["_Priority"] = df.apply(priority, axis=1)
    df = df.sort_values("_Priority").drop(columns=["_Priority"])

    # 1HR alerts retain the original independent behavior.
    current_1hr = {
        row["Ticker"]: row["1HR Signal"] for _, row in df.iterrows()
        if ("BULLISH BREAKOUT" in row["1HR Signal"] or
            "BEARISH BREAKDOWN" in row["1HR Signal"])
    }
    if "previous_discord_signals" not in st.session_state:
        st.session_state["previous_discord_signals"] = current_1hr.copy()
    else:
        previous = st.session_state["previous_discord_signals"]
        for ticker, signal in current_1hr.items():
            if previous.get(ticker) != signal:
                r = df.loc[df["Ticker"] == ticker].iloc[0]
                emoji = "🟢🚀" if "BULLISH" in signal else "🔴🐋"
                message = (
                    "⛄🦈 **SNOWMAN SHARK FINDER** 🦈⛄\n"
                    f"{emoji} **1HR {signal} ALERT**\n"
                    f"**TICKER:** {ticker}\n"
                    f"**PRICE:** ${r['Price']}\n"
                    f"**ENTRY:** ${r['1HR Entry']} | **TRIGGER:** ${r['1HR Trigger']}\n"
                    f"**STOP:** ${r['1HR Stop']} | **TARGET 1:** ${r['1HR Target 1']} "
                    f"| **TARGET 2:** ${r['1HR Target 2']}\n"
                    f"**2HR:** {r['2HR Trend']}\n**DAILY:** {r['Daily Trend']}\n"
                    f"**SWING:** {r['🎯 SWING SIGNAL']}"
                )
                send_discord_alert(message)
        st.session_state["previous_discord_signals"] = current_1hr.copy()

    # 4HR test alerts are separate and disabled until owner enables them.
    st.subheader("🧪 4HR Test Alert Settings")
    enable_4hr_alerts = False
    if st.session_state.get("owner_authenticated", False):
        enable_4hr_alerts = st.checkbox(
            "Enable independent 4HR TEST breakout/breakdown Discord alerts",
            value=False,
            key="enable_4hr_test_alerts"
        )
    else:
        st.caption("4HR test alerts are disabled. Owner login is required to enable them.")

    current_4hr = {
        row["Ticker"]: row["4HR Signal"] for _, row in df.iterrows()
        if ("BULLISH BREAKOUT" in row["4HR Signal"] or
            "BEARISH BREAKDOWN" in row["4HR Signal"])
    }
    if "previous_4hr_test_signals" not in st.session_state:
        st.session_state["previous_4hr_test_signals"] = current_4hr.copy()
    elif enable_4hr_alerts:
        previous4 = st.session_state["previous_4hr_test_signals"]
        for ticker, signal in current_4hr.items():
            if previous4.get(ticker) != signal:
                r = df.loc[df["Ticker"] == ticker].iloc[0]
                emoji = "🟢🚀" if "BULLISH" in signal else "🔴🐋"
                message = (
                    "🧪 **4HR TEST ALERT — NOT A LIVE SCREENER ALERT** 🧪\n"
                    "⛄🦈 **SNOWMAN SHARK FINDER** 🦈⛄\n"
                    f"{emoji} **4HR {signal}**\n"
                    f"**TICKER:** {ticker}\n**PRICE:** ${r['Price']}\n"
                    f"**4HR ENTRY:** ${r['4HR Entry']} | **TRIGGER:** ${r['4HR Trigger']}\n"
                    f"**4HR STOP:** ${r['4HR Stop']} | **TARGET 1:** ${r['4HR Target 1']} "
                    f"| **TARGET 2:** ${r['4HR Target 2']}\n"
                    f"**1HR:** {r['1HR Signal']}\n**2HR:** {r['2HR Trend']}\n"
                    f"**DAILY:** {r['Daily Trend']}"
                )
                send_discord_alert(message)
        st.session_state["previous_4hr_test_signals"] = current_4hr.copy()
    else:
        # Keep the baseline current while disabled, avoiding a burst of stale alerts.
        st.session_state["previous_4hr_test_signals"] = current_4hr.copy()

    # TABLE COLORS — preserve the original 1HR signal colors.
    def style_table(dataframe):
        styles = pd.DataFrame("", index=dataframe.index, columns=dataframe.columns)
        for idx, row in dataframe.iterrows():
            swing = str(row["🎯 SWING SIGNAL"])
            if "BEARISH SWING WATCH" in swing:
                styles.loc[idx, :] = "background-color: #f8d7da; color: #212529"
            elif "BULLISH SWING WATCH" in swing:
                styles.loc[idx, :] = "background-color: #d1e7dd; color: #212529"

            for col, signal_col in [("1HR Signal", "1HR Signal"), ("4HR Signal", "4HR Signal")]:
                signal = str(row[signal_col])
                if "BULLISH BREAKOUT" in signal:
                    styles.loc[idx, col] = "background-color: #198754; color: white; font-weight: bold"
                elif "BULLISH TREND" in signal:
                    styles.loc[idx, col] = "background-color: #0d6efd; color: white; font-weight: bold"
                elif "BEARISH TREND" in signal:
                    styles.loc[idx, col] = "background-color: #fd7e14; color: black; font-weight: bold"
                elif "BEARISH BREAKDOWN" in signal:
                    styles.loc[idx, col] = "background-color: #dc3545; color: white; font-weight: bold"
                elif "NO SIGNAL" in signal:
                    styles.loc[idx, col] = "background-color: #e9ecef; color: black"

            for col in ("2HR Trend", "4HR Trend", "Daily Trend"):
                value = str(row[col])
                if "BULLISH CONTINUATION" in value:
                    styles.loc[idx, col] = "background-color: #0d6efd; color: white; font-weight: bold"
                elif "BEARISH CONTINUATION" in value:
                    styles.loc[idx, col] = "background-color: #fd7e14; color: black; font-weight: bold"
                elif "MIXED" in value:
                    styles.loc[idx, col] = "background-color: #fff3cd; color: black"
                elif "INSUFFICIENT DATA" in value:
                    styles.loc[idx, col] = "background-color: #e9ecef; color: black"

            if "BEARISH SWING WATCH" in swing:
                styles.loc[idx, "🎯 SWING SIGNAL"] = "background-color: #dc3545; color: white; font-weight: bold"
            elif "BULLISH SWING WATCH" in swing:
                styles.loc[idx, "🎯 SWING SIGNAL"] = "background-color: #198754; color: white; font-weight: bold"
            elif "WAIT" in swing:
                styles.loc[idx, "🎯 SWING SIGNAL"] = "background-color: #fff3cd; color: black"
        return styles

    st.subheader("📊 Live Screener Results — 4HR Test")
    if view_mode == "🖥️ Computer Full":
        st.dataframe(df.style.apply(style_table, axis=None), use_container_width=True, hide_index=True)
    else:
        chosen = st.selectbox("Ticker details", df["Ticker"].tolist(), key="compact_ticker")
        compact = df.loc[df["Ticker"] == chosen].iloc[0]
        st.metric("Last Price", f"${compact['Price']}")
        st.dataframe(pd.DataFrame([
            ["1HR", compact["1HR Signal"], compact["1HR Entry"], compact["1HR Stop"], compact["1HR Target 1"], compact["1HR Target 2"]],
            ["2HR", compact["2HR Trend"], None, None, None, None],
            ["4HR", compact["4HR Signal"], compact["4HR Entry"], compact["4HR Stop"], compact["4HR Target 1"], compact["4HR Target 2"]],
            ["Daily", compact["Daily Trend"], None, None, None, None],
            ["Swing", compact["🎯 SWING SIGNAL"], None, None, None, None],
        ], columns=["Timeframe", "Signal", "Entry", "Stop", "Target 1", "Target 2"]), use_container_width=True, hide_index=True)
        st.write(f"**1HR A+ Score:** {compact['1HR A+ Score']}/100 — {compact['1HR Squeeze Status']} — {compact['1HR Squeeze Direction']}")
        st.write(f"**4HR A+ Score:** {compact['4HR A+ Score']}/100 — {compact['4HR Squeeze Status']} — {compact['4HR Squeeze Direction']}")

    st.subheader("🎯 Signal Summary")
    metrics = st.columns(6)
    metrics[0].metric("1HR Bullish", int(df["1HR Signal"].str.contains("BULLISH").sum()))
    metrics[1].metric("1HR Bearish", int(df["1HR Signal"].str.contains("BEARISH").sum()))
    metrics[2].metric("4HR Bullish", int(df["4HR Signal"].str.contains("BULLISH").sum()))
    metrics[3].metric("4HR Bearish", int(df["4HR Signal"].str.contains("BEARISH").sum()))
    metrics[4].metric("Bullish Swing", int(df["🎯 SWING SIGNAL"].str.contains("BULLISH SWING WATCH").sum()))
    metrics[5].metric("Bearish Swing", int(df["🎯 SWING SIGNAL"].str.contains("BEARISH SWING WATCH").sum()))

    st.info(
        "Technical screening signals are not guaranteed entries or predictions. "
        "Confirm price action and manage risk. 4HR columns and alerts are test-only."
    )
else:
    st.warning("No stock data returned. Check your connection and ticker symbols.")

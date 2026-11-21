import datetime
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

EXCHANGES = ["India (NSE)"]


def render_sidebar():
    st.sidebar.header("1. Asset Selection")
    exchange = st.sidebar.selectbox("Exchange", EXCHANGES)

    ticker_input = st.sidebar.text_input("Tickers (comma separated)", "RUBICON, RUSTOMJEE")
    tickers = [t.strip().upper() for t in ticker_input.split(",") if t.strip()]
    st.sidebar.caption(f"**{len(tickers)}** stocks entered")

    st.sidebar.header("Date Range")
    default_start = datetime.date(2005, 1, 1)
    start_date = st.sidebar.date_input("From Date", default_start)
    end_date = st.sidebar.date_input("To Date", datetime.date.today())

    execute_data = st.sidebar.button("📊 Fetch Data", use_container_width=True)

    st.sidebar.header("2. Strategy Selection")
    strategy_label = st.sidebar.selectbox("Strategy", ["SMA_9 Crossover", "Listing Month Breakout"])

    st.sidebar.markdown("**Rules:**")
    if strategy_label == "SMA_9 Crossover":
        st.sidebar.info(
            "If the price closes above 9-day SMA, **BUY**.\n"
            "If it closes below 9-day SMA, **SELL**."
        )
    else:
        st.sidebar.info(
            "**BUY:** Close > Listing Month High. Limit entry next day at 5% zone.\n"
            "**SELL:** Target 50% Profit OR Stop Loss (Close < Listing Month High) OR Trailing Exit (SMA9 < SMA50 & >25% Profit)."
        )

    execute_strat = st.sidebar.button("▶️ Execute Strategy", use_container_width=True)
    automate_trade = st.sidebar.button("⚙️ Automate Trade Setup", use_container_width=True)

    return exchange, tickers, start_date, end_date, execute_data, strategy_label, execute_strat, automate_trade


def render_market_data_section(ohlcv_records: list[dict], ticker_symbol: str):
    st.subheader(f"📊 Historical Data ({ticker_symbol}) - {len(ohlcv_records)} records")
    if not ohlcv_records:
        st.warning("No data found for the given ticker.")
        return

    df = pd.DataFrame(ohlcv_records)
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=df["Date"], y=df["Close"], mode="lines", name="Close"))
    if "SMA_9" in df.columns:
        fig.add_trace(go.Scatter(x=df["Date"], y=df["SMA_9"], mode="lines", name="SMA 9"))
    if "SMA_50" in df.columns:
        fig.add_trace(go.Scatter(x=df["Date"], y=df["SMA_50"], mode="lines", name="SMA 50"))
    fig.update_layout(height=360, margin=dict(l=10, r=10, t=25, b=10), xaxis_title="Date", yaxis_title="Price (₹)")
    st.plotly_chart(fig, use_container_width=True)
    st.dataframe(df, use_container_width=True, hide_index=True)

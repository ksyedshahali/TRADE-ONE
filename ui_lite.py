import streamlit as st
import pandas as pd
from exchange_lite import EXCHANGE_SUFFIXES

def render_sidebar():
    st.sidebar.header("1. Asset Selection")
    exchange = st.sidebar.selectbox("Exchange", list(EXCHANGE_SUFFIXES.keys()))
    
    # Custom Ticker Input
    ticker_input = st.sidebar.text_input("Tickers (comma separated)", "RUBICON, RUSTOMJEE")
    tickers = [t.strip().upper() for t in ticker_input.split(",") if t.strip()]
    st.sidebar.caption(f"**{len(tickers)}** stocks entered")
    
    # Date Range Selection
    import datetime
    st.sidebar.header("Date Range")
    default_start = datetime.date(2005, 1, 1)
    start_date = st.sidebar.date_input("From Date", default_start)
    end_date = st.sidebar.date_input("To Date", datetime.date.today())
    
    execute = st.sidebar.button("📊 Fetch Data", width="stretch")
    
    st.sidebar.header("2. Strategy Selection")
    strategy_name = st.sidebar.selectbox("Strategy", ["SMA_9 Crossover", "Listing Month Breakout"])
    
    st.sidebar.markdown("**Rules:**")
    if strategy_name == "SMA_9 Crossover":
        st.sidebar.info("If the price closes above 9-day SMA, **BUY**.\nIf it closes below 9-day SMA, **SELL**.")
    else:
        st.sidebar.info("**BUY:** Close > Listing Month High. Limit entry next day at 5% zone.\n**SELL:** Close < Listing Month High OR Target 50% Profit OR (SMA9 < SMA50 & >50% Profit).")
    
    execute_strat = st.sidebar.button("▶️ Execute Strategy", width="stretch")
    automate_trade = st.sidebar.button("⚙️ Automate Trade Setup", width="stretch")
    
    return exchange, tickers, start_date, end_date, execute, strategy_name, execute_strat, automate_trade

def render_dashboard(df, ticker_symbol):
    st.subheader(f"📊 Historical Data ({ticker_symbol}) - {len(df)} records")
    if not df.empty:
        st.dataframe(df, width="stretch")
    else:
        st.warning("No data found for the given ticker.")
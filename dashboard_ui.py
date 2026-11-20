import streamlit as st
import requests
import pandas as pd

from ui_lite import render_sidebar, render_dashboard
from indicators_lite import add_sma
from engine_lite import run_backtest
from strategies_lite import apply_sma_strategy, add_listing_month_strategy_features
from market_data_lite import get_historical_data

API_URL = "http://127.0.0.1:8000"

def render_automate_trade_view(headers):
    # Main area components
    st.header("Automate Trade Setup ⚙️")
    
    if "kite_connected" not in st.session_state:
        status_res = requests.get(f"{API_URL}/broker/status", headers=headers)
        if status_res.status_code == 200 and status_res.json().get("connected"):
            st.session_state.kite_connected = True
        else:
            st.session_state.kite_connected = False

    kite_connected = st.session_state.get("kite_connected", False)
    
    if kite_connected:
        fund_res = requests.get(f"{API_URL}/broker/funds", headers=headers)
        if fund_res.status_code == 200:
            funds = fund_res.json()
            st.info(f"💰 **Available Cash:** ₹{funds['cash']:,.2f} &nbsp;&nbsp;|&nbsp;&nbsp; 🏦 **Net Margin:** ₹{funds['net_margin']:,.2f}")
        else:
            err_detail = fund_res.json().get('detail', '')
            err_lower = err_detail.lower()
            if "api_key" in err_lower or "access_token" in err_lower or "expired" in err_lower or "invalid" in err_lower or "token" in err_lower:
                st.warning("Your Kite session has expired or is invalid. Please log in again.")
                st.session_state.kite_connected = False
                st.rerun()
            else:
                st.error(f"Failed to fetch funds: {err_detail}")
            
    if st.button("⬅️ Back to Dashboard"):
        st.session_state.current_view = "dashboard"
        st.rerun()

    # Sidebar components for Automate View
    st.sidebar.header("🔌 Broker Integration")
    st.sidebar.markdown("Authenticate with Kite to place orders.")
    
    if "request_token" in st.query_params:
        auto_token = st.query_params["request_token"]
        token_res = requests.post(f"{API_URL}/broker/set-token", json={"request_token": auto_token}, headers=headers)
        if token_res.status_code == 200:
            st.sidebar.success("✅ Connected to Kite!")
            kite_connected = True
            st.session_state.kite_connected = True
        else:
            err_msg = token_res.json().get('detail', 'Unknown error')
            st.sidebar.error(f"Failed to connect: {err_msg}")
        st.query_params.clear()
    
    if kite_connected:
        st.sidebar.success("✅ Kite is connected and ready for trading!")
    else:
        try:
            login_url_res = requests.get(f"{API_URL}/broker/login-url")
            if login_url_res.status_code == 200:
                login_url = login_url_res.json().get("login_url", "#")
                st.sidebar.markdown(f"### 👉 [**Login to Kite**]({login_url})")
        except Exception:
            st.sidebar.error("Broker backend not available.")
            
        req_token = st.sidebar.text_input("Paste `request_token`:")
        if st.sidebar.button("Connect Account"):
            token_res = requests.post(f"{API_URL}/broker/set-token", json={"request_token": req_token}, headers=headers)
            if token_res.status_code == 200:
                st.sidebar.success("✅ Connected to Kite!")
                st.session_state.kite_connected = True
                st.rerun()
            else:
                err_msg = token_res.json().get('detail', 'Unknown error')
                st.sidebar.error(f"Failed to connect: {err_msg}")
            
    st.sidebar.divider()
    st.sidebar.subheader("📂 My Saved Strategies")
    strat_res = requests.get(f"{API_URL}/strategies", headers=headers)
    if strat_res.status_code == 200:
        strategies = strat_res.json()
        if strategies:
            df_strat = pd.DataFrame(strategies)
            def map_desc(name):
                if name == "SMA_9":
                    return "If price closes above 9-day SMA, BUY. Below, SELL."
                return name
                
            df_strat["Strategy Description"] = df_strat["StrategyName"].apply(map_desc)
            df_display = df_strat[["StrategyName", "Strategy Description"]].drop_duplicates()
            
            st.sidebar.dataframe(df_display, width="stretch", hide_index=True)
        else:
            st.sidebar.info("You haven't saved any strategies yet.")
    else:
        st.sidebar.error("Failed to load saved strategies.")
        
    st.sidebar.divider()
    st.sidebar.subheader("🔍 Scanner")
    scanner_stocks = st.sidebar.multiselect("Select Stocks", ["RUBICON", "RUSTOMJEE"], default=["RUBICON", "RUSTOMJEE"])
    
    run_scanner = st.sidebar.button("Run Scanner", type="primary")

    # When the user runs the scanner, results appear in the main content area
    if run_scanner:
        st.divider()
        with st.spinner("Scanning stocks..."):
            buy_candidates = []
            for s in scanner_stocks:
                df_scan = get_historical_data(s)
                if not df_scan.empty:
                    df_scan = add_sma(df_scan, window=9)
                    latest_close = df_scan['Close'].iloc[-1]
                    latest_sma = df_scan['SMA_9'].iloc[-1]
                    if latest_close > latest_sma:
                        buy_candidates.append({"Stock": s, "Close": latest_close, "SMA_9": latest_sma})
        
        st.subheader("✅ Filtered Results & Auto-Execution")
        if buy_candidates:
            for cand in buy_candidates:
                st.success(f"**{cand['Stock']}** meets the BUY criteria (Close: {cand['Close']:.2f} > SMA_9: {cand['SMA_9']:.2f})")
                
                if "token" not in st.session_state or not st.session_state.token:
                    st.error(f"Cannot auto-place order for {cand['Stock']}. Please connect your broker account first.")
                else:
                    algo_payload = {
                        "ticker": cand['Stock'],
                        "transaction_type": "BUY",
                        "quantity": 1,
                        "order_type": "LIMIT",
                        "variety": "AMO",
                        "price": float(cand['Close'])
                    }
                    algo_res = requests.post(f"{API_URL}/broker/order", json=algo_payload, headers=headers)
                    if algo_res.status_code == 200:
                        st.success(f"🚀 Auto-executed BUY (AMO, Limit) for {cand['Stock']}! Order ID: {algo_res.json().get('order_id')}")
                    else:
                        st.error(f"Failed to auto-execute {cand['Stock']}: {algo_res.json().get('detail')}")
                        
                import datetime
                trade_payload = {
                    "ticker": cand['Stock'],
                    "entry_date": datetime.datetime.now().strftime("%Y-%m-%d"),
                    "entry_price": float(cand['Close']),
                    "exit_date": "-",
                    "exit_price": "-",
                    "pnl": "-",
                    "bars_held": 0,
                    "order_status": "Pending (AMO)",
                    "status": "Strategy Triggered"
                }
                requests.post(f"{API_URL}/trades", json=trade_payload, headers=headers)
            
            st.divider()
        else:
            st.warning("No stocks meet the BUY criteria at this time.")
            
    # Render the historical strategy trigger status
    st.subheader("✅ Strategy Trigger Status (Historical)")
    trades_res = requests.get(f"{API_URL}/trades", headers=headers)
    if trades_res.status_code == 200:
        trades_data = trades_res.json()
        if trades_data:
            st.dataframe(pd.DataFrame(trades_data), width="stretch", hide_index=True)
        else:
            st.info("No strategy trades have been triggered yet.")
            
    # Show real live orders unconditionally if connected
    if kite_connected:
        st.subheader("📋 Live Order Status (Today)")
        orders_res = requests.get(f"{API_URL}/broker/orders", headers=headers)
        if orders_res.status_code == 200:
            orders_data = orders_res.json()
            if orders_data:
                df_orders = pd.DataFrame(orders_data)
                # Kite returns a lot of columns, we just want the essentials
                display_cols = ["order_id", "tradingsymbol", "transaction_type", "quantity", "price", "status", "order_type", "variety", "order_timestamp"]
                available_cols = [c for c in display_cols if c in df_orders.columns]
                st.dataframe(df_orders[available_cols] if available_cols else df_orders, width="stretch", hide_index=True)
            else:
                st.info("No orders placed today.")
        else:
            st.error(f"Failed to fetch live orders: {orders_res.json().get('detail')}")

def render_user_dashboard():
    headers = {"Authorization": f"Bearer {st.session_state.token}"}
    
    if "current_view" not in st.session_state:
        st.session_state.current_view = "dashboard"
        
    if st.session_state.current_view == "automate":
        render_automate_trade_view(headers)
    else:
        if "kite_connected" not in st.session_state:
            status_res = requests.get(f"{API_URL}/broker/status", headers=headers)
            if status_res.status_code == 200 and status_res.json().get("connected"):
                st.session_state.kite_connected = True
            else:
                st.session_state.kite_connected = False

        if st.session_state.get("kite_connected", False):
            fund_res = requests.get(f"{API_URL}/broker/funds", headers=headers)
            if fund_res.status_code == 200:
                funds = fund_res.json()
                st.info(f"💰 **Available Cash:** ₹{funds['cash']:,.2f} &nbsp;&nbsp;|&nbsp;&nbsp; 🏦 **Net Margin:** ₹{funds['net_margin']:,.2f}")
            else:
                err_detail = fund_res.json().get('detail', '')
                err_lower = err_detail.lower()
                if "api_key" in err_lower or "access_token" in err_lower or "expired" in err_lower or "invalid" in err_lower or "token" in err_lower:
                    st.session_state.kite_connected = False
                
        # We only render the standard sidebar if we are in the main dashboard view
        exchange, tickers, start_date, end_date, execute, strategy_name, execute_strat, automate_trade = render_sidebar()
        
        if automate_trade:
            st.session_state.current_view = "automate"
            st.rerun()
            
        col1, col2, _ = st.columns([1, 1, 6])
        with col1:
            if st.button("Logout"):
                st.session_state.token = None
                st.rerun()
        with col2:
            if st.button("Save Strategy", type="primary"):
                for ticker in tickers:
                    save_name = "SMA_9" if strategy_name == "SMA_9 Crossover" else "Listing_Month"
                    payload = {"ticker": ticker, "strategy_name": save_name}
                    resp = requests.post(f"{API_URL}/strategies", json=payload, headers=headers)
                    if resp.status_code == 200:
                        st.success(f"Strategy {save_name} for {ticker} saved successfully!")
                    else:
                        st.error(f"Failed to save strategy for {ticker}.")
                    
        if execute or execute_strat:
            if not tickers:
                st.warning("Please select at least one ticker.")
            else:
                import concurrent.futures
                
                def process_ticker(ticker):
                    df_full = get_historical_data(ticker, end_date=end_date)
                    df = pd.DataFrame()
                    results = None
                    if not df_full.empty:
                        if strategy_name == "SMA_9 Crossover":
                            df_full = add_sma(df_full, window=9)
                            df_full = apply_sma_strategy(df_full, sma_col="SMA_9")
                        elif strategy_name == "Listing Month Breakout":
                            df_full = add_listing_month_strategy_features(df_full)
                            
                        # Slice down to the user's requested date range safely
                        df = df_full[(df_full.index >= start_date) & (df_full.index <= end_date)].copy()
                        
                        if execute_strat and not df.empty:
                            engine_strategy = "SMA_9" if strategy_name == "SMA_9 Crossover" else "Listing_Month"
                            results = run_backtest(df, ticker, engine_strategy)
                    return ticker, df, results
                
                with st.spinner(f"Processing {len(tickers)} tickers concurrently..."):
                    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
                        future_to_ticker = {executor.submit(process_ticker, t): t for t in tickers}
                        all_results = []
                        for future in concurrent.futures.as_completed(future_to_ticker):
                            all_results.append(future.result())
                
                # Sort results to maintain the order the user inputted them
                all_results_dict = {res[0]: res for res in all_results}
                
                successful_fetches = sum(1 for res in all_results if not res[1].empty)
                st.success(f"Successfully fetched data for **{successful_fetches} out of {len(tickers)}** stocks.")
                
                for ticker in tickers:
                    if ticker not in all_results_dict:
                        continue
                    _, df, results = all_results_dict[ticker]
                    
                    st.markdown(f"## 📈 Analysis for **{ticker}**")
                    
                    if execute_strat and not df.empty:
                        st.subheader(f"Strategy Execution Results: {ticker}")
                        if results and results.get('trades'):
                            col_a, col_b, col_c, col_d = st.columns(4)
                            col_a.metric("Total Executed Trades", f"{results['total_trades']}")
                            col_b.metric("Win Rate", f"{results['win_rate']:.1f}%")
                            col_c.metric("Cumulative Net P&L", f"{results['cumulative_pnl']:.2f}%")
                            col_d.metric("Best Trade", f"{results['best_trade']:.2f}%")
                            
                            with st.expander(f"View Trade Ledger for {ticker}"):
                                trades_df = pd.DataFrame(results['trades'])
                                st.dataframe(trades_df, width="stretch", hide_index=True)
                        else:
                            st.warning(f"No trades executed based on this strategy for {ticker}.")
                    
                    if execute:
                        render_dashboard(df, ticker)
                        
                    st.divider()

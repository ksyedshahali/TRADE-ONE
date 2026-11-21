import pandas as pd
import streamlit as st
import api_client
from ui_components import render_market_data_section, render_sidebar
from ai_analyst_ui import render_ai_analyst


def _render_broker_funds_banner(token: str):
    if "kite_connected" not in st.session_state:
        status_res = api_client.get("/api/broker/status", token=token)
        st.session_state.kite_connected = (
            status_res.status_code == 200 and status_res.json().get("connected", False)
        )

    if st.session_state.get("kite_connected", False):
        fund_res = api_client.get("/api/broker/funds", token=token)
        if fund_res.status_code == 200:
            funds = fund_res.json()
            st.info(
                f"💰 **Available Cash:** ₹{funds['cash']:,.2f} &nbsp;&nbsp;|&nbsp;&nbsp; "
                f"🏦 **Net Margin:** ₹{funds['net_margin']:,.2f}"
            )
        else:
            err_detail = fund_res.json().get("detail", "")
            err_lower = err_detail.lower()
            if any(k in err_lower for k in ("api_key", "access_token", "expired", "invalid", "token")):
                st.warning("Your Kite session has expired or is invalid. Please reconnect.")
                st.session_state.kite_connected = False
            else:
                st.error(f"Failed to fetch funds: {err_detail}")


def render_automate_trade_view(token: str):
    st.header("Automate Trade Setup ⚙️")
    _render_broker_funds_banner(token)

    if st.button("⬅️ Back to Dashboard"):
        st.session_state.current_view = "dashboard"
        st.rerun()

    st.sidebar.header("🔌 Broker Integration")
    st.sidebar.markdown("Authenticate with Zerodha Kite to place orders.")

    if "request_token" in st.query_params:
        auto_token = st.query_params["request_token"]
        token_res = api_client.post("/api/broker/set-token", token=token, json={"request_token": auto_token})
        if token_res.status_code == 200:
            st.sidebar.success("✅ Connected to Kite!")
            st.session_state.kite_connected = True
        else:
            st.sidebar.error(f"Failed to connect: {token_res.json().get('detail', 'Unknown error')}")
        st.query_params.clear()

    if st.session_state.get("kite_connected", False):
        st.sidebar.success("✅ Kite is connected and ready for trading!")
    else:
        try:
            login_url_res = api_client.get("/api/broker/login-url")
            if login_url_res.status_code == 200:
                login_url = login_url_res.json().get("login_url", "#")
                st.sidebar.markdown(f"### 👉 [**Login to Kite**]({login_url})")
            else:
                st.sidebar.warning(login_url_res.json().get("detail", "Kite API key not configured."))
        except Exception:
            st.sidebar.error("Broker service unavailable.")

        req_token = st.sidebar.text_input("Paste `request_token`:")
        if st.sidebar.button("Connect Account"):
            token_res = api_client.post("/api/broker/set-token", token=token, json={"request_token": req_token})
            if token_res.status_code == 200:
                st.sidebar.success("✅ Connected to Kite!")
                st.session_state.kite_connected = True
                st.rerun()
            else:
                st.sidebar.error(f"Failed to connect: {token_res.json().get('detail', 'Unknown error')}")

    # Saved Strategies with working Delete buttons
    st.sidebar.divider()
    st.sidebar.subheader("📂 My Saved Strategies")
    strat_res = api_client.get("/api/strategies", token=token)
    if strat_res.status_code == 200:
        strategies = strat_res.json()
        if strategies:
            for s in strategies:
                c1, c2 = st.sidebar.columns([4, 1])
                c1.markdown(f"**{s['Ticker']}** — `{s['StrategyName']}`")
                if c2.button("🗑️", key=f"del_strat_{s['StrategyID']}", help="Delete saved strategy"):
                    del_r = api_client.delete(f"/api/strategies/{s['StrategyID']}", token=token)
                    if del_r.status_code == 200:
                        st.rerun()
        else:
            st.sidebar.info("No saved strategies yet.")
    else:
        st.sidebar.error("Failed to load saved strategies.")

    # Scanner (executes via Gateway Orchestrator -> Engine -> Broker -> Ledger)
    st.sidebar.divider()
    st.sidebar.subheader("🔍 Scanner")
    scanner_stocks = st.sidebar.multiselect("Select Stocks", ["RUBICON", "RUSTOMJEE"], default=["RUBICON", "RUSTOMJEE"])
    auto_exec = st.sidebar.checkbox("Auto-place AMO Limit BUY if connected", value=True)
    run_scanner = st.sidebar.button("Run Scanner", type="primary")

    if run_scanner and scanner_stocks:
        st.divider()
        with st.spinner("Scanning stocks via Engine Service..."):
            orch_res = api_client.post(
                "/api/orchestrator/scan-and-execute",
                token=token,
                json={"tickers": scanner_stocks, "window": 9, "auto_execute": auto_exec, "quantity": 1, "variety": "AMO"},
            )
        if orch_res.status_code == 200:
            data = orch_res.json()
            candidates = data.get("buy_candidates", [])
            executions = {e["ticker"]: e for e in data.get("executions", [])}

            st.subheader("✅ Filtered Results & Execution")
            if candidates:
                for cand in candidates:
                    t = cand["ticker"]
                    st.success(f"**{t}** meets BUY criteria (Close: ₹{cand['close']:.2f} > SMA_9: ₹{cand['sma']:.2f})")
                    ex = executions.get(t, {})
                    if ex.get("executed"):
                        st.success(f"🚀 Order placed via Kite! Order ID: `{ex.get('order_id')}`")
                    else:
                        st.warning(f"Order not placed: {ex.get('reason', 'Skipped')}")
            else:
                st.warning("No stocks meet the BUY criteria at this time.")
        else:
            st.error(f"Scanner failed: {orch_res.json().get('detail', 'Unknown error')}")

    # Historical Strategy Trigger Ledger
    st.subheader("✅ Strategy Trigger Ledger (Confirmed Orders)")
    trades_res = api_client.get("/api/trades", token=token)
    if trades_res.status_code == 200:
        trades_data = trades_res.json()
        if trades_data:
            st.dataframe(pd.DataFrame(trades_data), use_container_width=True, hide_index=True)
        else:
            st.info("No confirmed strategy trades logged yet.")

    if st.session_state.get("kite_connected", False):
        st.subheader("📋 Live Broker Orders (Today)")
        orders_res = api_client.get("/api/broker/orders", token=token)
        if orders_res.status_code == 200:
            orders_data = orders_res.json()
            if orders_data:
                df_orders = pd.DataFrame(orders_data)
                display_cols = [
                    "order_id", "tradingsymbol", "transaction_type", "quantity",
                    "price", "status", "order_type", "variety", "order_timestamp",
                ]
                available = [c for c in display_cols if c in df_orders.columns]
                st.dataframe(df_orders[available] if available else df_orders, use_container_width=True, hide_index=True)
            else:
                st.info("No orders placed today.")
        else:
            st.error(f"Failed to fetch live orders: {orders_res.json().get('detail')}")


def render_user_dashboard():
    token = st.session_state.token
    if "current_view" not in st.session_state:
        st.session_state.current_view = "dashboard"

    # Auto-route to Automate view if returning from Zerodha Kite OAuth callback
    if "request_token" in st.query_params:
        st.session_state.current_view = "automate"

    if st.session_state.get("current_view") == "automate":
        render_automate_trade_view(token)
        return

    if st.session_state.get("current_view") == "ai_analyst":
        st.session_state.show_ai_panel = True
        st.session_state.current_view = "dashboard"
        st.rerun()

    _render_broker_funds_banner(token)

    exchange, tickers, start_date, end_date, execute_data, strategy_label, execute_strat, automate_trade = render_sidebar()

    if automate_trade:
        st.session_state.current_view = "automate"
        st.rerun()

    if st.sidebar.button("🤖 AI Analyst", width="stretch"):
        st.session_state.show_ai_panel = not st.session_state.get("show_ai_panel", False)
        st.rerun()

    engine_strategy = "SMA_9" if strategy_label == "SMA_9 Crossover" else "Listing_Month"

    col1, col2, _ = st.columns([1, 1, 6])
    with col1:
        if st.button("Logout"):
            st.session_state.clear()
            st.rerun()
    with col2:
        if st.button("Save Strategy", type="primary"):
            for ticker in tickers:
                resp = api_client.post(
                    "/api/strategies",
                    token=token,
                    json={"ticker": ticker, "strategy_name": engine_strategy},
                )
                if resp.status_code in (200, 201):
                    st.success(f"Saved {engine_strategy} for {ticker}!")
                else:
                    st.error(f"Failed to save strategy for {ticker}.")

    if execute_data or execute_strat:
        if not tickers:
            st.warning("Please select at least one ticker.")
            return

        with st.spinner(f"Running backend engine for {len(tickers)} tickers..."):
            res = api_client.post(
                "/api/engine/backtest",
                token=token,
                json={
                    "tickers": tickers,
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                    "strategy_name": engine_strategy,
                    "include_ohlcv": execute_data,
                },
            )

        if res.status_code != 200:
            st.error(f"Engine error: {res.json().get('detail', 'Unknown error')}")
            return

        payload = res.json()
        st.success(
            f"Successfully processed **{payload['successful_count']} out of {payload['requested_count']}** stocks via Engine Service."
        )

        for item in payload.get("items", []):
            ticker = item["ticker"]
            st.markdown(f"## 📈 Analysis for **{ticker}**")

            if execute_strat and item["data_found"]:
                results = item.get("results") or {}
                st.subheader(f"Strategy Execution Results: {ticker}")
                if results.get("trades"):
                    c1, c2, c3, c4, c5 = st.columns(5)
                    c1.metric("Total Trades", f"{results['total_trades']}")
                    c2.metric("Win Rate", f"{results['win_rate']:.1f}%")
                    c3.metric("Cumulative P&L", f"{results['cumulative_pnl']:.2f}%")
                    c4.metric("Max Drawdown", f"{results['max_drawdown']:.2f}%")
                    c5.metric("Sharpe Ratio", f"{results['sharpe_ratio']:.2f}")

                    with st.expander(f"View Trade Ledger for {ticker}"):
                        st.dataframe(pd.DataFrame(results["trades"]), use_container_width=True, hide_index=True)
                else:
                    st.warning(f"No trades executed based on this strategy for {ticker}.")

            if execute_data:
                render_market_data_section(item.get("ohlcv", []), ticker)

            st.divider()

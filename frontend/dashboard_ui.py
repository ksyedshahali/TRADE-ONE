import pandas as pd
import streamlit as st
import api_client
from ui_components import render_dashboard, render_sidebar
from ticker_catalog import get_ticker_catalog
from ai_analyst_ui import render_ai_analyst
from bg_runner import get_bg_executor
from session_cookie import logout_user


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

    # Saved Strategies as a clean per-user dropdown
    st.sidebar.divider()
    st.sidebar.subheader("📂 My Saved Strategies")
    strat_res = api_client.get("/api/strategies", token=token)
    if strat_res.status_code == 200:
        strategies = strat_res.json()
        if strategies:
            strat_map = {
                f"{s['StrategyName']} (#{s['StrategyID']})": s
                for s in strategies
            }
            selected_label = st.sidebar.selectbox(
                "Select Saved Strategy",
                options=list(strat_map.keys()),
                key="saved_strategy_dropdown",
            )
            selected_strat = strat_map[selected_label]
            if selected_strat.get("BuyRule"):
                st.sidebar.caption(f"**BUY:** {selected_strat['BuyRule']}")
            if selected_strat.get("SellRule"):
                st.sidebar.caption(f"**SELL:** {selected_strat['SellRule']}")

            sc1, sc2 = st.sidebar.columns(2)
            if sc1.button("📥 Load Rules", width="stretch"):
                if selected_strat.get("BuyRule"):
                    st.session_state.buy_rule = selected_strat["BuyRule"]
                if selected_strat.get("SellRule"):
                    st.session_state.sell_rule = selected_strat["SellRule"]
                st.session_state.current_view = "dashboard"
                st.rerun()
            if sc2.button("🗑 Delete", width="stretch"):
                del_r = api_client.delete(f"/api/strategies/{selected_strat['StrategyID']}", token=token)
                if del_r.status_code == 200:
                    st.toast("Strategy deleted.", icon="🗑")
                    st.rerun()
        else:
            st.sidebar.info("No saved strategies yet.")
    elif strat_res.status_code == 401:
        st.sidebar.warning("Session expired. Please log out and log back in.")
    else:
        st.sidebar.error("Failed to load saved strategies.")

    # Scanner with full live autocomplete (fixes "No results" for TCS etc.)
    st.sidebar.divider()
    st.sidebar.subheader("🔍 Scanner")
    scanner_options = get_ticker_catalog()
    scanner_stocks = st.sidebar.multiselect(
        "Select Stocks",
        options=scanner_options,
        default=[],
        placeholder="Type e.g. TCS, RELIANCE, INFY...",
        accept_new_options=True,
    )
    scanner_stocks = [t.strip().upper() for t in scanner_stocks if t.strip()]
    auto_exec = st.sidebar.checkbox("Auto-place AMO Limit BUY if connected", value=True)
    run_scanner = st.sidebar.button("Run Scanner", type="primary", width="stretch")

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
            st.dataframe(pd.DataFrame(trades_data), width="stretch", hide_index=True)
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
                st.dataframe(df_orders[available] if available else df_orders, width="stretch", hide_index=True)
            else:
                st.info("No orders placed today.")
        else:
            st.error(f"Failed to fetch live orders: {orders_res.json().get('detail')}")


@st.dialog("Save Strategy")
def _save_strategy_dialog(token: str, buy_rule: str, sell_rule: str):
    st.caption("Save these rules to your personal profile for quick access in Automate Trade Setup.")
    strat_name = st.text_input("Strategy Name", placeholder="e.g. Listing Month 50% Target")

    st.markdown("**BUY Rule**")
    st.code(buy_rule or "(empty)", language="text")
    st.markdown("**SELL Rule**")
    st.code(sell_rule or "(empty)", language="text")

    c1, c2 = st.columns(2)
    if c1.button("Save", type="primary", width="stretch"):
        if not strat_name.strip():
            st.warning("Please enter a strategy name.")
            return
        resp = api_client.post(
            "/api/strategies",
            token=token,
            json={
                "strategy_name": strat_name.strip(),
                "ticker": "PORTFOLIO",
                "buy_rule": buy_rule,
                "sell_rule": sell_rule,
            },
        )
        if resp.status_code in (200, 201):
            st.toast(f"Saved strategy '{strat_name.strip()}'!", icon="✅")
            st.rerun()
        elif resp.status_code == 401:
            st.error("Your session expired (401). Please log out and log back in.")
        else:
            try:
                err = resp.json().get("detail", resp.text)
            except Exception:
                err = resp.text
            st.error(f"Failed to save strategy: {err}")

    if c2.button("Cancel", width="stretch"):
        st.rerun()


def _worker_engine_backtest(token: str, request_body: dict) -> dict:
    try:
        res = api_client.post("/api/engine/backtest", token=token, json=request_body, timeout=120)
        if res.status_code != 200:
            try:
                detail = res.json().get("detail", "Unknown error")
            except Exception:
                detail = res.text
            return {"ok": False, "status": res.status_code, "error": detail}
        return {"ok": True, "payload": res.json()}
    except Exception as exc:
        return {"ok": False, "status": 500, "error": str(exc)}


@st.fragment(run_every=1.0)
def _poll_engine_job():
    job = st.session_state.get("engine_bg_job")
    if job is None:
        return
    fut = job["future"]
    if fut.done():
        st.session_state.pop("engine_bg_job", None)
        res = fut.result()
        if res["ok"]:
            st.session_state["last_engine_payload"] = res["payload"]
            st.session_state["last_view_mode"] = job["view_mode"]
            st.session_state["last_tf_label"] = job["tf_label"]
            st.session_state.pop("engine_bg_error", None)
        elif res.get("status") == 401:
            logout_user()
        else:
            st.session_state["engine_bg_error"] = f"Engine error: {res['error']}"
        st.rerun()
    else:
        st.info(f"⏳ {job['label']} (you can use the AI Analyst in parallel)")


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

    cfg = render_sidebar()

    if cfg["automate_trade"]:
        st.session_state.current_view = "automate"
        st.rerun()

    if st.sidebar.button("🤖 AI Analyst", width="stretch"):
        st.session_state.show_ai_panel = not st.session_state.get("show_ai_panel", False)
        st.rerun()

    col1, col2, _ = st.columns([1, 1, 6])
    with col1:
        if st.button("Logout"):
            logout_user()
    with col2:
        if st.button("Save Strategy", type="primary"):
            _save_strategy_dialog(token, cfg["buy_rule"], cfg["sell_rule"])

    if cfg["get_data"] or cfg["execute"]:
        if not cfg["tickers"]:
            st.warning("Please enter at least one ticker.")
        else:
            is_data_only = cfg["get_data"] and not cfg["execute"]
            request_body = {
                "tickers": cfg["tickers"],
                "start_date": cfg["start_date"].isoformat() if cfg["start_date"] else None,
                "end_date": cfg["end_date"].isoformat() if cfg["end_date"] else None,
                "strategy_name": "Custom",
                "include_ohlcv": is_data_only,
                "data_only": is_data_only,
                "market": cfg["market"],
                "interval": cfg["interval"],
                "from_listing": cfg["from_listing"],
                "buy_rule": cfg["buy_rule"],
                "sell_rule": cfg["sell_rule"],
                "allocation_strategy": cfg["allocation_strategy"],
                "total_capital": cfg["total_capital"],
                "fixed_limit": cfg["fixed_limit"],
            }
            action_label = "Fetching historical data" if is_data_only else "Running portfolio backtest"
            fut = get_bg_executor().submit(_worker_engine_backtest, token, request_body)
            st.session_state["engine_bg_job"] = {
                "future": fut,
                "label": f"{action_label} for {len(cfg['tickers'])} ticker(s)",
                "view_mode": "data" if is_data_only else "backtest",
                "tf_label": cfg["tf_label"],
            }
            st.session_state.pop("engine_bg_error", None)

    if st.session_state.get("engine_bg_job"):
        _poll_engine_job()

    if st.session_state.get("engine_bg_error"):
        st.error(st.session_state["engine_bg_error"])

    if "last_engine_payload" in st.session_state:
        payload = st.session_state["last_engine_payload"]
        view_mode = st.session_state.get("last_view_mode", "backtest")
        tf_label = st.session_state.get("last_tf_label", cfg["tf_label"])
        render_dashboard(
            items=payload.get("items", []),
            all_trades=payload.get("all_trades", []),
            summary=payload.get("portfolio_summary", {}),
            selected_tf_label=tf_label,
            view_mode=view_mode,
        )

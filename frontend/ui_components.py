import datetime
import json
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from ticker_catalog import get_ticker_catalog

MARKET_OPTIONS = {
    "India (NSE)": "NSE",
    "India (BSE)": "BSE",
}

TIMEFRAME_MAP = {
    "5 Minutes (Max 60d)": "5m",
    "15 Minutes (Max 60d)": "15m",
    "30 Minutes (Max 60d)": "30m",
    "1 Hour (Max 730d)": "1h",
    "1 Day (Daily)": "1d",
    "1 Week (Weekly)": "1wk",
    "1 Month (Monthly)": "1mo",
}

METRICS_LIST = [
    "Select...",
    "Close",
    "Open",
    "High",
    "Low",
    "Volume",
    "Listing Month High",
    "RSI(14)",
    "MACD_Line",
    "MACD_Signal",
    "MACD_Hist",
    "BB_Upper(20)",
    "BB_Lower(20)",
    "ATR(14)",
    "SMA(9)",
    "SMA(20)",
    "SMA(50)",
    "SMA(200)",
    "EMA(9)",
    "EMA(20)",
    "EMA(50)",
    "EMA(200)",
    "High(30)",
    "Profit %",
    "Loss %",
    "Days in Trade",
    "0",
    "10",
    "30",
    "50",
    "70",
    "100",
]

LOGIC_LIST = [
    "Select...",
    "Crosses Above",
    "Crosses Below",
    "Is Greater Than (>)",
    "Is Less Than (<)",
    "Is Greater Than Or Equal To (>=)",
    "Is Less Than Or Equal To (<=)",
    "Equals (==)",
    "AND",
    "OR",
    "Arm Limit Order (5% Zone) Tomorrow",
    "Lock Ticker on 50% Profit",
]

DEFAULT_BUY_RULE = (
    "Close Is Greater Than (>) Listing Month High AND Arm Limit Order (5% Zone) Tomorrow"
)
DEFAULT_SELL_RULE = (
    "Close Is Less Than (<) Listing Month High OR Lock Ticker on 50% Profit "
    "OR SMA(9) Crosses Below SMA(50) AND Profit % Is Greater Than (>) 50"
)


def _append_buy(dropdown_key: str):
    val = st.session_state[dropdown_key]
    if val != "Select...":
        current = st.session_state.buy_rule.strip()
        st.session_state.buy_rule = f"{current} {val}".strip()
        st.session_state[dropdown_key] = "Select..."


def _append_sell(dropdown_key: str):
    val = st.session_state[dropdown_key]
    if val != "Select...":
        current = st.session_state.sell_rule.strip()
        st.session_state.sell_rule = f"{current} {val}".strip()
        st.session_state[dropdown_key] = "Select..."


def _attach_rule_autocomplete():
    """Attaches lightweight IDE-style inline autocomplete to Buy/Sell text areas."""
    tokens = [
        t for t in (METRICS_LIST + LOGIC_LIST)
        if t != "Select..." and not t.isdigit()
    ]
    tokens_json = json.dumps(tokens)

    html = r"""
    <script>
    (function() {
      const win = window.parent;
      const doc = win.document;
      const TOKENS = __TOKENS_JSON__;
      const LABELS = new Set(["Buy Rule Text", "Sell Rule Text"]);

      let popup = doc.getElementById("t1-rule-ac");
      if (!popup) {
        popup = doc.createElement("div");
        popup.id = "t1-rule-ac";
        Object.assign(popup.style, {
          position: "fixed",
          display: "none",
          zIndex: "999999",
          background: "#1b1f2a",
          color: "#f0f2f6",
          border: "1px solid #3a4154",
          borderRadius: "8px",
          boxShadow: "0 10px 26px rgba(0,0,0,0.45)",
          maxHeight: "210px",
          overflowY: "auto",
          fontFamily: "system-ui, -apple-system, sans-serif",
          fontSize: "13px",
          padding: "4px",
          minWidth: "220px",
        });
        doc.body.appendChild(popup);
      }

      let activeTa = null;
      let matches = [];
      let activeIdx = 0;

      function hidePopup() {
        popup.style.display = "none";
        matches = [];
        activeIdx = 0;
      }

      function getWordRange(ta) {
        const pos = ta.selectionStart || 0;
        const before = ta.value.slice(0, pos);
        const m = before.match(/([A-Za-z0-9_%<>=\-]+)$/);
        if (!m) return null;
        return { start: pos - m[1].length, end: pos, query: m[1] };
      }

      function applySuggestion(token) {
        if (!activeTa) return;
        const range = getWordRange(activeTa);
        if (!range) return;

        const val = activeTa.value;
        const after = val.slice(range.end);
        const spacer = after.startsWith(" ") ? "" : " ";
        const newVal = val.slice(0, range.start) + token + spacer + after;
        const newPos = range.start + token.length + spacer.length;

        const setter = Object.getOwnPropertyDescriptor(
          win.HTMLTextAreaElement.prototype,
          "value"
        ).set;
        setter.call(activeTa, newVal);
        activeTa.dispatchEvent(new Event("input", { bubbles: true }));
        activeTa.focus();
        activeTa.setSelectionRange(newPos, newPos);
        hidePopup();
      }

      function renderPopup() {
        if (!activeTa || matches.length === 0) {
          hidePopup();
          return;
        }
        popup.innerHTML = "";
        matches.forEach((tok, idx) => {
          const item = doc.createElement("div");
          item.textContent = tok;
          Object.assign(item.style, {
            padding: "6px 10px",
            borderRadius: "5px",
            cursor: "pointer",
            background: idx === activeIdx ? "#2f6feb" : "transparent",
            color: idx === activeIdx ? "#ffffff" : "#e6edf3",
            whiteSpace: "nowrap",
            overflow: "hidden",
            textOverflow: "ellipsis",
          });
          item.addEventListener("mouseenter", () => {
            activeIdx = idx;
            renderPopup();
          });
          item.addEventListener("mousedown", (e) => {
            e.preventDefault();
            applySuggestion(tok);
          });
          popup.appendChild(item);
        });

        const rect = activeTa.getBoundingClientRect();
        popup.style.width = Math.max(rect.width, 220) + "px";
        popup.style.left = rect.left + "px";
        const spaceBelow = win.innerHeight - rect.bottom;
        if (spaceBelow < 180) {
          popup.style.top = "auto";
          popup.style.bottom = (win.innerHeight - rect.top + 6) + "px";
        } else {
          popup.style.bottom = "auto";
          popup.style.top = (rect.bottom + 6) + "px";
        }
        popup.style.display = "block";
      }

      function updateSuggestions(ta) {
        activeTa = ta;
        const range = getWordRange(ta);
        if (!range || range.query.length < 1) {
          hidePopup();
          return;
        }
        const q = range.query.toLowerCase();
        const starts = TOKENS.filter((t) => t.toLowerCase().startsWith(q));
        const contains = TOKENS.filter(
          (t) => !t.toLowerCase().startsWith(q) && t.toLowerCase().includes(q)
        );
        matches = starts.concat(contains).slice(0, 7);
        activeIdx = 0;
        renderPopup();
      }

      function bindTextareas() {
        const areas = doc.querySelectorAll("textarea");
        areas.forEach((ta) => {
          const label = ta.getAttribute("aria-label") || "";
          if (!LABELS.has(label) || ta.dataset.t1AcBound === "1") return;
          ta.dataset.t1AcBound = "1";

          ta.addEventListener("input", () => updateSuggestions(ta));
          ta.addEventListener("click", () => updateSuggestions(ta));
          ta.addEventListener("blur", () => setTimeout(hidePopup, 120));
          ta.addEventListener("keydown", (e) => {
            if (popup.style.display === "none" || matches.length === 0) return;
            if (e.key === "ArrowDown") {
              e.preventDefault();
              activeIdx = (activeIdx + 1) % matches.length;
              renderPopup();
            } else if (e.key === "ArrowUp") {
              e.preventDefault();
              activeIdx = (activeIdx - 1 + matches.length) % matches.length;
              renderPopup();
            } else if (e.key === "Tab" || e.key === "Enter") {
              e.preventDefault();
              applySuggestion(matches[activeIdx]);
            } else if (e.key === "Escape") {
              e.preventDefault();
              hidePopup();
            }
          });
        });
      }

      bindTextareas();
      if (!win.__t1RuleACObserver) {
        win.__t1RuleACObserver = new MutationObserver(bindTextareas);
        win.__t1RuleACObserver.observe(doc.body, { childList: true, subtree: true });
      }
    })();
    </script>
    """.replace("__TOKENS_JSON__", tokens_json)

    components.html(html, height=0)


def render_sidebar():
    if "buy_rule" not in st.session_state:
        st.session_state.buy_rule = DEFAULT_BUY_RULE
    if "sell_rule" not in st.session_state:
        st.session_state.sell_rule = DEFAULT_SELL_RULE

    # --- 1. ASSET & TIMEFRAME ---
    st.sidebar.header("1. Asset & Timeframe")
    market_label = st.sidebar.selectbox("Select Market:", list(MARKET_OPTIONS.keys()), index=0)
    market_code = MARKET_OPTIONS[market_label]

    ticker_options = get_ticker_catalog()
    selected_tickers = st.sidebar.multiselect(
        "Enter / Search Stock Ticker(s):",
        options=ticker_options,
        default=[],
        placeholder="Type e.g. TCS, RELIANCE, RUBICON...",
        accept_new_options=True,
    )
    tickers = [t.strip().upper() for t in selected_tickers if t.strip()]
    if tickers:
        st.sidebar.caption(f"📝 **{len(tickers)}** asset(s) selected")

    selected_tf_label = st.sidebar.selectbox("Timeframe:", list(TIMEFRAME_MAP.keys()), index=4)
    selected_interval = TIMEFRAME_MAP[selected_tf_label]

    st.sidebar.markdown("### Date Range")
    if selected_interval in {"5m", "15m", "30m", "1h"}:
        data_mode = st.sidebar.radio(
            "History to Load:",
            ["Custom Date Range"],
            help="Intraday timeframes cannot fetch data since IPO.",
        )
    else:
        data_mode = st.sidebar.radio("History to Load:", ["Custom Date Range", "All History (Since IPO)"])

    from_listing = data_mode == "All History (Since IPO)"
    today = datetime.date.today()
    min_date = datetime.date(1995, 1, 1)

    if selected_interval in {"5m", "15m", "30m"}:
        default_start = today - datetime.timedelta(days=59)
    elif selected_interval == "1h":
        default_start = today - datetime.timedelta(days=729)
    else:
        default_start = datetime.date(2005, 1, 1)

    if from_listing:
        start_date = None
        end_date = st.sidebar.date_input("To Date", value=today, min_value=min_date, max_value=today)
        invalid_date_range = False
    else:
        c_d1, c_d2 = st.sidebar.columns(2)
        with c_d1:
            start_date = st.date_input("From Date", value=default_start, min_value=min_date, max_value=today)
        with c_d2:
            end_date = st.date_input("To Date", value=today, min_value=min_date, max_value=today)
        invalid_date_range = start_date >= end_date
        if invalid_date_range:
            st.sidebar.error("From Date must be earlier than To Date.")

    get_data = st.sidebar.button("📥 Get Data", width="stretch", disabled=invalid_date_range)

    # --- 2. CAPITAL ALLOCATION ---
    st.sidebar.header("2. Capital Allocation")
    allocation_strategy = st.sidebar.selectbox(
        "Allocation Strategy:",
        ["Skip Capital Allocation", "Fixed Limit Per Stock", "Equal Split Across All Tickers"],
    )

    if allocation_strategy == "Skip Capital Allocation":
        total_capital = 0.0
        fixed_limit = 0.0
    else:
        total_capital = st.sidebar.number_input(
            "Total Starting Capital ():", min_value=0.0, value=100000.0, step=1000.0
        )
        if allocation_strategy == "Fixed Limit Per Stock":
            fixed_limit = st.sidebar.number_input(
                "Fixed Limit Per Stock ():", min_value=0.0, value=25000.0, step=500.0
            )
        else:
            fixed_limit = None

    # --- 3. DEFINE RULES ---
    st.sidebar.header("3. Define Rules")

    st.sidebar.markdown("### 🟢 BUY Strategy")
    b_col1, b_col2 = st.sidebar.columns(2)
    with b_col1:
        st.selectbox("Add Metric", METRICS_LIST, key="b_metric", on_change=_append_buy, args=("b_metric",))
    with b_col2:
        st.selectbox("Add Logic", LOGIC_LIST, key="b_logic", on_change=_append_buy, args=("b_logic",))
    buy_rule = st.sidebar.text_area("Buy Rule Text", key="buy_rule", height=100, label_visibility="collapsed")

    st.sidebar.markdown("### 🔴 SELL / Exit Strategy")
    s_col1, s_col2 = st.sidebar.columns(2)
    with s_col1:
        st.selectbox("Add Metric", METRICS_LIST, key="s_metric", on_change=_append_sell, args=("s_metric",))
    with s_col2:
        st.selectbox("Add Logic", LOGIC_LIST, key="s_logic", on_change=_append_sell, args=("s_logic",))
    sell_rule = st.sidebar.text_area("Sell Rule Text", key="sell_rule", height=120, label_visibility="collapsed")
    _attach_rule_autocomplete()

    execute = st.sidebar.button("🚀 Execute Backtest", width="stretch", disabled=invalid_date_range)

    # --- 4. AUTOMATE TRADE SETUP ---
    st.sidebar.markdown("---")
    st.sidebar.header("4. Automate Trade Setup")
    automate_trade = st.sidebar.button("⚙️ Automate Trade Setup", width="stretch")

    return {
        "market": market_code,
        "tickers": tickers,
        "interval": selected_interval,
        "tf_label": selected_tf_label,
        "from_listing": from_listing,
        "start_date": start_date,
        "end_date": end_date,
        "get_data": get_data,
        "execute": execute,
        "automate_trade": automate_trade,
        "allocation_strategy": allocation_strategy,
        "total_capital": total_capital,
        "fixed_limit": fixed_limit,
        "buy_rule": buy_rule,
        "sell_rule": sell_rule,
    }


def render_dashboard(items: list[dict], all_trades: list[dict], summary: dict, selected_tf_label: str, view_mode: str = "data"):
    ohlcv_columns = ["Date", "Open", "High", "Low", "Close", "Volume"]

    if view_mode == "data":
        loaded = [i for i in items if i.get("data_found")]
        st.subheader(f"📊 Historical OHLCV Data ({len(loaded)} Assets Loaded) [{selected_tf_label}]")
        st.caption("Click any stock below to inspect its clean historical table (Date, Open, High, Low, Close, Volume).")

        if not loaded:
            st.warning("No historical data found for the entered ticker(s) and timeframe.")
            return

        for item in loaded:
            ticker_symbol = item["ticker"]
            records = item.get("ohlcv", [])
            with st.expander(f"📁 {ticker_symbol} — {len(records)} Records", expanded=(len(loaded) <= 2)):
                df = pd.DataFrame(records)
                cols = [c for c in ohlcv_columns if c in df.columns]
                st.dataframe(df[cols], width="stretch", hide_index=True)
        return

    # --- BACKTEST DASHBOARD VIEW ---
    st.subheader(f"📊 Portfolio Backtest Results [{selected_tf_label}]")

    if not all_trades:
        st.warning("No trades were triggered for any of the selected stocks.")
        return

    skip_alloc = summary.get("Skip Allocation", True)
    open_trades = [t for t in all_trades if t.get("Status") == "Still Holding"]

    if open_trades:
        with st.expander(f"🟢 Active Holdings ({len(open_trades)} Open Trades)", expanded=False):
            df_open = pd.DataFrame(open_trades)
            df_open["Status"] = "🟢 Active"
            if skip_alloc:
                df_open = df_open.drop(columns=[c for c in ("Allocated ()", "P&L ()") if c in df_open.columns])
            st.dataframe(df_open, width="stretch", hide_index=True)

    valid_trades = [t for t in all_trades if "Skipped" not in str(t.get("Status", ""))]
    winning_trades = sum(1 for t in valid_trades if float(t.get("P&L (%)", 0)) > 0)
    win_rate = (winning_trades / len(valid_trades)) * 100.0 if valid_trades else 0.0
    best_trade = max(valid_trades, key=lambda x: float(x.get("P&L (%)", 0))) if valid_trades else None
    unique_tickers = len(set(t["Ticker"] for t in valid_trades))

    if skip_alloc:
        c1, c2, c3, c4, c5 = st.columns(5)
        c1.metric("Total Executed Trades", len(valid_trades))
        c2.metric("Traded Assets", unique_tickers)
        c3.metric("Win Rate", f"{win_rate:.1f}%")
        c4.metric("Cumulative Net P&L", f"{sum(float(t.get('P&L (%)', 0)) for t in valid_trades):.2f}%")
        if best_trade:
            c5.metric("Best Trade", f"{best_trade['P&L (%)']:.2f}%", help=f"Ticker: {best_trade['Ticker']}")

        df_trades = pd.DataFrame(all_trades)
        df_trades = df_trades.drop(columns=[c for c in ("Allocated ()", "P&L ()") if c in df_trades.columns])
        st.markdown("### Consolidated Trade Ledger")
        st.dataframe(df_trades, width="stretch", hide_index=True)
    else:
        col1, col2, col3, col4, col5 = st.columns(5)
        col1.metric("Starting Capital", f"{summary['Starting Capital']:,.2f}")
        col2.metric("Ending Portfolio Value", f"{summary['Ending Portfolio Value']:,.2f}")
        col3.metric("Net Profit / Loss", f"{summary['Net Profit ()']:,.2f}")
        col4.metric("Unrealized P&L", f"{summary.get('Unrealized P&L ()', 0):,.2f}")
        col5.metric("Portfolio Net Return", f"{summary['Portfolio Return (%)']:.2f}%")

        c1, c2, c3, c4, c5 = st.columns(5)
        c1.metric("Total Executed Trades", len(valid_trades))
        c2.metric("Traded Assets", unique_tickers)
        c3.metric("Win Rate", f"{win_rate:.1f}%")
        c4.metric("Current Idle Cash", f"{summary['Idle Cash']:,.2f}")
        if best_trade:
            c5.metric("Best Trade", f"{best_trade['P&L (%)']:.2f}%", help=f"Ticker: {best_trade['Ticker']}")

        st.markdown("### Consolidated Trade Ledger")
        st.dataframe(pd.DataFrame(all_trades), width="stretch", hide_index=True)

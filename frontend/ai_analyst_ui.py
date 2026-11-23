import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components
import api_client
from bg_runner import get_bg_executor


def _open_dock():
    st.session_state.show_ai_panel = True


def _close_dock():
    st.session_state.show_ai_panel = False


def _inject_dock_css():
    st.markdown(
        """
        <style>
        /* Hide the 0px JS helper iframe container so it adds no gap */
        div[data-testid="stElementContainer"]:has(iframe[height="0"]) {
            display: none !important;
        }

        /* Collapsed state: floating pill button at bottom-right */
        .st-key-ai_dock_toggle {
            position: fixed !important;
            bottom: 24px !important;
            right: 20px !important;
            width: auto !important;
            z-index: 999995 !important;
        }
        .st-key-ai_dock_toggle button {
            border-radius: 999px !important;
            padding: 0.55rem 1.1rem !important;
            box-shadow: 0 6px 20px rgba(0, 0, 0, 0.35) !important;
            font-weight: 600 !important;
        }

        /* Expanded state: full-height flex drawer below top bar, capped at 30% page width */
        .st-key-ai_dock_open {
            position: fixed !important;
            top: 3.75rem !important;
            right: 0 !important;
            bottom: 0 !important;
            height: calc(100vh - 3.75rem) !important;
            width: 28vw;
            min-width: 280px !important;
            max-width: 30vw !important;
            z-index: 999995 !important;
            background-color: var(--background-color, #0e1117) !important;
            border-left: 2px solid rgba(148, 163, 184, 0.28) !important;
            border-top: 1px solid rgba(148, 163, 184, 0.22) !important;
            border-radius: 12px 0 0 0 !important;
            box-shadow: -8px 0 28px rgba(0, 0, 0, 0.45) !important;
            padding: 12px 14px 10px 18px !important;
            display: flex !important;
            flex-direction: column !important;
            overflow: hidden !important;
            box-sizing: border-box !important;
            gap: 8px !important;
            direction: ltr !important;
        }

        /* Top header stays fixed */
        .st-key-ai_dock_open > div:has(.st-key-ai_dock_header),
        .st-key-ai_dock_header {
            flex: 0 0 auto !important;
        }

        /* Middle body expands to fill all remaining height and scrolls internally */
        .st-key-ai_dock_open > div:has(.st-key-ai_dock_body),
        .st-key-ai_dock_open div:has(> .st-key-ai_dock_body) {
            flex: 1 1 0% !important;
            min-height: 0 !important;
            display: flex !important;
            flex-direction: column !important;
            overflow: hidden !important;
        }
        .st-key-ai_dock_body {
            flex: 1 1 0% !important;
            min-height: 0 !important;
            overflow-y: auto !important;
            overflow-x: hidden !important;
            padding-right: 4px !important;
        }

        /* Input bar pinned flush to the very bottom (Antigravity IDE style) */
        .st-key-ai_dock_open > div:has(.st-key-ai_dock_footer),
        .st-key-ai_dock_open div:has(> .st-key-ai_dock_footer) {
            flex: 0 0 auto !important;
            margin-top: auto !important;
        }
        .st-key-ai_dock_footer {
            border-top: 1px solid rgba(148, 163, 184, 0.22) !important;
            padding-top: 10px !important;
            background-color: var(--background-color, #0e1117) !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _inject_resize_js(is_open: bool):
    if not is_open:
        components.html(
            """
            <script>
            (function() {
                const doc = window.parent.document;
                const old = doc.getElementById('ai-dock-resize-handle');
                if (old) old.remove();
            })();
            </script>
            """,
            height=0,
        )
        return

    components.html(
        """
        <script>
        (function() {
            const win = window.parent;
            const doc = win.document;
            const STORAGE_KEY = 'trade_one_ai_dock_width_30pct';
            win.__aiDockDragging = false;

            function getPanel() {
                return doc.querySelector('.st-key-ai_dock_open');
            }

            function clampWidth(w) {
                const maxW = Math.floor(win.innerWidth * 0.30);
                const minW = Math.min(280, maxW);
                return Math.min(Math.max(Math.round(w), minW), maxW);
            }

            function getDefaultWidth() {
                return clampWidth(Math.floor(win.innerWidth * 0.28));
            }

            function applyWidth(w) {
                const panel = getPanel();
                const handle = doc.getElementById('ai-dock-resize-handle');
                const clamped = clampWidth(w);
                if (panel) {
                    panel.style.setProperty('width', clamped + 'px', 'important');
                }
                if (handle) {
                    handle.style.right = (clamped - 5) + 'px';
                }
                return clamped;
            }

            function ensureHandle() {
                const panel = getPanel();
                let handle = doc.getElementById('ai-dock-resize-handle');

                if (!panel) {
                    if (handle) handle.remove();
                    return;
                }

                if (handle && handle.dataset.version !== 'v2') {
                    handle.remove();
                    handle = null;
                }

                if (!handle) {
                    handle = doc.createElement('div');
                    handle.id = 'ai-dock-resize-handle';
                    handle.dataset.version = 'v2';
                    handle.title = 'Drag left or right to resize (max 30% of page)';
                    Object.assign(handle.style, {
                        position: 'fixed',
                        top: '3.75rem',
                        bottom: '0',
                        width: '10px',
                        cursor: 'ew-resize',
                        zIndex: '999999',
                        background: 'transparent',
                        transition: 'background 0.15s ease',
                    });

                    const grip = doc.createElement('div');
                    Object.assign(grip.style, {
                        position: 'absolute',
                        top: '50%',
                        left: '3px',
                        transform: 'translateY(-50%)',
                        width: '4px',
                        height: '48px',
                        borderRadius: '4px',
                        background: 'rgba(148, 163, 184, 0.65)',
                        pointerEvents: 'none',
                    });
                    handle.appendChild(grip);

                    handle.addEventListener('mouseenter', function() {
                        handle.style.background = 'rgba(59, 130, 246, 0.35)';
                        grip.style.background = 'rgba(96, 165, 250, 0.95)';
                    });
                    handle.addEventListener('mouseleave', function() {
                        if (!win.__aiDockDraggingV2) {
                            handle.style.background = 'transparent';
                            grip.style.background = 'rgba(148, 163, 184, 0.65)';
                        }
                    });

                    handle.addEventListener('mousedown', function(e) {
                        e.preventDefault();
                        win.__aiDockDraggingV2 = true;
                        doc.body.style.userSelect = 'none';
                        doc.body.style.cursor = 'ew-resize';
                        handle.style.background = 'rgba(59, 130, 246, 0.45)';
                    });

                    doc.body.appendChild(handle);
                }

                const saved = parseInt(win.localStorage.getItem(STORAGE_KEY) || '', 10);
                applyWidth(isNaN(saved) ? getDefaultWidth() : saved);
            }

            win.__aiDockApplyWidthV2 = applyWidth;

            if (!win.__aiDockEventsBoundV2) {
                win.__aiDockEventsBoundV2 = true;
                win.__aiDockDraggingV2 = false;

                win.addEventListener('mousemove', function(e) {
                    if (!win.__aiDockDraggingV2) return;
                    const newW = win.__aiDockApplyWidthV2(win.innerWidth - e.clientX);
                    win.localStorage.setItem(STORAGE_KEY, String(newW));
                });

                win.addEventListener('mouseup', function() {
                    if (!win.__aiDockDraggingV2) return;
                    win.__aiDockDraggingV2 = false;
                    doc.body.style.userSelect = '';
                    doc.body.style.cursor = '';
                    const handle = doc.getElementById('ai-dock-resize-handle');
                    if (handle) handle.style.background = 'transparent';
                });

                win.addEventListener('resize', function() {
                    const saved = parseInt(win.localStorage.getItem(STORAGE_KEY) || '', 10);
                    if (getPanel()) {
                        win.__aiDockApplyWidthV2(isNaN(saved) ? getDefaultWidth() : saved);
                    }
                });

                const observer = new MutationObserver(function() {
                    const panel = getPanel();
                    const handle = doc.getElementById('ai-dock-resize-handle');
                    if (!panel && handle) {
                        handle.remove();
                    } else if (panel && !handle) {
                        ensureHandle();
                    }
                });
                observer.observe(doc.body, { childList: true, subtree: true });
            }

            ensureHandle();
            setTimeout(ensureHandle, 120);
        })();
        </script>
        """,
        height=0,
    )


def _fmt_money(val, currency: str) -> str:
    if val is None:
        return "—"
    if isinstance(val, str):
        s = val.strip()
        if not s or s in ("—", "-", "N/A", "None"):
            return "—"
        try:
            val = float(s.replace(",", ""))
        except Exception:
            return s
    try:
        val = float(val)
    except Exception:
        return "—"
    if val <= 0:
        return "—"
    if currency == "INR":
        return f"₹{val / 1e7:,.1f} Cr"
    if abs(val) >= 1e9:
        return f"${val / 1e9:,.2f}B"
    if abs(val) >= 1e6:
        return f"${val / 1e6:,.1f}M"
    return f"{val:,.2f}"


def _estimate_mcap_from_pe(m: dict, quarterly: list, annual: list):
    pe = m.get("pe_ratio")
    if not pe or pe <= 0:
        return None
    if quarterly and len(quarterly) >= 4:
        pats = [q.get("pat") for q in quarterly[-4:] if q.get("pat") is not None]
        if len(pats) == 4 and sum(pats) > 0:
            return pe * sum(pats)
    if annual:
        for rec in reversed(annual):
            pat = rec.get("pat")
            if pat is not None and pat > 0:
                return pe * pat
    return None


def _scale_divisor(currency: str) -> tuple[float, str]:
    return (1e7, "₹ Cr") if currency == "INR" else (1e9, "$B")


def _fmt_table_cell(val, div: float) -> str:
    if val is None:
        return "—"
    try:
        return f"{float(val) / div:,.1f}"
    except Exception:
        return "—"


def _build_key_stats_table(m: dict, currency: str, quarterly: list, annual: list) -> pd.DataFrame:
    prefix = "₹" if currency == "INR" else "$"
    raw_mcap = m.get("market_cap")
    is_est = False
    if not raw_mcap:
        raw_mcap = _estimate_mcap_from_pe(m, quarterly, annual)
        is_est = raw_mcap is not None

    mcap_str = _fmt_money(raw_mcap, currency)
    if is_est and mcap_str != "—":
        mcap_str = f"~{mcap_str}"

    price = f"{prefix}{m['current_price']:,.2f}" if m.get("current_price") is not None else "—"
    pe = f"{m['pe_ratio']:.1f}" if m.get("pe_ratio") is not None else "—"
    roe = f"{m['roe'] * 100:.1f}%" if m.get("roe") is not None else "—"
    de = f"{m['debt_to_equity']:.2f}" if m.get("debt_to_equity") is not None else "—"
    if m.get("week_52_low") is not None and m.get("week_52_high") is not None:
        rng = f"{prefix}{m['week_52_low']:,.0f} – {prefix}{m['week_52_high']:,.0f}"
    else:
        rng = "—"

    return pd.DataFrame(
        [
            {"Stat": "Market Cap", "Value": mcap_str},
            {"Stat": "Current Price", "Value": price},
            {"Stat": "P/E Ratio", "Value": pe},
            {"Stat": "ROE", "Value": roe},
            {"Stat": "Debt / Equity", "Value": de},
            {"Stat": "52W Range", "Value": rng},
        ]
    )


def _build_financial_table(records: list, currency: str) -> pd.DataFrame:
    div, _ = _scale_divisor(currency)
    rows = [
        ("Revenue / Sales", "revenue"),
        ("PAT (Net Profit)", "pat"),
        ("Borrowings (Debt)", "borrowings"),
        ("Operating Cash Flow", "operating_cash_flow"),
        ("Free Cash Flow", "free_cash_flow"),
    ]
    table_data = {"Metric": [label for label, _ in rows]}
    for rec in records:
        table_data[rec["period"]] = [_fmt_table_cell(rec.get(key), div) for _, key in rows]
    return pd.DataFrame(table_data)


def _plot_rev_pat(records: list, title: str, currency: str):
    if not records:
        st.caption(f"No {title.lower()} data available.")
        return
    div, unit = _scale_divisor(currency)
    df = pd.DataFrame(records)
    df["Revenue"] = df["revenue"].apply(lambda x: round(x / div, 2) if x is not None else None)
    df["PAT"] = df["pat"].apply(lambda x: round(x / div, 2) if x is not None else None)

    fig = go.Figure()
    fig.add_bar(name=f"Rev ({unit})", x=df["period"], y=df["Revenue"], marker_color="#1f77b4")
    fig.add_bar(name=f"PAT ({unit})", x=df["period"], y=df["PAT"], marker_color="#2ca02c")
    fig.update_layout(
        title=dict(text=title, font=dict(size=13)),
        barmode="group",
        height=210,
        margin=dict(l=10, r=10, t=35, b=10),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    st.plotly_chart(fig, width="stretch")


def _worker_analyze(token: str, ticker: str, force_refresh: bool) -> dict:
    try:
        resp = api_client.post(
            "/api/ai/analyze",
            token=token,
            json={"ticker": ticker, "force_refresh": force_refresh},
            timeout=65,
        )
        if resp.status_code != 200:
            return {"ok": False, "error": f"Failed ({resp.status_code}): {resp.text}"}
        return {"ok": True, "data": resp.json()}
    except Exception as exc:
        return {"ok": False, "error": f"AI service error: {exc}"}


def _worker_chat(token: str, ticker: str, question: str, history: list[dict]) -> dict:
    try:
        resp = api_client.post(
            "/api/ai/chat",
            token=token,
            json={"ticker": ticker, "question": question, "history": history},
            timeout=65,
        )
        if resp.status_code != 200:
            return {"ok": False, "error": f"Chat failed ({resp.status_code}): {resp.text}"}
        payload = resp.json()
        reply = payload.get("answer") or payload.get("reply") or payload.get("response") or str(payload)
        return {"ok": True, "reply": reply}
    except Exception as exc:
        return {"ok": False, "error": f"AI chat error: {exc}"}


def _run_analysis(token: str, ticker: str, force_refresh: bool = False):
    clean = ticker.strip().upper()
    if not clean:
        return
    st.session_state["ai_error"] = None
    fut = get_bg_executor().submit(_worker_analyze, token, clean, force_refresh)
    st.session_state["ai_analyze_job"] = {"future": fut, "ticker": clean}
    st.rerun(scope="fragment")


@st.fragment(run_every=1.0)
def _poll_ai_jobs():
    """Polls active background AI futures every 1s without blocking the main dashboard."""
    analyze_job = st.session_state.get("ai_analyze_job")
    if analyze_job is not None:
        fut = analyze_job["future"]
        if fut.done():
            st.session_state.pop("ai_analyze_job", None)
            res = fut.result()
            if res["ok"]:
                result = res["data"]
                st.session_state["ai_analysis"] = result
                st.session_state["ai_active_ticker"] = result["symbol"]
                st.session_state["ai_chat_history"] = []
                st.session_state["ai_error"] = None
            else:
                st.session_state["ai_error"] = res["error"]
            st.rerun()
        else:
            st.info(f"⏳ Analyzing **{analyze_job['ticker']}** in the background — you can keep using the dashboard.")

    chat_job = st.session_state.get("ai_chat_job")
    if chat_job is not None:
        fut = chat_job["future"]
        if fut.done():
            st.session_state.pop("ai_chat_job", None)
            res = fut.result()
            history = st.session_state.setdefault("ai_chat_history", [])
            if res["ok"]:
                history.append({"role": "assistant", "content": res["reply"]})
            else:
                history.append({"role": "assistant", "content": f"⚠️ {res['error']}"})
            st.rerun()
        else:
            st.info("⏳ AI Analyst is thinking — you can keep using the dashboard.")


@st.fragment
def _ai_analyst_dock_fragment():
    token = st.session_state.get("token")
    if not token:
        return

    _inject_dock_css()

    if "show_ai_panel" not in st.session_state:
        st.session_state.show_ai_panel = False

    if not st.session_state.show_ai_panel:
        _inject_resize_js(False)
        with st.container(key="ai_dock_toggle"):
            st.button(
                "🤖 AI Analyst",
                type="primary",
                key="open_ai_dock_btn",
                on_click=_open_dock,
            )
        return

    data = st.session_state.get("ai_analysis")

    with st.container(key="ai_dock_open"):
        # 1. Fixed Top Header
        with st.container(key="ai_dock_header"):
            hdr_col, hide_col = st.columns([4, 1.3], vertical_alignment="center")
            with hdr_col:
                st.markdown("#### 🤖 AI Analyst")
            with hide_col:
                st.button(
                    "Hide ✖",
                    key="close_ai_dock_btn",
                    width="stretch",
                    on_click=_close_dock,
                )

            if data is not None:
                with st.form("ai_dock_top_ticker_form", border=False):
                    t_col, b_col = st.columns([3, 1.4])
                    with t_col:
                        top_ticker = st.text_input(
                            "Ticker",
                            value=st.session_state.get("ai_active_ticker", ""),
                            placeholder="TCS, RELIANCE, NVDA",
                            label_visibility="collapsed",
                        )
                    with b_col:
                        top_run = st.form_submit_button("Analyze", type="primary", width="stretch")

                force_refresh = st.checkbox("Bypass 24h cache", value=False, key="ai_dock_refresh_chk")
                if top_run and top_ticker.strip():
                    _run_analysis(token, top_ticker, force_refresh=force_refresh)

        # 2. Flexible Middle Scrollable Body
        with st.container(key="ai_dock_body"):
            if st.session_state.get("ai_analyze_job") or st.session_state.get("ai_chat_job"):
                _poll_ai_jobs()
            if st.session_state.get("ai_error"):
                st.error(st.session_state["ai_error"])

            if data is None:
                st.info(
                    "Type a stock ticker below (e.g. **TCS**, **RELIANCE**, **NVDA**) "
                    "and press **Enter** or click **Analyze**."
                )
            else:
                m = data["metrics"]
                currency = m.get("currency", "INR")
                _, unit = _scale_divisor(currency)
                q_fin = data.get("quarterly_financials", [])
                y_fin = data.get("annual_financials", [])
                cache_badge = (
                    f"⚡ Cached ({data.get('cache_age_hours', 0)}h ago)"
                    if data.get("cached")
                    else "🆕 Fresh (cached 24h)"
                )

                st.markdown(f"**{data['company_name']}** (`{data['symbol']}`)")
                st.caption(f"{m.get('sector', 'N/A')} • {cache_badge}")

                tab_tables, tab_brief, tab_charts = st.tabs(["📋 Stats & Tables", "📝 Brief", "📊 Charts"])

                with tab_tables:
                    st.markdown("**Key Stats**")
                    st.dataframe(
                        _build_key_stats_table(m, currency, q_fin, y_fin),
                        hide_index=True,
                        width="stretch",
                        height=248,
                    )

                    if q_fin:
                        st.markdown(f"**Quarterly Financials** *(in {unit})*")
                        st.dataframe(_build_financial_table(q_fin, currency), hide_index=True, width="stretch")

                    if y_fin:
                        st.markdown(f"**YoY Annual Financials** *(in {unit})*")
                        st.dataframe(_build_financial_table(y_fin, currency), hide_index=True, width="stretch")

                with tab_brief:
                    st.markdown(data.get("ai_report", ""))
                    sources = data.get("sources", [])
                    if sources:
                        with st.expander(f"Sources ({len(sources)})"):
                            for s in sources:
                                st.markdown(f"- [{s['title']}]({s['url']})")

                with tab_charts:
                    _plot_rev_pat(q_fin, "Quarterly Rev vs PAT", currency)
                    _plot_rev_pat(y_fin, "YoY Rev vs PAT", currency)

                history = st.session_state.setdefault("ai_chat_history", [])
                if history:
                    st.divider()
                    st.markdown("**💬 Chat**")
                    for msg in history:
                        with st.chat_message(msg["role"]):
                            st.markdown(msg["content"])

        # 3. Bottom-Pinned Footer
        with st.container(key="ai_dock_footer"):
            if data is None:
                with st.form("ai_dock_initial_ticker_form", border=False):
                    t_col, b_col = st.columns([3.2, 1.4])
                    with t_col:
                        init_ticker = st.text_input(
                            "Ticker",
                            value="",
                            placeholder="Enter ticker (e.g., TCS, RELIANCE, NVDA)...",
                            label_visibility="collapsed",
                        )
                    with b_col:
                        init_run = st.form_submit_button("Analyze", type="primary", width="stretch")

                if init_run and init_ticker.strip():
                    _run_analysis(token, init_ticker, force_refresh=False)
            else:
                with st.form("ai_dock_chat_form", clear_on_submit=True, border=False):
                    q_col, send_col = st.columns([4, 1.1])
                    with q_col:
                        user_q = st.text_input(
                            "Ask follow-up",
                            placeholder=f"Ask about {data['symbol']} debt, cash flow, clients...",
                            label_visibility="collapsed",
                        )
                    with send_col:
                        submitted = st.form_submit_button("Send", width="stretch")

                if submitted and user_q.strip():
                    history = st.session_state.setdefault("ai_chat_history", [])
                    prior_history = list(history)
                    history.append({"role": "user", "content": user_q.strip()})
                    fut = get_bg_executor().submit(
                        _worker_chat,
                        token,
                        data["symbol"],
                        user_q.strip(),
                        prior_history,
                    )
                    st.session_state["ai_chat_job"] = {"future": fut}
                    st.rerun(scope="fragment")

    _inject_resize_js(True)


def render_ai_analyst_dock(token: str = None):
    _ai_analyst_dock_fragment()


# Backward-compatible aliases
render_ai_analyst = render_ai_analyst_dock
render_ai_analyst_panel = render_ai_analyst_dock

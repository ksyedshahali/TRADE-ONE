import json
import os
import sqlite3
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import pandas as pd
import yfinance as yf
from ddgs import DDGS
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

load_dotenv()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
CACHE_DB_PATH = os.getenv("AI_CACHE_DB", "trade_one_local.db")
CACHE_TTL_SECONDS = 24 * 60 * 60  # 24 hours
CACHE_SCHEMA_VERSION = 4


def _parse_allowed_origins() -> List[str]:
    raw = os.getenv("ALLOWED_ORIGINS", "http://localhost:5173")
    origins = [o.strip() for o in raw.split(",") if o.strip() and o.strip() != "*"]
    return origins or ["http://localhost:5173"]


app = FastAPI(title="Trade One - AI Analyst Service", version="1.3.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=_parse_allowed_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)


# -------------------- SQLite 24-Hour Cache --------------------
def _init_cache_db() -> None:
    with sqlite3.connect(CACHE_DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ai_analysis_cache (
                ticker TEXT PRIMARY KEY,
                payload_json TEXT NOT NULL,
                updated_at REAL NOT NULL
            )
            """
        )
        conn.commit()


def _get_cached_analysis(ticker: str) -> Optional[Dict[str, Any]]:
    with sqlite3.connect(CACHE_DB_PATH) as conn:
        row = conn.execute(
            "SELECT payload_json, updated_at FROM ai_analysis_cache WHERE ticker = ?",
            (ticker,),
        ).fetchone()
    if not row:
        return None
    payload_json, updated_at = row
    age_seconds = time.time() - updated_at
    if age_seconds > CACHE_TTL_SECONDS:
        return None
    data = json.loads(payload_json)
    if data.get("schema_version") != CACHE_SCHEMA_VERSION:
        return None
    data["cached"] = True
    data["cache_age_hours"] = round(age_seconds / 3600, 2)
    return data


def _save_cached_analysis(ticker: str, payload: Dict[str, Any]) -> None:
    with sqlite3.connect(CACHE_DB_PATH) as conn:
        conn.execute(
            """
            INSERT INTO ai_analysis_cache (ticker, payload_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(ticker) DO UPDATE SET
                payload_json = excluded.payload_json,
                updated_at = excluded.updated_at
            """,
            (ticker, json.dumps(payload), time.time()),
        )
        conn.commit()


_init_cache_db()


# -------------------- Schemas --------------------
class AnalyzeRequest(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=25)
    force_refresh: bool = False


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=25)
    question: str = Field(..., min_length=1, max_length=1000)
    history: List[ChatMessage] = Field(default_factory=list)


# -------------------- Data Helpers --------------------
def _safe_float(val: Any) -> Optional[float]:
    try:
        if val is None or pd.isna(val):
            return None
        return float(val)
    except Exception:
        return None


def _pos_float(val: Any) -> Optional[float]:
    v = _safe_float(val)
    return v if (v is not None and v > 0) else None


def _fast_info_get(t: yf.Ticker, *keys: str) -> Optional[float]:
    try:
        fi = t.fast_info
        for k in keys:
            try:
                val = fi.get(k) if hasattr(fi, "get") else getattr(fi, k, None)
            except Exception:
                val = None
            v = _pos_float(val)
            if v is not None:
                return v
    except Exception:
        pass
    return None


def _resolve_ticker(raw_ticker: str) -> tuple[str, yf.Ticker, Dict[str, Any]]:
    clean = raw_ticker.strip().upper()
    candidates = [clean] if "." in clean else [f"{clean}.NS", clean]

    for sym in candidates:
        t = yf.Ticker(sym)
        try:
            info = t.info or {}
        except Exception:
            info = {}
        has_data = bool(
            _pos_float(info.get("currentPrice"))
            or _pos_float(info.get("regularMarketPrice"))
            or _pos_float(info.get("marketCap"))
            or _fast_info_get(t, "lastPrice", "last_price", "marketCap", "market_cap")
        )
        if has_data:
            return sym, t, info
        try:
            hist = t.history(period="5d")
            if hist is not None and not hist.empty:
                return sym, t, info
        except Exception:
            pass

    raise HTTPException(
        status_code=404,
        detail=f"Could not find market data for '{raw_ticker}'. Try an NSE symbol (e.g. TCS, RELIANCE) or US symbol (e.g. NVDA).",
    )


def _resolve_price_and_market_cap(
    t: yf.Ticker,
    info: Dict[str, Any],
    a_bs: Optional[pd.DataFrame],
    q_bs: Optional[pd.DataFrame],
    a_inc: Optional[pd.DataFrame],
    q_inc: Optional[pd.DataFrame],
) -> tuple[Optional[float], Optional[float]]:
    price = (
        _pos_float(info.get("currentPrice"))
        or _pos_float(info.get("regularMarketPrice"))
        or _pos_float(info.get("previousClose"))
        or _fast_info_get(t, "lastPrice", "last_price", "regularMarketPreviousClose", "previous_close")
    )
    if price is None:
        try:
            hist = t.history(period="5d")
            if hist is not None and not hist.empty and "Close" in hist.columns:
                closes = hist["Close"].dropna()
                if not closes.empty:
                    price = _pos_float(closes.iloc[-1])
        except Exception:
            pass

    mcap = (
        _pos_float(info.get("marketCap"))
        or _fast_info_get(t, "marketCap", "market_cap")
    )

    if mcap is None and price is not None:
        shares = (
            _pos_float(info.get("sharesOutstanding"))
            or _pos_float(info.get("impliedSharesOutstanding"))
            or _fast_info_get(t, "shares")
        )
        if shares is None:
            for df, labels in (
                (q_bs, ("Ordinary Shares Number", "Share Issued")),
                (a_bs, ("Ordinary Shares Number", "Share Issued")),
                (q_inc, ("Basic Average Shares", "Diluted Average Shares")),
                (a_inc, ("Basic Average Shares", "Diluted Average Shares")),
            ):
                if df is None or df.empty:
                    continue
                for lbl in labels:
                    if lbl in df.index:
                        vals = df.loc[lbl].dropna()
                        if not vals.empty:
                            shares = _pos_float(vals.iloc[0])
                            if shares is not None:
                                break
                if shares is not None:
                    break
        if shares is None:
            try:
                sf = t.get_shares_full()
                if sf is not None and not sf.empty:
                    shares = _pos_float(sf.dropna().iloc[-1])
            except Exception:
                pass
        if shares is not None:
            mcap = price * shares

    return price, mcap


def _period_key(col: Any, is_quarterly: bool) -> tuple[tuple, str]:
    if isinstance(col, pd.Timestamp):
        if is_quarterly:
            q = (col.month - 1) // 3 + 1
            return (col.year, q), f"Q{q} {col.year}"
        return (col.year,), f"FY{col.year}"
    s = str(col)[:10]
    return (s,), s


def _lookup_series(df: Optional[pd.DataFrame], labels: List[str], is_quarterly: bool) -> Dict[tuple, Optional[float]]:
    result: Dict[tuple, Optional[float]] = {}
    if df is None or df.empty:
        return result
    row_lbl = next((lbl for lbl in labels if lbl in df.index), None)
    if not row_lbl:
        return result
    for col in df.columns:
        pkey, _ = _period_key(col, is_quarterly)
        if pkey not in result:
            result[pkey] = _safe_float(df.loc[row_lbl, col])
    return result


def _extract_financials(
    inc_df: Optional[pd.DataFrame],
    bs_df: Optional[pd.DataFrame],
    cf_df: Optional[pd.DataFrame],
    is_quarterly: bool,
) -> List[Dict[str, Any]]:
    if inc_df is None or inc_df.empty:
        return []

    rev_map = _lookup_series(inc_df, ["Total Revenue", "Operating Revenue", "Revenue"], is_quarterly)
    pat_map = _lookup_series(
        inc_df,
        ["Net Income", "Net Income Common Stockholders", "Net Income Including Noncontrolling Interests"],
        is_quarterly,
    )
    debt_map = _lookup_series(
        bs_df,
        ["Total Debt", "Long Term Debt And Capital Lease Obligation", "Long Term Debt", "Current Debt"],
        is_quarterly,
    )
    ocf_map = _lookup_series(
        cf_df,
        ["Operating Cash Flow", "Cash Flow From Continuing Operating Activities"],
        is_quarterly,
    )
    fcf_map = _lookup_series(cf_df, ["Free Cash Flow"], is_quarterly)

    records: List[Dict[str, Any]] = []
    seen = set()
    cols = list(inc_df.columns)[:4]
    for col in reversed(cols):
        pkey, label = _period_key(col, is_quarterly)
        if pkey in seen:
            continue
        seen.add(pkey)
        records.append(
            {
                "period": label,
                "revenue": rev_map.get(pkey),
                "pat": pat_map.get(pkey),
                "borrowings": debt_map.get(pkey),
                "operating_cash_flow": ocf_map.get(pkey),
                "free_cash_flow": fcf_map.get(pkey),
            }
        )
    return records


def _extract_holders(t: yf.Ticker) -> Dict[str, Any]:
    major: List[Dict[str, Any]] = []
    institutional: List[Dict[str, Any]] = []

    try:
        mh = t.major_holders
        if mh is not None and not mh.empty:
            for idx, row in mh.head(4).iterrows():
                metric = str(idx)
                raw_val = row.values[0]
                num = _safe_float(raw_val)
                if num is not None and "count" in metric.lower():
                    formatted = str(int(num))
                elif num is not None and ("percent" in metric.lower() or 0 < num <= 1):
                    formatted = f"{num * 100:.2f}%"
                else:
                    formatted = str(raw_val)
                major.append({"metric": metric, "value": formatted})
    except Exception:
        pass

    try:
        ih = t.institutional_holders
        if ih is not None and not ih.empty:
            for _, row in ih.head(5).iterrows():
                pct = _safe_float(row.get("pctHeld") or row.get("% Out"))
                pct_str = (
                    f"{pct * 100:.2f}%"
                    if (pct is not None and pct <= 1)
                    else (f"{pct:.2f}%" if pct is not None else "N/A")
                )
                institutional.append({"holder": str(row.get("Holder", "")), "pct_held": pct_str})
    except Exception:
        pass

    return {"major": major, "institutional": institutional}


def _web_search(queries: List[str], max_results: int = 3) -> List[Dict[str, str]]:
    snippets: List[Dict[str, str]] = []
    seen_urls = set()

    for idx, q in enumerate(queries):
        if idx > 0:
            time.sleep(0.25)
        try:
            results = DDGS().text(q, max_results=max_results) or []
            for r in results:
                href = r.get("href", "")
                if href in seen_urls:
                    continue
                seen_urls.add(href)
                snippets.append(
                    {
                        "title": r.get("title", ""),
                        "url": href,
                        "snippet": r.get("body", "")[:450],
                    }
                )
        except Exception:
            continue
    return snippets


def _get_gemini_client() -> genai.Client:
    if not GEMINI_API_KEY or GEMINI_API_KEY.startswith("YOUR_"):
        raise HTTPException(status_code=503, detail="GEMINI_API_KEY is not configured in .env.")
    return genai.Client(api_key=GEMINI_API_KEY)


def _generate_company_brief(
    company_name: str,
    symbol: str,
    metrics: Dict[str, Any],
    quarterly: List[Dict[str, Any]],
    annual: List[Dict[str, Any]],
    holders: Dict[str, Any],
    web_snippets: List[Dict[str, str]],
) -> str:
    client = _get_gemini_client()

    system_prompt = """You are Trade One's concise equity research assistant.
Write a crisp, scannable 1-page company brief using ONLY the provided financial data and web snippets.
Do NOT invent numbers, client names, or market share figures. If something is not disclosed in the data, say "Not publicly disclosed / limited public data."

Follow this exact Markdown structure and keep each section short:

### About the Company
(2-3 tight sentences on what the company does and its core business model.)

### Top Products & Services
- (3-4 short bullets)

### Revenue Split
- (Segment / geography / vertical breakdown in 2-4 bullets)

### Top Clients
- (Key named clients or customer segments; explicitly note if individual client names are confidential)

### Market Dominance & Moat
- (Market share, ranking, or key competitive edge vs top rivals in 2-3 bullets)

### Top Investors & Promoters
- (Promoter/insider stake + top institutional or public shareholders in 3-5 bullets)

### Revenue, PAT, Debt & Cash Flow Trend
- (2-3 bullets summarizing recent quarterly & YoY trends from the numbers provided)
"""

    context_blob = json.dumps(
        {
            "company_name": company_name,
            "symbol": symbol,
            "key_metrics": metrics,
            "quarterly_financials": quarterly,
            "annual_yoy_financials": annual,
            "yfinance_holders": holders,
            "web_research_snippets": web_snippets[:9],
        },
        indent=2,
    )

    resp = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=f"Generate the concise equity brief from this verified context:\n{context_blob}",
        config=types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=0.2,
            max_output_tokens=1100,
        ),
    )
    return resp.text or "No summary generated."


# -------------------- Endpoints --------------------
@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "ai-assistant",
        "model": GEMINI_MODEL,
        "schema_version": CACHE_SCHEMA_VERSION,
        "gemini_key_configured": bool(GEMINI_API_KEY and not GEMINI_API_KEY.startswith("YOUR_")),
    }


@app.post("/analyze")
def analyze_stock(req: AnalyzeRequest):
    raw = req.ticker.strip().upper()
    cache_keys = [raw] if "." in raw else [f"{raw}.NS", raw]

    if not req.force_refresh:
        for key in cache_keys:
            cached = _get_cached_analysis(key)
            if cached:
                return cached

    symbol, ticker_obj, info = _resolve_ticker(raw)
    company_name = info.get("longName") or info.get("shortName") or symbol

    q_inc = ticker_obj.quarterly_income_stmt
    q_bs = ticker_obj.quarterly_balance_sheet
    q_cf = ticker_obj.quarterly_cashflow
    a_inc = ticker_obj.income_stmt
    a_bs = ticker_obj.balance_sheet
    a_cf = ticker_obj.cashflow

    current_price, market_cap = _resolve_price_and_market_cap(
        ticker_obj, info, a_bs, q_bs, a_inc, q_inc
    )

    metrics = {
        "symbol": symbol,
        "company_name": company_name,
        "sector": info.get("sector", "N/A"),
        "industry": info.get("industry", "N/A"),
        "currency": info.get("currency", "INR" if symbol.endswith(".NS") else "USD"),
        "current_price": current_price,
        "market_cap": market_cap,
        "pe_ratio": _safe_float(info.get("trailingPE")),
        "roe": _safe_float(info.get("returnOnEquity")),
        "debt_to_equity": _safe_float(info.get("debtToEquity")),
        "week_52_high": _pos_float(info.get("fiftyTwoWeekHigh")) or _fast_info_get(ticker_obj, "yearHigh", "year_high"),
        "week_52_low": _pos_float(info.get("fiftyTwoWeekLow")) or _fast_info_get(ticker_obj, "yearLow", "year_low"),
    }

    quarterly = _extract_financials(q_inc, q_bs, q_cf, is_quarterly=True)
    annual = _extract_financials(a_inc, a_bs, a_cf, is_quarterly=False)
    holders = _extract_holders(ticker_obj)

    short_name = company_name.replace("Limited", "").replace("Ltd.", "").replace("Ltd", "").strip()
    search_queries = [
        f"{short_name} revenue breakdown by segment geography FY25 FY26",
        f"{short_name} major clients customers market share competitors",
        f"{short_name} promoter shareholding top mutual funds institutional investors",
    ]
    web_snippets = _web_search(search_queries, max_results=3)

    ai_report = _generate_company_brief(
        company_name=company_name,
        symbol=symbol,
        metrics=metrics,
        quarterly=quarterly,
        annual=annual,
        holders=holders,
        web_snippets=web_snippets,
    )

    payload = {
        "schema_version": CACHE_SCHEMA_VERSION,
        "symbol": symbol,
        "company_name": company_name,
        "metrics": metrics,
        "quarterly_financials": quarterly,
        "annual_financials": annual,
        "holders": holders,
        "ai_report": ai_report,
        "sources": [{"title": s["title"], "url": s["url"]} for s in web_snippets if s.get("url")],
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "cached": False,
        "cache_age_hours": 0.0,
    }

    _save_cached_analysis(symbol, payload)
    return payload


@app.post("/chat")
def chat_about_stock(req: ChatRequest):
    symbol = req.ticker.strip().upper()
    cached = _get_cached_analysis(symbol)
    if not cached and "." not in symbol:
        cached = _get_cached_analysis(f"{symbol}.NS")

    company_label = cached["company_name"] if cached else symbol
    extra_snippets = _web_search([f"{company_label} {req.question}"], max_results=3)

    client = _get_gemini_client()
    system_prompt = (
        "You are Trade One's concise stock analyst. Answer the user's follow-up question "
        "in short, clear bullets using the cached company data and web snippets. "
        "Never fabricate numbers; note clearly if data is unavailable."
    )

    history_text = "\n".join(f"{m.role.upper()}: {m.content}" for m in req.history[-6:])

    prompt = (
        f"Company: {company_label} ({symbol})\n"
        f"Cached Metrics: {json.dumps(cached.get('metrics') if cached else {})}\n"
        f"Cached Quarterly Financials: {json.dumps(cached.get('quarterly_financials') if cached else [])}\n"
        f"Cached YoY Financials: {json.dumps(cached.get('annual_financials') if cached else [])}\n"
        f"Cached Summary:\n{cached.get('ai_report', '') if cached else 'None'}\n\n"
        f"Extra Web Snippets: {json.dumps(extra_snippets)}\n\n"
        f"Recent Chat:\n{history_text}\n\n"
        f"User Question: {req.question}"
    )

    resp = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=0.3,
            max_output_tokens=600,
        ),
    )

    return {
        "answer": resp.text or "No response generated.",
        "sources": [{"title": s["title"], "url": s["url"]} for s in extra_snippets if s.get("url")],
    }

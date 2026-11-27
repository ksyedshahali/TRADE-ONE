import io
import os
import time
import urllib.request

import pandas as pd
import streamlit as st

_CACHE_FILE = os.getenv("NSE_SYMBOLS_CACHE_PATH", "").strip() or os.path.join(
    os.path.dirname(__file__), "..", "data", "nse_symbols_cache.csv"
)
_NSE_EQUITY_CSV_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"

_FALLBACK_TICKERS = [
    "ABB", "ADANIENT", "ADANIGREEN", "ADANIPORTS", "ADANIPOWER", "ALKEM", "AMBUJACEM",
    "APOLLOHOSP", "APOLLOTYRE", "ASHOKLEY", "ASIANPAINT", "ASTRAL", "AUBANK", "AUROPHARMA",
    "AXISBANK", "BAJAJ-AUTO", "BAJAJFINSV", "BAJFINANCE", "BALKRISIND", "BANDHANBNK",
    "BANKBARODA", "BANKINDIA", "BEL", "BERGEPAINT", "BHARATFORG", "BHARTIARTL", "BHEL",
    "BIOCON", "BOSCHLTD", "BPCL", "BRITANNIA", "BSE", "CANBK", "CDSL", "CHOLAFIN", "CIPLA",
    "COALINDIA", "COFORGE", "COLPAL", "CONCOR", "CUMMINSIND", "DABUR", "DEEPAKNTR", "DELHIVERY",
    "DIVISLAB", "DIXON", "DLF", "DMART", "DRREDDY", "EICHERMOT", "ESCORTS", "EXIDEIND",
    "FEDERALBNK", "GAIL", "GLENMARK", "GMRAIRPORT", "GODREJCP", "GODREJPROP", "GRASIM", "HAL",
    "HAVELLS", "HCLTECH", "HDFCAMC", "HDFCBANK", "HDFCLIFE", "HEROMOTOCO", "HINDALCO",
    "HINDCOPPER", "HINDPETRO", "HINDUNILVR", "ICICIBANK", "ICICIGI", "ICICIPRULI", "IDEA",
    "IDFCFIRSTB", "IEX", "IGL", "INDHOTEL", "INDIAMART", "INDIGO", "INDUSINDBK", "INDUSTOWER",
    "INFY", "IOC", "IPCALAB", "IRCTC", "IRFC", "ITC", "JINDALSTEL", "JIOFIN", "JSWENERGY",
    "JSWSTEEL", "JUBLFOOD", "KALYANKJIL", "KEI", "KOTAKBANK", "KPITTECH", "LAURUSLABS",
    "LICHSGFIN", "LICI", "LODHA", "LT", "LTF", "LTIM", "LTTS", "LUPIN", "M&M", "M&MFIN",
    "MANAPPURAM", "MARICO", "MARUTI", "MAXHEALTH", "MAZDOCK", "MCX", "MFSL", "MGL", "MOTHERSON",
    "MPHASIS", "MRF", "MUTHOOTFIN", "NATIONALUM", "NAUKRI", "NAVINFLUOR", "NESTLEIND", "NHPC",
    "NMDC", "NTPC", "NYKAA", "OBEROIRLTY", "OFSS", "OIL", "ONGC", "PAGEIND", "PATANJALI",
    "PAYTM", "PEL", "PERSISTENT", "PETRONET", "PFC", "PIDILITIND", "PIIND", "PNB", "POLICYBZR",
    "POLYCAB", "POWERGRID", "PRESTIGE", "PVRINOX", "RAMCOCEM", "RBLBANK", "RECLTD", "RELIANCE",
    "RUBICON", "RUSTOMJEE", "RVNL", "SAIL", "SBICARD", "SBILIFE", "SBIN", "SHREECEM", "SHRIRAMFIN",
    "SIEMENS", "SJVN", "SOLARINDS", "SONACOMS", "SRF", "SRM", "SUNPHARMA", "SUNTV", "SUPREMEIND",
    "SUZLON", "SYNGENE", "TATACHEM", "TATACOMM", "TATACONSUM", "TATAELXSI", "TATAMOTORS",
    "TATAPOWER", "TATASTEEL", "TATATECH", "TCS", "TECHM", "TIINDIA", "TITAN", "TORNTPHARM",
    "TORNTPOWER", "TRENT", "TVSMOTOR", "UBL", "ULTRACEMCO", "UNIONBANK", "UNITDSPR", "UPL",
    "VBL", "VEDL", "VOLTAS", "WIPRO", "YESBANK", "ZEEL", "ZOMATO", "ZYDUSLIFE",
]

_CACHE_TTL_SECONDS = 86400  # 24 hours


def _read_local_symbols() -> set[str]:
    if not os.path.exists(_CACHE_FILE):
        return set()
    try:
        df_local = pd.read_csv(_CACHE_FILE)
        col = "SYMBOL" if "SYMBOL" in df_local.columns else df_local.columns[0]
        return {str(s).strip().upper() for s in df_local[col].dropna() if str(s).strip()}
    except Exception:
        return set()


@st.cache_data(ttl=_CACHE_TTL_SECONDS, show_spinner=False)
def get_ticker_catalog() -> list[str]:
    """Returns a sorted NSE/BSE symbol list, refreshing from NSE automatically every 24 hours."""
    symbols: set[str] = set(_FALLBACK_TICKERS)

    # 1. Serve from local CSV only if it is less than 24 hours old
    if os.path.exists(_CACHE_FILE):
        file_age = time.time() - os.path.getmtime(_CACHE_FILE)
        if file_age < _CACHE_TTL_SECONDS:
            local_syms = _read_local_symbols()
            if local_syms:
                symbols.update(local_syms)
                return sorted(symbols)

    # 2. Missing or stale (>24h): download fresh official NSE equity list (includes newly listed IPOs)
    try:
        req = urllib.request.Request(
            _NSE_EQUITY_CSV_URL,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            raw_csv = resp.read().decode("utf-8", errors="ignore")
        df_nse = pd.read_csv(io.StringIO(raw_csv))
        if "SYMBOL" in df_nse.columns:
            fetched = [str(s).strip().upper() for s in df_nse["SYMBOL"].dropna() if str(s).strip()]
            symbols.update(fetched)
            os.makedirs(os.path.dirname(_CACHE_FILE), exist_ok=True)
            pd.DataFrame({"SYMBOL": sorted(symbols)}).to_csv(_CACHE_FILE, index=False)
            return sorted(symbols)
    except Exception:
        pass

    # 3. Network fallback: use previous CSV if NSE is temporarily unreachable
    symbols.update(_read_local_symbols())
    return sorted(symbols)

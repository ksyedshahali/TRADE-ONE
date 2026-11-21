import asyncio
import datetime
from typing import Optional

import httpx
import pandas as pd
from fastapi import FastAPI

from shared.config import get_settings
from shared.observability import attach_observability, setup_logging
from services.engine_service.backtester import run_backtest
from services.engine_service.indicators import add_sma
from services.engine_service.schemas import BacktestRequest, ScanRequest
from services.engine_service.strategies import (
    add_listing_month_strategy_features,
    apply_sma_strategy,
)

logger = setup_logging("engine-service")
settings = get_settings()

app = FastAPI(title="Trade One - Quant Engine & Scanner Service", version="2.0.0")
attach_observability(app, "engine-service")


async def _fetch_ticker_df(
    client: httpx.AsyncClient,
    ticker: str,
    end_date: Optional[datetime.date] = None,
) -> pd.DataFrame:
    params = {}
    if end_date is not None:
        params["end_date"] = end_date.isoformat()

    url = f"{settings.MARKET_DATA_SERVICE_URL}/market/historical/{ticker}"
    resp = await client.get(url, params=params, timeout=30.0)
    if resp.status_code != 200:
        return pd.DataFrame()

    records = resp.json().get("records", [])
    if not records:
        return pd.DataFrame()

    df = pd.DataFrame(records)
    df["Date"] = pd.to_datetime(df["Date"]).dt.date
    df = df.set_index("Date").sort_index(ascending=True)
    return df


async def _process_backtest_ticker(client: httpx.AsyncClient, ticker: str, req: BacktestRequest) -> dict:
    clean_ticker = ticker.strip().upper()
    df_full = await _fetch_ticker_df(client, clean_ticker, end_date=req.end_date)
    if df_full.empty:
        return {
            "ticker": clean_ticker,
            "data_found": False,
            "record_count": 0,
            "results": None,
            "ohlcv": [],
        }

    if req.strategy_name == "SMA_9":
        df_full = add_sma(df_full, window=9)
        df_full = apply_sma_strategy(df_full, sma_col="SMA_9")
    elif req.strategy_name == "Listing_Month":
        df_full = add_listing_month_strategy_features(df_full)

    df_sliced = df_full[(df_full.index >= req.start_date) & (df_full.index <= req.end_date)].copy()
    if df_sliced.empty:
        return {
            "ticker": clean_ticker,
            "data_found": False,
            "record_count": 0,
            "results": None,
            "ohlcv": [],
        }

    results = run_backtest(df_sliced, ticker=clean_ticker, strategy_name=req.strategy_name)

    ohlcv_records = []
    if req.include_ohlcv:
        df_out = df_sliced.reset_index()
        for _, row in df_out.iterrows():
            entry = {
                "Date": row["Date"].isoformat() if hasattr(row["Date"], "isoformat") else str(row["Date"]),
                "Open": round(float(row["Open"]), 2),
                "High": round(float(row["High"]), 2),
                "Low": round(float(row["Low"]), 2),
                "Close": round(float(row["Close"]), 2),
                "Volume": float(row["Volume"]),
            }
            if "SMA_9" in row and pd.notna(row["SMA_9"]):
                entry["SMA_9"] = round(float(row["SMA_9"]), 2)
            if "SMA_50" in row and pd.notna(row["SMA_50"]):
                entry["SMA_50"] = round(float(row["SMA_50"]), 2)
            if "Signal" in row:
                entry["Signal"] = str(row["Signal"])
            ohlcv_records.append(entry)

    return {
        "ticker": clean_ticker,
        "data_found": True,
        "record_count": len(df_sliced),
        "results": results,
        "ohlcv": ohlcv_records,
    }


@app.post("/engine/backtest")
async def execute_backtest(req: BacktestRequest):
    async with httpx.AsyncClient() as client:
        tasks = [_process_backtest_ticker(client, t, req) for t in req.tickers]
        items = await asyncio.gather(*tasks)

    successful = sum(1 for item in items if item["data_found"])
    return {
        "strategy_name": req.strategy_name,
        "requested_count": len(req.tickers),
        "successful_count": successful,
        "items": items,
    }


@app.post("/engine/scan")
async def scan_stocks(req: ScanRequest):
    candidates = []
    scanned = []

    async def _scan_one(client: httpx.AsyncClient, ticker: str):
        clean_ticker = ticker.strip().upper()
        df = await _fetch_ticker_df(client, clean_ticker, end_date=req.end_date)
        if df.empty or len(df) < req.window:
            return {"ticker": clean_ticker, "data_found": False, "buy_signal": False}
        df = add_sma(df, window=req.window)
        latest_close = float(df["Close"].iloc[-1])
        latest_sma = float(df[f"SMA_{req.window}"].iloc[-1])
        is_buy = latest_close > latest_sma
        return {
            "ticker": clean_ticker,
            "data_found": True,
            "close": round(latest_close, 2),
            "sma": round(latest_sma, 2),
            "window": req.window,
            "buy_signal": is_buy,
        }

    async with httpx.AsyncClient() as client:
        results = await asyncio.gather(*[_scan_one(client, t) for t in req.tickers])

    for item in results:
        scanned.append(item)
        if item.get("buy_signal"):
            candidates.append(item)

    return {
        "window": req.window,
        "scanned": scanned,
        "buy_candidates": candidates,
    }

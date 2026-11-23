import asyncio
import datetime
from typing import Optional

import httpx
import pandas as pd
from fastapi import FastAPI, HTTPException

from shared.config import get_settings
from shared.observability import attach_observability, setup_logging
from services.engine_service.backtester import run_backtest
from services.engine_service.custom_strategy import (
    apply_portfolio_allocation,
    prepare_custom_features,
    rules_use_listing_month,
    run_custom_strategy_backtest,
    validate_custom_rules,
)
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

INTRADAY_INTERVALS = {"5m", "15m", "30m", "1h"}


async def _fetch_ticker_df(
    client: httpx.AsyncClient,
    ticker: str,
    start_date: Optional[datetime.date] = None,
    end_date: Optional[datetime.date] = None,
    market: str = "NSE",
    interval: str = "1d",
    from_listing: bool = False,
) -> pd.DataFrame:
    params: dict = {
        "market": market,
        "interval": interval,
        "from_listing": str(from_listing).lower(),
    }
    if start_date is not None and not from_listing:
        params["start_date"] = start_date.isoformat()
    if end_date is not None:
        params["end_date"] = end_date.isoformat()

    url = f"{settings.MARKET_DATA_SERVICE_URL}/market/historical/{ticker}"
    resp = await client.get(url, params=params, timeout=45.0)
    if resp.status_code != 200:
        return pd.DataFrame()

    records = resp.json().get("records", [])
    if not records:
        return pd.DataFrame()

    df = pd.DataFrame(records)
    if interval in INTRADAY_INTERVALS:
        df["Date"] = pd.to_datetime(df["Date"])
    else:
        df["Date"] = pd.to_datetime(df["Date"]).dt.date
    df = df.set_index("Date").sort_index(ascending=True)
    return df


async def _process_backtest_ticker(client: httpx.AsyncClient, ticker: str, req: BacktestRequest) -> dict:
    clean_ticker = ticker.strip().upper()
    is_intraday = req.interval in INTRADAY_INTERVALS

    # Load full listing history whenever "All History" is selected OR Listing Month High is needed
    needs_listing_history = req.from_listing or (
        not req.data_only
        and not is_intraday
        and (
            req.strategy_name == "Listing_Month"
            or (req.strategy_name == "Custom" and rules_use_listing_month(req.buy_rule, req.sell_rule))
        )
    )

    df_full = await _fetch_ticker_df(
        client,
        clean_ticker,
        start_date=None if needs_listing_history else req.start_date,
        end_date=req.end_date,
        market=req.market,
        interval=req.interval,
        from_listing=needs_listing_history,
    )
    if df_full.empty:
        return {
            "ticker": clean_ticker,
            "data_found": False,
            "record_count": 0,
            "results": None,
            "ohlcv": [],
        }

    if not req.data_only:
        if req.strategy_name == "SMA_9":
            df_full = add_sma(df_full, window=9)
            df_full = apply_sma_strategy(df_full, sma_col="SMA_9")
        elif req.strategy_name == "Listing_Month":
            df_full = add_listing_month_strategy_features(df_full)
        elif req.strategy_name == "Custom":
            df_full = prepare_custom_features(df_full, req.buy_rule or "", req.sell_rule or "")

    # Slice to requested range (unless All History was chosen)
    df_sliced = df_full.copy()
    idx_dates = pd.to_datetime(df_sliced.index).date if is_intraday else df_sliced.index
    mask = pd.Series(True, index=df_sliced.index)
    if not req.from_listing and req.start_date is not None:
        mask &= idx_dates >= req.start_date
    if req.end_date is not None:
        mask &= idx_dates <= req.end_date
    df_sliced = df_sliced.loc[mask].copy()

    if df_sliced.empty:
        return {
            "ticker": clean_ticker,
            "data_found": False,
            "record_count": 0,
            "results": None,
            "ohlcv": [],
        }

    results = None
    if not req.data_only:
        if req.strategy_name == "Custom":
            results = run_custom_strategy_backtest(
                df_sliced,
                ticker=clean_ticker,
                buy_rule=req.buy_rule or "",
                sell_rule=req.sell_rule or "",
                is_intraday=is_intraday,
            )
        else:
            results = run_backtest(df_sliced, ticker=clean_ticker, strategy_name=req.strategy_name)

    ohlcv_records = []
    if req.include_ohlcv or req.data_only:
        df_out = df_sliced.reset_index()
        for _, row in df_out.iterrows():
            dt_val = row["Date"]
            if is_intraday and hasattr(dt_val, "strftime"):
                dt_str = dt_val.strftime("%Y-%m-%d %H:%M")
            elif hasattr(dt_val, "isoformat"):
                dt_str = dt_val.isoformat()[:10]
            else:
                dt_str = str(dt_val)

            ohlcv_records.append(
                {
                    "Date": dt_str,
                    "Open": round(float(row["Open"]), 2),
                    "High": round(float(row["High"]), 2),
                    "Low": round(float(row["Low"]), 2),
                    "Close": round(float(row["Close"]), 2),
                    "Volume": int(round(float(row["Volume"]))),
                }
            )

    return {
        "ticker": clean_ticker,
        "data_found": True,
        "record_count": len(df_sliced),
        "results": results,
        "ohlcv": ohlcv_records,
    }


@app.post("/engine/backtest")
async def execute_backtest(req: BacktestRequest):
    if not req.data_only and req.strategy_name == "Custom":
        try:
            validate_custom_rules(req.buy_rule, req.sell_rule)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    async with httpx.AsyncClient() as client:
        tasks = [_process_backtest_ticker(client, t, req) for t in req.tickers]
        items = await asyncio.gather(*tasks)

    successful = sum(1 for item in items if item["data_found"])

    all_trades: list[dict] = []
    if not req.data_only:
        for item in items:
            if item["data_found"] and item.get("results") and item["results"].get("trades"):
                all_trades.extend(item["results"]["trades"])

    allocated_trades, portfolio_summary = apply_portfolio_allocation(
        all_trades=all_trades,
        allocation_strategy=req.allocation_strategy,
        total_capital=req.total_capital,
        fixed_limit=req.fixed_limit,
        num_tickers=max(successful, len(req.tickers)),
    )

    return {
        "strategy_name": req.strategy_name,
        "requested_count": len(req.tickers),
        "successful_count": successful,
        "items": items,
        "all_trades": allocated_trades,
        "portfolio_summary": portfolio_summary,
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

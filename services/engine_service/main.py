import asyncio
import datetime
from typing import Optional

import httpx
import pandas as pd
from fastapi import FastAPI, HTTPException
from prometheus_client import Counter, Gauge

from shared.config import get_settings
from shared.observability import attach_observability, setup_logging
from services.engine_service.backtester import run_backtest
from services.engine_service.concurrency import BacktestConcurrencySemaphore
from services.engine_service.custom_strategy import (
    apply_portfolio_allocation,
    evaluate_custom_strategy_state,
    evaluate_latest_custom_signals,
    prepare_custom_features,
    rules_use_listing_month,
    run_custom_strategy_backtest,
    validate_custom_rules,
)
from services.engine_service.indicators import add_sma
from services.engine_service.schemas import BacktestRequest, ScanRequest, SignalEvaluationRequest
from services.engine_service.strategies import (
    add_listing_month_strategy_features,
    apply_sma_strategy,
)

logger = setup_logging("engine-service")
settings = get_settings()

app = FastAPI(title="Trade One - Quant Engine & Scanner Service", version="2.0.0")
attach_observability(app, "engine-service")

BACKTESTS_TOTAL = Counter(
    "tradeone_backtests_total",
    "Total backtests executed by strategy and market",
    ["strategy", "market"],
)
BACKTESTS_IN_FLIGHT = Gauge(
    "tradeone_backtests_in_flight",
    "Number of backtest requests currently executing",
)
BACKTESTS_REJECTED_TOTAL = Counter(
    "tradeone_backtests_rejected_total",
    "Total backtest requests rejected due to concurrency limit",
)

backtest_semaphore = BacktestConcurrencySemaphore.from_env()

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


def _estimate_warmup_days(req: BacktestRequest) -> int:
    """Calculate calendar days needed before start_date so rolling/EMA indicators and crossovers warm up."""
    if req.data_only or req.from_listing or req.start_date is None:
        return 0

    needed_bars = 2
    if req.strategy_name == "SMA_9":
        needed_bars = 15
    elif req.strategy_name == "Custom":
        buy_branches, sell_branches = validate_custom_rules(req.buy_rule, req.sell_rule)
        for branch in buy_branches + sell_branches:
            for comp in branch.comparisons:
                for operand in (comp.left, comp.right):
                    if operand.indicator:
                        ind_type, window = operand.indicator
                        req_bars = (window * 2) if ind_type == "EMA" else (window + 10)
                        needed_bars = max(needed_bars, req_bars)
                    elif operand.col_name in {"MACD_Line", "MACD_Signal", "MACD_Hist"}:
                        needed_bars = max(needed_bars, 60)
                    elif operand.col_name in {"Prev_Close", "Prev_High", "Prev_Low", "Prev_Volume"}:
                        needed_bars = max(needed_bars, 5)

    if req.interval in {"5m", "15m", "30m"}:
        return 59
    if req.interval == "1h":
        return max(30, int(needed_bars / 5) + 15)
    if req.interval == "1wk":
        return needed_bars * 7 + 30
    if req.interval == "1mo":
        return needed_bars * 32 + 60
    return int(needed_bars * 1.65) + 15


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

    warmup_days = _estimate_warmup_days(req)
    fetch_start_date = (
        max(datetime.date(1995, 1, 1), req.start_date - datetime.timedelta(days=warmup_days))
        if (not needs_listing_history and req.start_date is not None and warmup_days > 0)
        else req.start_date
    )

    df_full = await _fetch_ticker_df(
        client,
        clean_ticker,
        start_date=None if needs_listing_history else fetch_start_date,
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

    # Slice to requested range (unless All History was chosen), preserving the bar right before start_date for Day-1 crossovers
    idx_dates = pd.to_datetime(df_full.index).date if is_intraday else df_full.index
    pre_slice = pd.DataFrame()
    mask = pd.Series(True, index=df_full.index)
    if not req.from_listing and req.start_date is not None:
        pre_slice = df_full.loc[idx_dates < req.start_date]
        mask &= idx_dates >= req.start_date
    if req.end_date is not None:
        mask &= idx_dates <= req.end_date
    df_sliced = df_full.loc[mask].copy()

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
        BACKTESTS_TOTAL.labels(strategy=req.strategy_name, market=req.market).inc()
        if req.strategy_name == "Custom":
            initial_prev_row = pre_slice.iloc[-1] if not pre_slice.empty else None
            initial_prev_date = pre_slice.index[-1] if not pre_slice.empty else None
            results = run_custom_strategy_backtest(
                df_sliced,
                ticker=clean_ticker,
                buy_rule=req.buy_rule or "",
                sell_rule=req.sell_rule or "",
                is_intraday=is_intraday,
                initial_prev_row=initial_prev_row,
                initial_prev_date=initial_prev_date,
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

    token = await backtest_semaphore.acquire()
    if token is None:
        BACKTESTS_REJECTED_TOTAL.inc()
        raise HTTPException(
            status_code=429,
            detail=(
                f"Backtest engine is at capacity (max {backtest_semaphore.max_concurrency} "
                "concurrent runs). Please retry in a few seconds."
            ),
            headers={"Retry-After": "5"},
        )

    BACKTESTS_IN_FLIGHT.inc()
    try:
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
    finally:
        BACKTESTS_IN_FLIGHT.dec()
        await backtest_semaphore.release(token)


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


def _normalize_signal_ticker(ticker: str, market: str) -> str:
    clean = (ticker or "").strip().upper()
    mkt = (market or "NSE").strip().upper()
    if mkt == "NSE" and clean.endswith(".NS"):
        return clean[:-3]
    if mkt == "BSE" and clean.endswith(".BO"):
        return clean[:-3]
    return clean


def _normalize_rule_text(rule: Optional[str]) -> str:
    txt = (rule or "").strip()
    return "" if txt.lower() == "default" else txt


def _failed_signal_item(ticker: str, err_msg: str) -> dict:
    return {
        "ticker": ticker,
        "data_found": False,
        "close": None,
        "limit_price": None,
        "signal_date": None,
        "buy_signal": False,
        "sell_signal": False,
        "entry_met": False,
        "exit_met": False,
        "is_fresh_entry": False,
        "still_holding": False,
        "entry_trigger_date": None,
        "position_status": "Data Lookup Failed",
        "preview_status": "Data Lookup Failed",
        "buy_reason": "",
        "sell_reason": "",
        "signal_reason": err_msg,
        "reason": err_msg,
        "error": err_msg,
    }


async def _evaluate_one_signal(client: httpx.AsyncClient, ticker: str, req: SignalEvaluationRequest) -> dict:
    clean_ticker = _normalize_signal_ticker(ticker, req.market)
    buy_rule_txt = _normalize_rule_text(req.buy_rule)
    sell_rule_txt = _normalize_rule_text(req.sell_rule)
    has_custom_rules = bool(buy_rule_txt or sell_rule_txt)
    needs_listing_history = req.strategy_name == "Listing_Month" or rules_use_listing_month(buy_rule_txt, sell_rule_txt)
    fetch_start = None if needs_listing_history else (datetime.date.today() - datetime.timedelta(days=1500))

    try:
        df = await _fetch_ticker_df(
            client,
            clean_ticker,
            start_date=fetch_start,
            market=req.market,
            interval="1d",
            from_listing=needs_listing_history,
        )
    except Exception as exc:
        logger.warning(f"Signal data fetch failed ticker={clean_ticker} market={req.market}: {exc}")
        return _failed_signal_item(clean_ticker, f"Market data lookup failed for '{clean_ticker}' ({req.market}): {exc}")

    if df.empty:
        return _failed_signal_item(clean_ticker, f"No market data found for '{clean_ticker}' ({req.market})")

    close_p = round(float(df["Close"].iloc[-1]), 2)
    last_idx = df.index[-1]
    signal_date = last_idx.isoformat()[:10] if hasattr(last_idx, "isoformat") else str(last_idx)[:10]
    pos = req.open_positions.get(clean_ticker)
    entry_price = pos.entry_price if pos else None
    entry_date = pos.entry_date if pos else None

    try:
        if has_custom_rules:
            res = evaluate_custom_strategy_state(
                df_full=df,
                buy_rule=buy_rule_txt,
                sell_rule=sell_rule_txt,
                entry_price=entry_price,
                entry_date=entry_date,
            )
            return {
                "ticker": clean_ticker,
                "data_found": True,
                "close": close_p,
                "limit_price": res["limit_price"],
                "signal_date": res.get("signal_date") or signal_date,
                "buy_signal": bool(res["buy_signal"]),
                "sell_signal": bool(res["sell_signal"]),
                "entry_met": bool(res["entry_met"]),
                "exit_met": bool(res["exit_met"]),
                "is_fresh_entry": bool(res.get("is_fresh_entry")),
                "still_holding": bool(res.get("still_holding")),
                "entry_trigger_date": res.get("entry_trigger_date"),
                "position_status": res.get("position_status", "Watching"),
                "preview_status": res.get("position_status", "Watching"),
                "buy_reason": res.get("buy_reason", ""),
                "sell_reason": res.get("sell_reason", ""),
                "signal_reason": res.get("signal_reason", res["reason"]),
                "reason": res["reason"],
                "error": None,
            }

        if req.strategy_name == "Listing_Month":
            df_feat = add_listing_month_strategy_features(df)
            bt = run_backtest(df_feat, ticker=clean_ticker, strategy_name="Listing_Month")
            trades = bt.get("trades", [])
            last_trade = trades[-1] if trades else None
            curr = df_feat.iloc[-1]
            lm_high = curr.get("Listing_Month_High")
            limit_price = round(float(lm_high) * 1.05, 2) if pd.notna(lm_high) else close_p

            # Check explicit open position exit first, then backtest latest exit, then Still Holding / fresh arm
            if entry_price and entry_price > 0 and float(curr["High"]) >= entry_price * 1.5:
                sell_reason = "Lock Ticker on 50% Profit"
                return {
                    "ticker": clean_ticker,
                    "data_found": True,
                    "close": close_p,
                    "limit_price": close_p,
                    "signal_date": signal_date,
                    "buy_signal": False,
                    "sell_signal": True,
                    "entry_met": False,
                    "exit_met": True,
                    "is_fresh_entry": False,
                    "still_holding": False,
                    "entry_trigger_date": entry_date,
                    "position_status": "SELL Ready",
                    "preview_status": "SELL Ready",
                    "buy_reason": "",
                    "sell_reason": sell_reason,
                    "signal_reason": sell_reason,
                    "reason": f"SELL: {sell_reason}",
                    "error": None,
                }

            if last_trade and last_trade.get("Exit Date") == signal_date:
                sell_reason = str(last_trade.get("Status") or "Listing Month Exit")
                return {
                    "ticker": clean_ticker,
                    "data_found": True,
                    "close": close_p,
                    "limit_price": close_p,
                    "signal_date": signal_date,
                    "buy_signal": False,
                    "sell_signal": True,
                    "entry_met": False,
                    "exit_met": True,
                    "is_fresh_entry": False,
                    "still_holding": False,
                    "entry_trigger_date": last_trade.get("Entry Date"),
                    "position_status": "SELL Ready",
                    "preview_status": "SELL Ready",
                    "buy_reason": "",
                    "sell_reason": sell_reason,
                    "signal_reason": sell_reason,
                    "reason": f"SELL: {sell_reason}",
                    "error": None,
                }

            if last_trade and last_trade.get("Status") == "Still Holding":
                entry_dt = str(last_trade.get("Entry Date") or signal_date)
                is_fresh = entry_dt == signal_date
                pos_status = "BUY Ready (Fresh)" if is_fresh else f"BUY Ready (Holding since {entry_dt})"
                sig_reason = (
                    "Close Is Greater Than (>) Listing Month High"
                    if is_fresh
                    else f"Listing Month Breakout — Still Holding since {entry_dt}"
                )
                return {
                    "ticker": clean_ticker,
                    "data_found": True,
                    "close": close_p,
                    "limit_price": limit_price if is_fresh else close_p,
                    "signal_date": signal_date,
                    "buy_signal": True,
                    "sell_signal": False,
                    "entry_met": True,
                    "exit_met": False,
                    "is_fresh_entry": is_fresh,
                    "still_holding": not is_fresh,
                    "entry_trigger_date": entry_dt,
                    "position_status": pos_status,
                    "preview_status": pos_status,
                    "buy_reason": sig_reason,
                    "sell_reason": "",
                    "signal_reason": sig_reason,
                    "reason": f"BUY: {sig_reason}",
                    "error": None,
                }

            if pd.notna(lm_high) and float(curr["Close"]) > float(lm_high):
                sig_reason = "Close Is Greater Than (>) Listing Month High"
                return {
                    "ticker": clean_ticker,
                    "data_found": True,
                    "close": close_p,
                    "limit_price": limit_price,
                    "signal_date": signal_date,
                    "buy_signal": True,
                    "sell_signal": False,
                    "entry_met": True,
                    "exit_met": False,
                    "is_fresh_entry": True,
                    "still_holding": False,
                    "entry_trigger_date": signal_date,
                    "position_status": "BUY Ready (Fresh)",
                    "preview_status": "BUY Ready (Fresh)",
                    "buy_reason": sig_reason,
                    "sell_reason": "",
                    "signal_reason": sig_reason,
                    "reason": f"BUY: {sig_reason}",
                    "error": None,
                }

            return {
                "ticker": clean_ticker,
                "data_found": True,
                "close": close_p,
                "limit_price": limit_price,
                "signal_date": signal_date,
                "buy_signal": False,
                "sell_signal": False,
                "entry_met": False,
                "exit_met": False,
                "is_fresh_entry": False,
                "still_holding": False,
                "entry_trigger_date": None,
                "position_status": "Watching",
                "preview_status": "Watching",
                "buy_reason": "",
                "sell_reason": "",
                "signal_reason": "No active signal",
                "reason": "Listing_Month preset evaluation",
                "error": None,
            }

        # Default preset: SMA_9 (synced with backtester Still Holding state)
        df_sma = apply_sma_strategy(add_sma(df, window=9), sma_col="SMA_9")
        bt = run_backtest(df_sma, ticker=clean_ticker, strategy_name="SMA_9")
        trades = bt.get("trades", [])
        last_trade = trades[-1] if trades else None
        sig = str(df_sma["Signal"].iloc[-1]) if "Signal" in df_sma.columns else "HOLD"

        if last_trade and last_trade.get("Status") == "Still Holding":
            entry_dt = str(last_trade.get("Entry Date") or signal_date)
            is_fresh = entry_dt == signal_date
            pos_status = "BUY Ready (Fresh)" if is_fresh else f"BUY Ready (Holding since {entry_dt})"
            sig_reason = "Close > SMA(9)" if is_fresh else f"Close > SMA(9) — Still Holding since {entry_dt}"
            return {
                "ticker": clean_ticker,
                "data_found": True,
                "close": close_p,
                "limit_price": close_p,
                "signal_date": signal_date,
                "buy_signal": True,
                "sell_signal": False,
                "entry_met": True,
                "exit_met": False,
                "is_fresh_entry": is_fresh,
                "still_holding": not is_fresh,
                "entry_trigger_date": entry_dt,
                "position_status": pos_status,
                "preview_status": pos_status,
                "buy_reason": sig_reason,
                "sell_reason": "",
                "signal_reason": sig_reason,
                "reason": f"SMA_9 signal={sig}",
                "error": None,
            }

        if sig == "SELL" or (last_trade and last_trade.get("Exit Date") == signal_date):
            return {
                "ticker": clean_ticker,
                "data_found": True,
                "close": close_p,
                "limit_price": close_p,
                "signal_date": signal_date,
                "buy_signal": False,
                "sell_signal": True,
                "entry_met": False,
                "exit_met": True,
                "is_fresh_entry": False,
                "still_holding": False,
                "entry_trigger_date": last_trade.get("Entry Date") if last_trade else None,
                "position_status": "SELL Ready",
                "preview_status": "SELL Ready",
                "buy_reason": "",
                "sell_reason": "Close < SMA(9)",
                "signal_reason": "Close < SMA(9)",
                "reason": f"SMA_9 signal={sig}",
                "error": None,
            }

        return {
            "ticker": clean_ticker,
            "data_found": True,
            "close": close_p,
            "limit_price": close_p,
            "signal_date": signal_date,
            "buy_signal": False,
            "sell_signal": False,
            "entry_met": False,
            "exit_met": False,
            "is_fresh_entry": False,
            "still_holding": False,
            "entry_trigger_date": None,
            "position_status": "Watching",
            "preview_status": "Watching",
            "buy_reason": "",
            "sell_reason": "",
            "signal_reason": "No active signal",
            "reason": f"SMA_9 signal={sig}",
            "error": None,
        }
    except Exception as exc:
        logger.warning(f"Signal evaluation failed ticker={clean_ticker} strategy={req.strategy_name}: {exc}")
        return _failed_signal_item(clean_ticker, f"Rule evaluation failed for '{clean_ticker}': {exc}")


@app.post("/engine/evaluate-signals")
async def evaluate_signals(req: SignalEvaluationRequest):
    buy_rule_txt = _normalize_rule_text(req.buy_rule)
    sell_rule_txt = _normalize_rule_text(req.sell_rule)
    if buy_rule_txt or sell_rule_txt:
        try:
            from services.engine_service.custom_strategy import parse_rule_expression

            if buy_rule_txt:
                parse_rule_expression(buy_rule_txt, "buy")
            if sell_rule_txt:
                parse_rule_expression(sell_rule_txt, "sell")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    async with httpx.AsyncClient() as client:
        items = await asyncio.gather(*[_evaluate_one_signal(client, t, req) for t in req.tickers])

    return {
        "strategy_name": req.strategy_name,
        "items": items,
    }

import datetime
import json
import uuid
from typing import Any, Callable, Optional

import httpx
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy.orm import Session

from shared.config import get_settings
from shared.database import SessionLocal
from shared.models import TradeLog, User, UserStrategy
from shared.observability import setup_logging
from shared.security import decrypt_secret
from services.broker_service.kite_client import get_kite_instance, resolve_user_kite_credentials

logger = setup_logging("broker-scheduler")

_scheduler: Optional[BackgroundScheduler] = None
_CLOSED_STATUSES = {"Closed", "Skipped (No Cash)"}


def _default_signal_evaluator(payload: dict) -> dict:
    settings = get_settings()
    with httpx.Client(timeout=45.0) as client:
        resp = client.post(f"{settings.ENGINE_SERVICE_URL}/engine/evaluate-signals", json=payload)
        resp.raise_for_status()
        return resp.json()


def normalize_ticker_for_market(ticker: str, market: str = "NSE") -> str:
    clean = (ticker or "").strip().upper()
    mkt = (market or "NSE").strip().upper()
    if mkt == "NSE" and clean.endswith(".NS"):
        return clean[:-3]
    if mkt == "BSE" and clean.endswith(".BO"):
        return clean[:-3]
    return clean


def resolve_market_ticker(ticker: str, market: str = "NSE") -> str:
    base = normalize_ticker_for_market(ticker, market)
    mkt = (market or "NSE").strip().upper()
    if not base:
        return ""
    if mkt == "NSE" and "." not in base:
        return f"{base}.NS"
    if mkt == "BSE" and "." not in base:
        return f"{base}.BO"
    return base


def _compute_preview_status(
    data_found: bool,
    entry_met: bool,
    exit_met: bool,
    has_open: bool,
    error: Optional[str],
    still_holding: bool = False,
    entry_trigger_date: Optional[str] = None,
) -> str:
    if error or not data_found:
        return "Data Lookup Failed"
    if entry_met and not has_open:
        if still_holding and entry_trigger_date:
            return f"BUY AMO Ready (Holding since {entry_trigger_date})"
        return "BUY AMO Ready"
    if exit_met and has_open:
        return "SELL AMO Ready"
    if entry_met and has_open:
        return "Already Holding"
    if exit_met and not has_open:
        return "SELL Ready (Not Holding)"
    if has_open:
        return "Holding"
    return "Watching"


def _extract_evaluator_error(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError) and exc.response is not None:
        try:
            body = exc.response.json()
            if isinstance(body, dict) and body.get("detail"):
                return f"Engine evaluation error (HTTP {exc.response.status_code}): {body['detail']}"
        except Exception:
            pass
        return f"Engine evaluation error (HTTP {exc.response.status_code}): {exc.response.text or exc}"
    return f"Engine evaluation failed: {exc}"


def hydrate_scan_snapshot(snapshot: Optional[dict]) -> Optional[dict]:
    """Ensure persisted LastWatchlistScanJson snapshots always expose consistent fields."""
    if not isinstance(snapshot, dict):
        return None
    mkt = str(snapshot.get("market") or "NSE").strip().upper()
    if mkt not in ("NSE", "BSE", "US"):
        mkt = "NSE"
    hydrated_items = []
    errors: list[str] = list(snapshot.get("errors") or [])
    for raw_item in snapshot.get("evaluated") or []:
        if not isinstance(raw_item, dict):
            continue
        it = dict(raw_item)
        ticker = normalize_ticker_for_market(str(it.get("ticker", "")), mkt)
        data_found = bool(it.get("data_found"))
        entry_met = bool(it.get("entry_met") if "entry_met" in it else it.get("buy_signal")) if data_found else False
        exit_met = bool(it.get("exit_met") if "exit_met" in it else it.get("sell_signal")) if data_found else False
        has_open = bool(it.get("has_open_position"))
        err_msg = it.get("error")
        if not data_found and not err_msg:
            err_msg = it.get("reason") or f"No market data found for '{ticker}' ({mkt})"
        still_holding = bool(it.get("still_holding"))
        is_fresh_entry = bool(it.get("is_fresh_entry"))
        entry_trigger_date = it.get("entry_trigger_date")
        position_status = it.get("position_status") or (
            "Data Lookup Failed"
            if not data_found
            else "SELL Ready"
            if exit_met
            else f"BUY Ready (Holding since {entry_trigger_date})"
            if entry_met and still_holding and entry_trigger_date
            else "BUY Ready (Fresh)"
            if entry_met
            else "Watching"
        )
        it["ticker"] = ticker
        it["market"] = mkt
        it["market_ticker"] = it.get("market_ticker") or resolve_market_ticker(ticker, mkt)
        it["entry_met"] = entry_met
        it["exit_met"] = exit_met
        it["buy_signal"] = entry_met
        it["sell_signal"] = exit_met
        it["is_fresh_entry"] = is_fresh_entry
        it["still_holding"] = still_holding
        it["entry_trigger_date"] = entry_trigger_date
        it["position_status"] = position_status
        it["signal_reason"] = (
            it.get("signal_reason")
            or it.get("buy_reason")
            or it.get("sell_reason")
            or it.get("reason")
            or ""
        )
        it["error"] = err_msg
        it["preview_status"] = it.get("preview_status") or _compute_preview_status(
            data_found,
            entry_met,
            exit_met,
            has_open,
            err_msg,
            still_holding=still_holding,
            entry_trigger_date=entry_trigger_date,
        )
        hydrated_items.append(it)
        if err_msg:
            formatted = f"{ticker}: {err_msg}"
            if formatted not in errors:
                errors.append(formatted)
    out = dict(snapshot)
    out["market"] = mkt
    out["watchlist"] = [normalize_ticker_for_market(t, mkt) for t in (snapshot.get("watchlist") or []) if str(t).strip()]
    out["evaluated"] = hydrated_items
    out["buy_candidates"] = [it for it in hydrated_items if it.get("entry_met")]
    out["sell_candidates"] = [it for it in hydrated_items if it.get("exit_met")]
    out["errors"] = errors
    return out


def _parse_watchlist(raw: Optional[str], market: str = "NSE") -> list[str]:
    if not raw:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for part in raw.split(","):
        sym = normalize_ticker_for_market(part, market)
        if sym and sym not in seen:
            seen.add(sym)
            out.append(sym)
    return out


def _resolve_strategy_tickers(
    strat: UserStrategy,
    open_tickers: list[str],
    tickers_override: Optional[list[str]],
    user_watchlist: Optional[list[str]] = None,
    market: str = "NSE",
) -> list[str]:
    settings = get_settings()
    raw_list: list[str] = []

    if tickers_override:
        raw_list = list(tickers_override)
    elif user_watchlist:
        raw_list = list(user_watchlist) + list(open_tickers)
    else:
        strat_ticker = (strat.Ticker or "").strip().upper()
        if strat_ticker and strat_ticker != "PORTFOLIO":
            raw_list = [part.strip().upper() for part in strat_ticker.split(",") if part.strip()] + list(open_tickers)
        else:
            watchlist = [w.strip().upper() for w in settings.AUTO_TRADE_WATCHLIST.split(",") if w.strip()]
            raw_list = watchlist + list(open_tickers)

    seen: set[str] = set()
    unique: list[str] = []
    for sym in raw_list:
        clean = normalize_ticker_for_market(sym, market)
        if clean and clean not in seen:
            seen.add(clean)
            unique.append(clean)
    return unique


def _execute_limit_amo(
    user: User,
    mode: str,
    ticker: str,
    transaction_type: str,
    quantity: int,
    limit_price: float,
    kite_factory: Callable[..., Any],
    variety: str = "AMO",
) -> dict:
    """Execute a PAPER or LIVE Limit order (AMO or regular); never returns confirmed=True without an order_id."""
    order_variety_label = "AMO" if variety.strip().lower() == "amo" else "REGULAR"
    if mode == "PAPER":
        paper_id = f"PAPER-{uuid.uuid4().hex[:12].upper()}"
        return {
            "confirmed": True,
            "order_id": paper_id,
            "mode": "PAPER",
            "reason": f"Paper Limit {order_variety_label} confirmed",
        }

    access_token = decrypt_secret(user.KiteAccessTokenEncrypted)
    api_key, _, _ = resolve_user_kite_credentials(user)
    if not access_token or not api_key:
        return {
            "confirmed": False,
            "order_id": None,
            "mode": "LIVE",
            "reason": "Kite API key or daily access token missing; skipped without logging.",
        }

    try:
        kite = kite_factory(access_token=access_token, api_key=api_key)
        kite_variety = kite.VARIETY_AMO if order_variety_label == "AMO" else kite.VARIETY_REGULAR
        order_id = kite.place_order(
            variety=kite_variety,
            exchange=kite.EXCHANGE_NSE,
            tradingsymbol=ticker,
            transaction_type=transaction_type,
            quantity=quantity,
            product=kite.PRODUCT_CNC,
            order_type=kite.ORDER_TYPE_LIMIT,
            price=round(float(limit_price), 2),
        )
        if not order_id:
            return {
                "confirmed": False,
                "order_id": None,
                "mode": "LIVE",
                "reason": "Broker returned empty order_id; skipped without logging.",
            }
        return {
            "confirmed": True,
            "order_id": str(order_id),
            "mode": "LIVE",
            "reason": f"Live Limit {order_variety_label} confirmed",
        }
    except Exception as exc:
        logger.warning(f"Live {order_variety_label} order failed uid={user.UserID} ticker={ticker} side={transaction_type}: {exc}")
        return {"confirmed": False, "order_id": None, "mode": "LIVE", "reason": str(exc)}


def _scan_user_strategies(
    db: Session,
    user: User,
    strategies: list[UserStrategy],
    tickers_override: Optional[list[str]],
    quantity: int,
    auto_execute: bool,
    variety: str,
    evaluator: Callable[[dict], dict],
    kite_factory: Callable[..., Any],
    user_watchlist: Optional[list[str]] = None,
    market: str = "NSE",
) -> tuple[list[dict], list[dict]]:
    """Evaluate a user's strategies, optionally execute PAPER/LIVE orders, and return (evaluated, executions)."""
    today_iso = datetime.date.today().isoformat()
    mode = (user.AutoTradeMode or "PAPER").strip().upper()
    if mode not in ("PAPER", "LIVE"):
        mode = "PAPER"
    clean_market = (market or "NSE").strip().upper()
    if clean_market not in ("NSE", "BSE", "US"):
        clean_market = "NSE"

    open_trades = (
        db.query(TradeLog)
        .filter(TradeLog.UserID == user.UserID, TradeLog.ExitDate.is_(None))
        .order_by(TradeLog.TradeID.desc())
        .all()
    )
    open_by_ticker: dict[str, TradeLog] = {}
    for tr in open_trades:
        if (tr.Status or "") in _CLOSED_STATUSES:
            continue
        t_sym = normalize_ticker_for_market(tr.Ticker or "", clean_market)
        if t_sym and t_sym not in open_by_ticker:
            open_by_ticker[t_sym] = tr

    evaluated_items: list[dict] = []
    executions: list[dict] = []
    variety_tag = "AMO" if variety.strip().lower() == "amo" else "REGULAR"

    for strat in strategies:
        scan_tickers = _resolve_strategy_tickers(
            strat,
            list(open_by_ticker.keys()),
            tickers_override,
            user_watchlist=user_watchlist,
            market=clean_market,
        )
        if not scan_tickers:
            continue

        open_positions = {
            sym: {"entry_price": float(tr.EntryPrice), "entry_date": tr.EntryDate}
            for sym, tr in open_by_ticker.items()
            if sym in scan_tickers and tr.EntryPrice and tr.EntryPrice > 0
        }

        try:
            eval_resp = evaluator(
                {
                    "tickers": scan_tickers,
                    "strategy_name": strat.StrategyName,
                    "buy_rule": strat.BuyRule,
                    "sell_rule": strat.SellRule,
                    "open_positions": open_positions,
                    "market": clean_market,
                }
            )
        except Exception as exc:
            err_msg = _extract_evaluator_error(exc)
            logger.error(f"Signal evaluation failed uid={user.UserID} strategy={strat.StrategyName}: {err_msg}")
            for sym in scan_tickers:
                open_tr = open_by_ticker.get(sym)
                evaluated_items.append(
                    {
                        "strategy": strat.StrategyName,
                        "ticker": sym,
                        "market_ticker": resolve_market_ticker(sym, clean_market),
                        "market": clean_market,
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
                        "error": err_msg,
                        "signal_reason": err_msg,
                        "buy_reason": "",
                        "sell_reason": "",
                        "reason": err_msg,
                        "has_open_position": open_tr is not None,
                        "entry_price": float(open_tr.EntryPrice) if open_tr and open_tr.EntryPrice is not None else None,
                        "entry_date": open_tr.EntryDate if open_tr else None,
                    }
                )
                if auto_execute:
                    executions.append(
                        {
                            "user_id": user.UserID,
                            "strategy": strat.StrategyName,
                            "ticker": sym,
                            "side": "SCAN",
                            "mode": mode,
                            "executed": False,
                            "order_id": None,
                            "reason": err_msg,
                        }
                    )
            continue

        returned_tickers: set[str] = set()
        for item in eval_resp.get("items", []):
            ticker = normalize_ticker_for_market(str(item.get("ticker", "")), clean_market)
            if not ticker:
                continue
            returned_tickers.add(ticker)

            open_tr = open_by_ticker.get(ticker)
            has_open = open_tr is not None
            data_found = bool(item.get("data_found"))
            entry_met = bool(item.get("entry_met") if "entry_met" in item else item.get("buy_signal")) if data_found else False
            exit_met = bool(item.get("exit_met") if "exit_met" in item else item.get("sell_signal")) if data_found else False
            still_holding = bool(item.get("still_holding")) if data_found else False
            is_fresh_entry = bool(item.get("is_fresh_entry")) if data_found else False
            entry_trigger_date = item.get("entry_trigger_date") if data_found else None
            item_error = item.get("error")
            if not data_found and not item_error:
                item_error = item.get("reason") or f"No market data found for '{ticker}' ({clean_market})"
            position_status = item.get("position_status") or (
                "Data Lookup Failed"
                if not data_found
                else "SELL Ready"
                if exit_met
                else f"BUY Ready (Holding since {entry_trigger_date})"
                if entry_met and still_holding and entry_trigger_date
                else "BUY Ready (Fresh)"
                if entry_met
                else "Watching"
            )
            signal_reason = (
                item.get("signal_reason")
                or item.get("buy_reason")
                or item.get("sell_reason")
                or item.get("reason")
                or ""
            )
            preview_status = _compute_preview_status(
                data_found,
                entry_met,
                exit_met,
                has_open,
                item_error,
                still_holding=still_holding,
                entry_trigger_date=entry_trigger_date,
            )

            evaluated_items.append(
                {
                    "strategy": strat.StrategyName,
                    "ticker": ticker,
                    "market_ticker": resolve_market_ticker(ticker, clean_market),
                    "market": clean_market,
                    "data_found": data_found,
                    "close": item.get("close"),
                    "limit_price": item.get("limit_price"),
                    "signal_date": item.get("signal_date"),
                    "buy_signal": entry_met,
                    "sell_signal": exit_met,
                    "entry_met": entry_met,
                    "exit_met": exit_met,
                    "is_fresh_entry": is_fresh_entry,
                    "still_holding": still_holding,
                    "entry_trigger_date": entry_trigger_date,
                    "position_status": position_status,
                    "preview_status": preview_status,
                    "error": item_error,
                    "signal_reason": signal_reason,
                    "buy_reason": item.get("buy_reason") or "",
                    "sell_reason": item.get("sell_reason") or "",
                    "reason": item.get("reason", ""),
                    "has_open_position": has_open,
                    "entry_price": float(open_tr.EntryPrice) if open_tr and open_tr.EntryPrice is not None else None,
                    "entry_date": open_tr.EntryDate if open_tr else None,
                }
            )

            if not data_found:
                continue

            close_p = float(item.get("close") or 0.0)
            limit_p = round(float(item.get("limit_price") or close_p), 2)
            if limit_p <= 0:
                continue

            # BUY signal (only if not currently holding an open trade on this ticker)
            if item.get("buy_signal") and ticker not in open_by_ticker:
                if not auto_execute:
                    executions.append(
                        {
                            "user_id": user.UserID,
                            "strategy": strat.StrategyName,
                            "ticker": ticker,
                            "side": "BUY",
                            "mode": mode,
                            "price": limit_p,
                            "executed": False,
                            "order_id": None,
                            "reason": "Dry-run scan only",
                        }
                    )
                    continue

                exec_res = _execute_limit_amo(
                    user=user,
                    mode=mode,
                    ticker=ticker,
                    transaction_type="BUY",
                    quantity=quantity,
                    limit_price=limit_p,
                    kite_factory=kite_factory,
                    variety=variety_tag,
                )
                if exec_res["confirmed"]:
                    trade = TradeLog(
                        UserID=user.UserID,
                        BrokerOrderID=exec_res["order_id"],
                        Ticker=ticker,
                        EntryDate=today_iso,
                        EntryPrice=limit_p,
                        ExitDate=None,
                        ExitPrice=None,
                        PnL=None,
                        BarsHeld=0,
                        OrderStatus=f"PAPER ({variety_tag} BUY)" if mode == "PAPER" else f"Submitted ({variety_tag})",
                        Status="Paper Executed" if mode == "PAPER" else "Strategy Triggered",
                    )
                    db.add(trade)
                    db.commit()
                    db.refresh(trade)
                    open_by_ticker[ticker] = trade

                executions.append(
                    {
                        "user_id": user.UserID,
                        "strategy": strat.StrategyName,
                        "ticker": ticker,
                        "side": "BUY",
                        "mode": mode,
                        "price": limit_p,
                        "executed": exec_res["confirmed"],
                        "order_id": exec_res["order_id"],
                        "reason": exec_res["reason"],
                    }
                )

            # SELL signal (only if holding an open trade on this ticker)
            elif item.get("sell_signal") and ticker in open_by_ticker:
                if not auto_execute:
                    executions.append(
                        {
                            "user_id": user.UserID,
                            "strategy": strat.StrategyName,
                            "ticker": ticker,
                            "side": "SELL",
                            "mode": mode,
                            "price": limit_p,
                            "executed": False,
                            "order_id": None,
                            "reason": "Dry-run scan only",
                        }
                    )
                    continue

                exec_res = _execute_limit_amo(
                    user=user,
                    mode=mode,
                    ticker=ticker,
                    transaction_type="SELL",
                    quantity=quantity,
                    limit_price=limit_p,
                    kite_factory=kite_factory,
                    variety=variety_tag,
                )
                if exec_res["confirmed"]:
                    open_trade = open_by_ticker.pop(ticker)
                    open_trade.ExitDate = today_iso
                    open_trade.ExitPrice = limit_p
                    if open_trade.EntryPrice and open_trade.EntryPrice > 0:
                        open_trade.PnL = round(
                            ((limit_p - open_trade.EntryPrice) / open_trade.EntryPrice) * 100.0,
                            2,
                        )
                    open_trade.OrderStatus = (
                        f"PAPER ({variety_tag} SELL: {exec_res['order_id']})"
                        if mode == "PAPER"
                        else f"Submitted ({variety_tag} SELL: {exec_res['order_id']})"
                    )
                    open_trade.Status = "Closed"
                    db.commit()

                executions.append(
                    {
                        "user_id": user.UserID,
                        "strategy": strat.StrategyName,
                        "ticker": ticker,
                        "side": "SELL",
                        "mode": mode,
                        "price": limit_p,
                        "executed": exec_res["confirmed"],
                        "order_id": exec_res["order_id"],
                        "reason": exec_res["reason"],
                    }
                )

        # Ensure every requested ticker gets an explicit row even if omitted by the evaluator response
        for sym in scan_tickers:
            if sym not in returned_tickers:
                open_tr = open_by_ticker.get(sym)
                missing_err = f"Signal evaluation returned no result for '{sym}' ({clean_market})"
                evaluated_items.append(
                    {
                        "strategy": strat.StrategyName,
                        "ticker": sym,
                        "market_ticker": resolve_market_ticker(sym, clean_market),
                        "market": clean_market,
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
                        "error": missing_err,
                        "signal_reason": missing_err,
                        "buy_reason": "",
                        "sell_reason": "",
                        "reason": missing_err,
                        "has_open_position": open_tr is not None,
                        "entry_price": float(open_tr.EntryPrice) if open_tr and open_tr.EntryPrice is not None else None,
                        "entry_date": open_tr.EntryDate if open_tr else None,
                    }
                )

    return evaluated_items, executions


def run_user_scan(
    db: Session,
    user: User,
    tickers_override: Optional[list[str]] = None,
    strategy_id: Optional[int] = None,
    auto_execute: bool = True,
    quantity: int = 1,
    variety: str = "AMO",
    market: Optional[str] = None,
    save_watchlist: bool = True,
    require_saved_watchlist: bool = False,
    signal_evaluator: Optional[Callable[[dict], dict]] = None,
    kite_factory: Callable[..., Any] = get_kite_instance,
) -> dict:
    """Run an on-demand strategy scan for one user, honoring their PAPER/LIVE AutoTradeMode and watchlist."""
    evaluator = signal_evaluator or _default_signal_evaluator
    mode = (user.AutoTradeMode or "PAPER").strip().upper()
    if mode not in ("PAPER", "LIVE"):
        mode = "PAPER"

    effective_market = (market or getattr(user, "AutoTradeMarket", None) or "NSE").strip().upper()
    if effective_market not in ("NSE", "BSE", "US"):
        effective_market = "NSE"

    effective_strat_id = strategy_id if strategy_id is not None else getattr(user, "AutoTradeStrategyID", None)

    if effective_strat_id is not None:
        strat = (
            db.query(UserStrategy)
            .filter(UserStrategy.StrategyID == effective_strat_id, UserStrategy.UserID == user.UserID)
            .first()
        )
        if strat is None:
            if strategy_id is not None:
                raise LookupError(f"Saved strategy #{strategy_id} not found")
            # Clear stale reference if strategy was deleted earlier
            user.AutoTradeStrategyID = None
            db.commit()
            strategies = (
                db.query(UserStrategy)
                .filter(UserStrategy.UserID == user.UserID)
                .order_by(UserStrategy.StrategyID.desc())
                .all()
            )
        else:
            strategies = [strat]
    else:
        strategies = (
            db.query(UserStrategy)
            .filter(UserStrategy.UserID == user.UserID)
            .order_by(UserStrategy.StrategyID.asc())
            .all()
        )

    if not strategies:
        # Transient SMA_9 fallback when user has no saved strategies yet
        strategies = [
            UserStrategy(
                UserID=user.UserID,
                Ticker="PORTFOLIO",
                StrategyName="SMA_9",
                BuyRule="",
                SellRule="",
            )
        ]

    # Persist per-user watchlist + selected strategy + market when scanning explicit tickers
    cleaned_override = (
        _parse_watchlist(",".join(tickers_override), market=effective_market)
        if tickers_override
        else None
    )
    user_watchlist = _parse_watchlist(getattr(user, "AutoTradeWatchlist", None), market=effective_market)
    if save_watchlist and cleaned_override:
        user.AutoTradeWatchlist = ",".join(cleaned_override)
        user_watchlist = cleaned_override
        if strategy_id is not None:
            user.AutoTradeStrategyID = strategy_id
        if market is not None:
            user.AutoTradeMarket = effective_market
        db.commit()
        db.refresh(user)

    if require_saved_watchlist and not user_watchlist:
        # Check whether user has any open positions to monitor; if not, return empty watchlist preview
        has_open = (
            db.query(TradeLog)
            .filter(TradeLog.UserID == user.UserID, TradeLog.ExitDate.is_(None))
            .first()
            is not None
        )
        if not has_open:
            return {
                "ran_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "mode": mode,
                "market": effective_market,
                "watchlist": [],
                "auto_trade_enabled": bool(user.AutoTradeEnabled),
                "auto_executed": False,
                "kite_connected": bool(user.KiteAccessTokenEncrypted),
                "strategies_evaluated": [
                    {"strategy_id": getattr(s, "StrategyID", None), "strategy_name": s.StrategyName}
                    for s in strategies
                ],
                "evaluated": [],
                "buy_candidates": [],
                "sell_candidates": [],
                "executions": [],
                "errors": [],
            }

    evaluated_items, executions = _scan_user_strategies(
        db=db,
        user=user,
        strategies=strategies,
        tickers_override=cleaned_override,
        quantity=quantity,
        auto_execute=auto_execute,
        variety=variety,
        evaluator=evaluator,
        kite_factory=kite_factory,
        user_watchlist=user_watchlist,
        market=effective_market,
    )

    errors: list[str] = []
    for it in evaluated_items:
        if it.get("error"):
            msg = f"{it['ticker']}: {it['error']}"
            if msg not in errors:
                errors.append(msg)

    result = {
        "ran_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "mode": mode,
        "market": effective_market,
        "watchlist": user_watchlist,
        "auto_trade_enabled": bool(user.AutoTradeEnabled),
        "auto_executed": bool(auto_execute),
        "kite_connected": bool(user.KiteAccessTokenEncrypted),
        "strategies_evaluated": [
            {"strategy_id": getattr(s, "StrategyID", None), "strategy_name": s.StrategyName}
            for s in strategies
        ],
        "evaluated": evaluated_items,
        "buy_candidates": [it for it in evaluated_items if it.get("entry_met")],
        "sell_candidates": [it for it in evaluated_items if it.get("exit_met")],
        "executions": executions,
        "errors": errors,
    }

    if user_watchlist or evaluated_items:
        user.LastWatchlistScanAt = result["ran_at"]
        user.LastWatchlistScanJson = json.dumps(result)
        db.commit()

    return result


def run_scheduled_scan(
    db: Session,
    tickers_override: Optional[list[str]] = None,
    quantity: int = 1,
    user_id: Optional[int] = None,
    signal_evaluator: Optional[Callable[[dict], dict]] = None,
    kite_factory: Callable[..., Any] = get_kite_instance,
) -> dict:
    """Scan active strategies for AutoTradeEnabled users, execute PAPER/LIVE AMO orders, and log confirmed receipts."""
    evaluator = signal_evaluator or _default_signal_evaluator

    query = db.query(User).filter(User.AutoTradeEnabled.is_(True))
    if user_id is not None:
        query = query.filter(User.UserID == user_id)
    users = query.order_by(User.UserID.asc()).all()

    summary: dict[str, Any] = {
        "ran_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "users_scanned": len(users),
        "executions": [],
    }

    for user in users:
        preferred_id = getattr(user, "AutoTradeStrategyID", None)
        strategies: list[UserStrategy] = []
        if preferred_id is not None:
            chosen = (
                db.query(UserStrategy)
                .filter(UserStrategy.StrategyID == preferred_id, UserStrategy.UserID == user.UserID)
                .first()
            )
            if chosen is not None:
                strategies = [chosen]
        if not strategies:
            strategies = (
                db.query(UserStrategy)
                .filter(UserStrategy.UserID == user.UserID)
                .order_by(UserStrategy.StrategyID.asc())
                .all()
            )
        user_market = (getattr(user, "AutoTradeMarket", None) or "NSE").strip().upper()
        user_watchlist = _parse_watchlist(getattr(user, "AutoTradeWatchlist", None), market=user_market)
        if not strategies:
            if not user_watchlist:
                continue
            strategies = [
                UserStrategy(
                    UserID=user.UserID,
                    Ticker="PORTFOLIO",
                    StrategyName="SMA_9",
                    BuyRule="",
                    SellRule="",
                )
            ]

        _, user_executions = _scan_user_strategies(
            db=db,
            user=user,
            strategies=strategies,
            tickers_override=tickers_override,
            quantity=quantity,
            auto_execute=True,
            variety="AMO",
            evaluator=evaluator,
            kite_factory=kite_factory,
            user_watchlist=user_watchlist,
            market=user_market,
        )
        summary["executions"].extend(user_executions)

    return summary


def warm_watchlist_caches(
    db: Session,
    fetcher: Optional[Callable[[str, str], None]] = None,
) -> dict:
    """Warm the 3-layer market data cache ONLY for tickers present in users' watchlists or open trades."""
    settings = get_settings()

    def _default_fetch(ticker: str, market: str) -> None:
        with httpx.Client(timeout=30.0) as client:
            client.get(
                f"{settings.MARKET_DATA_SERVICE_URL}/market/historical/{ticker}",
                params={"market": market, "interval": "1d"},
            )

    fetch_fn = fetcher or _default_fetch
    users = db.query(User).all()
    open_trades = db.query(TradeLog).filter(TradeLog.ExitDate.is_(None)).all()

    user_market_by_id = {
        u.UserID: (getattr(u, "AutoTradeMarket", None) or "NSE").strip().upper()
        for u in users
    }
    pairs: set[tuple[str, str]] = set()
    for u in users:
        mkt = user_market_by_id.get(u.UserID, "NSE")
        for sym in _parse_watchlist(getattr(u, "AutoTradeWatchlist", None), market=mkt):
            pairs.add((sym, mkt))
    for tr in open_trades:
        if (tr.Status or "") in _CLOSED_STATUSES:
            continue
        sym = (tr.Ticker or "").strip().upper()
        if sym:
            pairs.add((sym, user_market_by_id.get(tr.UserID, "NSE")))

    warmed = 0
    for sym, mkt in sorted(pairs):
        try:
            fetch_fn(sym, mkt)
            warmed += 1
        except Exception as exc:
            logger.warning(f"Watchlist cache warm failed ticker={sym} market={mkt}: {exc}")

    return {"tickers_requested": len(pairs), "warmed": warmed}


def run_daily_watchlist_scans(
    db: Session,
    signal_evaluator: Optional[Callable[[dict], dict]] = None,
) -> dict:
    """Scan every user's saved watchlist in dry-run mode daily (warming the 3-layer cache & saving snapshots)."""
    evaluator = signal_evaluator or _default_signal_evaluator
    users = db.query(User).order_by(User.UserID.asc()).all()
    scanned_users = 0
    total_items = 0

    for user in users:
        user_mkt = (getattr(user, "AutoTradeMarket", None) or "NSE").strip().upper()
        wl = _parse_watchlist(getattr(user, "AutoTradeWatchlist", None), market=user_mkt)
        if not wl:
            continue
        try:
            res = run_user_scan(
                db=db,
                user=user,
                tickers_override=None,
                strategy_id=None,
                auto_execute=False,
                save_watchlist=False,
                require_saved_watchlist=True,
                signal_evaluator=evaluator,
            )
            scanned_users += 1
            total_items += len(res.get("evaluated", []))
        except Exception as exc:
            logger.warning(f"Daily watchlist scan failed uid={user.UserID}: {exc}")

    return {"users_scanned": scanned_users, "tickers_evaluated": total_items}


def _scheduled_job() -> None:
    db = SessionLocal()
    try:
        res = run_scheduled_scan(db=db)
        logger.info(
            f"Scheduled 08:40 IST scan finished users={res['users_scanned']} executions={len(res['executions'])}"
        )
    except Exception as exc:
        logger.error(f"Scheduled 08:40 IST scan failed: {exc}")
    finally:
        db.close()


def _nightly_watchlist_warm_job() -> None:
    db = SessionLocal()
    try:
        warm_res = warm_watchlist_caches(db=db)
        scan_res = run_daily_watchlist_scans(db=db)
        logger.info(
            f"Daily watchlist job finished requested={warm_res['tickers_requested']} "
            f"users_scanned={scan_res['users_scanned']} evaluated={scan_res['tickers_evaluated']}"
        )
    except Exception as exc:
        logger.error(f"Daily watchlist job failed: {exc}")
    finally:
        db.close()


def create_scheduler(job_func: Callable[[], None] = _scheduled_job) -> BackgroundScheduler:
    scheduler = BackgroundScheduler(timezone="Asia/Kolkata")
    scheduler.add_job(
        job_func,
        trigger=CronTrigger(day_of_week="mon-fri", hour=8, minute=40, timezone="Asia/Kolkata"),
        id="tradeone_premarket_autotrade",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        _nightly_watchlist_warm_job,
        trigger=CronTrigger(day_of_week="mon-fri", hour=18, minute=30, timezone="Asia/Kolkata"),
        id="tradeone_watchlist_nightly_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        _nightly_watchlist_warm_job,
        trigger=CronTrigger(day_of_week="mon-fri", hour=8, minute=15, timezone="Asia/Kolkata"),
        id="tradeone_watchlist_premarket_scan",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    return scheduler


def start_scheduler() -> Optional[BackgroundScheduler]:
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        return _scheduler
    _scheduler = create_scheduler()
    _scheduler.start()
    logger.info("Auto-trade APScheduler started (08:40 Asia/Kolkata Mon-Fri)")
    return _scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        if _scheduler.running:
            _scheduler.shutdown(wait=False)
        _scheduler = None

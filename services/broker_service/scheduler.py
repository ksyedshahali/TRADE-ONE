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


def _parse_watchlist(raw: Optional[str]) -> list[str]:
    if not raw:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for part in raw.split(","):
        sym = part.strip().upper()
        if sym and sym not in seen:
            seen.add(sym)
            out.append(sym)
    return out


def _resolve_strategy_tickers(
    strat: UserStrategy,
    open_tickers: list[str],
    tickers_override: Optional[list[str]],
    user_watchlist: Optional[list[str]] = None,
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
        clean = sym.strip().upper()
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
        t_sym = (tr.Ticker or "").strip().upper()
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
            logger.error(f"Signal evaluation failed uid={user.UserID} strategy={strat.StrategyName}: {exc}")
            executions.append(
                {
                    "user_id": user.UserID,
                    "strategy": strat.StrategyName,
                    "executed": False,
                    "reason": f"Engine evaluation failed: {exc}",
                }
            )
            continue

        for item in eval_resp.get("items", []):
            ticker = str(item.get("ticker", "")).strip().upper()
            if not ticker:
                continue

            open_tr = open_by_ticker.get(ticker)
            has_open = open_tr is not None
            evaluated_items.append(
                {
                    "strategy": strat.StrategyName,
                    "ticker": ticker,
                    "market": clean_market,
                    "data_found": bool(item.get("data_found")),
                    "close": item.get("close"),
                    "limit_price": item.get("limit_price"),
                    "signal_date": item.get("signal_date"),
                    "buy_signal": bool(item.get("buy_signal")),
                    "sell_signal": bool(item.get("sell_signal")),
                    "buy_reason": item.get("buy_reason") or "",
                    "sell_reason": item.get("sell_reason") or "",
                    "reason": item.get("reason", ""),
                    "has_open_position": has_open,
                    "entry_price": float(open_tr.EntryPrice) if open_tr and open_tr.EntryPrice is not None else None,
                    "entry_date": open_tr.EntryDate if open_tr else None,
                }
            )

            if not item.get("data_found"):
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
    user_watchlist = _parse_watchlist(getattr(user, "AutoTradeWatchlist", None))
    if save_watchlist and tickers_override:
        cleaned_override = _parse_watchlist(",".join(tickers_override))
        if cleaned_override:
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
                "kite_connected": bool(user.KiteAccessTokenEncrypted),
                "strategies_evaluated": [
                    {"strategy_id": getattr(s, "StrategyID", None), "strategy_name": s.StrategyName}
                    for s in strategies
                ],
                "evaluated": [],
                "buy_candidates": [],
                "sell_candidates": [],
                "executions": [],
            }

    evaluated_items, executions = _scan_user_strategies(
        db=db,
        user=user,
        strategies=strategies,
        tickers_override=tickers_override,
        quantity=quantity,
        auto_execute=auto_execute,
        variety=variety,
        evaluator=evaluator,
        kite_factory=kite_factory,
        user_watchlist=user_watchlist,
        market=effective_market,
    )

    result = {
        "ran_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "mode": mode,
        "market": effective_market,
        "watchlist": user_watchlist,
        "auto_trade_enabled": bool(user.AutoTradeEnabled),
        "kite_connected": bool(user.KiteAccessTokenEncrypted),
        "strategies_evaluated": [
            {"strategy_id": getattr(s, "StrategyID", None), "strategy_name": s.StrategyName}
            for s in strategies
        ],
        "evaluated": evaluated_items,
        "buy_candidates": [it for it in evaluated_items if it.get("buy_signal")],
        "sell_candidates": [it for it in evaluated_items if it.get("sell_signal")],
        "executions": executions,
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
        if not strategies:
            continue

        user_watchlist = _parse_watchlist(getattr(user, "AutoTradeWatchlist", None))
        user_market = (getattr(user, "AutoTradeMarket", None) or "NSE").strip().upper()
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
        for sym in _parse_watchlist(getattr(u, "AutoTradeWatchlist", None)):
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
        wl = _parse_watchlist(getattr(user, "AutoTradeWatchlist", None))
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

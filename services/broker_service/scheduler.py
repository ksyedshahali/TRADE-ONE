import datetime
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


def _resolve_strategy_tickers(
    strat: UserStrategy,
    open_tickers: list[str],
    tickers_override: Optional[list[str]],
) -> list[str]:
    settings = get_settings()
    raw_list: list[str] = []

    if tickers_override:
        raw_list = list(tickers_override)
    else:
        strat_ticker = (strat.Ticker or "").strip().upper()
        if strat_ticker and strat_ticker != "PORTFOLIO":
            raw_list = [part.strip().upper() for part in strat_ticker.split(",") if part.strip()]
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
) -> dict:
    """Execute a PAPER or LIVE Limit AMO order; never returns confirmed=True without an order_id."""
    if mode == "PAPER":
        paper_id = f"PAPER-{uuid.uuid4().hex[:12].upper()}"
        return {"confirmed": True, "order_id": paper_id, "mode": "PAPER", "reason": "Paper Limit AMO confirmed"}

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
        order_id = kite.place_order(
            variety=kite.VARIETY_AMO,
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
        return {"confirmed": True, "order_id": str(order_id), "mode": "LIVE", "reason": "Live Limit AMO confirmed"}
    except Exception as exc:
        logger.warning(f"Live AMO order failed uid={user.UserID} ticker={ticker} side={transaction_type}: {exc}")
        return {"confirmed": False, "order_id": None, "mode": "LIVE", "reason": str(exc)}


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
    today_iso = datetime.date.today().isoformat()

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
        mode = (user.AutoTradeMode or "PAPER").strip().upper()
        if mode not in ("PAPER", "LIVE"):
            mode = "PAPER"

        strategies = (
            db.query(UserStrategy)
            .filter(UserStrategy.UserID == user.UserID)
            .order_by(UserStrategy.StrategyID.asc())
            .all()
        )
        if not strategies:
            continue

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

        for strat in strategies:
            scan_tickers = _resolve_strategy_tickers(strat, list(open_by_ticker.keys()), tickers_override)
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
                        "market": "NSE",
                    }
                )
            except Exception as exc:
                logger.error(f"Signal evaluation failed uid={user.UserID} strategy={strat.StrategyName}: {exc}")
                summary["executions"].append(
                    {
                        "user_id": user.UserID,
                        "strategy": strat.StrategyName,
                        "executed": False,
                        "reason": f"Engine evaluation failed: {exc}",
                    }
                )
                continue

            for item in eval_resp.get("items", []):
                if not item.get("data_found"):
                    continue
                ticker = str(item.get("ticker", "")).strip().upper()
                if not ticker:
                    continue

                close_p = float(item.get("close") or 0.0)
                limit_p = round(float(item.get("limit_price") or close_p), 2)
                if limit_p <= 0:
                    continue

                # BUY signal (only if not currently holding an open trade on this ticker)
                if item.get("buy_signal") and ticker not in open_by_ticker:
                    exec_res = _execute_limit_amo(
                        user=user,
                        mode=mode,
                        ticker=ticker,
                        transaction_type="BUY",
                        quantity=quantity,
                        limit_price=limit_p,
                        kite_factory=kite_factory,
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
                            OrderStatus="PAPER (AMO BUY)" if mode == "PAPER" else "Submitted (AMO)",
                            Status="Paper Executed" if mode == "PAPER" else "Strategy Triggered",
                        )
                        db.add(trade)
                        db.commit()
                        db.refresh(trade)
                        open_by_ticker[ticker] = trade

                    summary["executions"].append(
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
                    exec_res = _execute_limit_amo(
                        user=user,
                        mode=mode,
                        ticker=ticker,
                        transaction_type="SELL",
                        quantity=quantity,
                        limit_price=limit_p,
                        kite_factory=kite_factory,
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
                            f"PAPER (AMO SELL: {exec_res['order_id']})"
                            if mode == "PAPER"
                            else f"Submitted (AMO SELL: {exec_res['order_id']})"
                        )
                        open_trade.Status = "Closed"
                        db.commit()

                    summary["executions"].append(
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

    return summary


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

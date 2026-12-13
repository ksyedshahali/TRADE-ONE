from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, status
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from shared.database import check_db_connection, engine, get_db, init_db
from shared.models import TradeLog, User, UserStrategy
from shared.observability import attach_observability, setup_logging
from shared.rule_parser import parse_rule_expression
from shared.security import TokenUser, get_current_user
from services.ledger_service.schemas import StrategyCreate, TradeLogCreate

logger = setup_logging("ledger-service")


def _ensure_strategy_columns():
    """Safely adds BuyRule and SellRule columns to existing local DBs without data loss."""
    try:
        inspector = inspect(engine)
        if "UserStrategies" not in inspector.get_table_names():
            return
        existing_cols = {c["name"] for c in inspector.get_columns("UserStrategies")}
        with engine.begin() as conn:
            if "BuyRule" not in existing_cols:
                conn.execute(text("ALTER TABLE UserStrategies ADD COLUMN BuyRule TEXT"))
                logger.info("Added BuyRule column to UserStrategies")
            if "SellRule" not in existing_cols:
                conn.execute(text("ALTER TABLE UserStrategies ADD COLUMN SellRule TEXT"))
                logger.info("Added SellRule column to UserStrategies")
    except Exception as exc:
        logger.warning(f"Column check skipped: {exc}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    _ensure_strategy_columns()
    logger.info("Strategy & Trade Ledger Service started")
    yield


app = FastAPI(title="Trade One - Strategy & Trade Ledger Service", version="2.0.0", lifespan=lifespan)
attach_observability(app, "ledger-service", readiness_check=check_db_connection)


@app.post("/strategies", status_code=status.HTTP_201_CREATED)
def save_strategy(
    strat_data: StrategyCreate,
    current_user: TokenUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    clean_name = strat_data.strategy_name.strip()
    ticker = (strat_data.ticker or "PORTFOLIO").strip().upper()

    # Enforce the strict whitelist rule parser on saved strategies as well
    try:
        if strat_data.buy_rule and strat_data.buy_rule.strip() and strat_data.buy_rule.strip().lower() != "default":
            parse_rule_expression(strat_data.buy_rule, "buy")
        if strat_data.sell_rule and strat_data.sell_rule.strip() and strat_data.sell_rule.strip().lower() != "default":
            parse_rule_expression(strat_data.sell_rule, "sell")
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    is_named_rule = bool(strat_data.buy_rule or strat_data.sell_rule)

    if is_named_rule:
        existing = (
            db.query(UserStrategy)
            .filter(
                UserStrategy.UserID == current_user.user_id,
                UserStrategy.StrategyName == clean_name,
            )
            .first()
        )
        if existing:
            existing.BuyRule = strat_data.buy_rule
            existing.SellRule = strat_data.sell_rule
            existing.Ticker = ticker
            db.commit()
            return {"message": f"Strategy '{clean_name}' updated", "strategy_id": existing.StrategyID}
    else:
        existing = (
            db.query(UserStrategy)
            .filter(
                UserStrategy.UserID == current_user.user_id,
                UserStrategy.Ticker == ticker,
                UserStrategy.StrategyName == clean_name,
            )
            .first()
        )
        if existing:
            return {"message": "Strategy already saved", "strategy_id": existing.StrategyID}

    new_strategy = UserStrategy(
        UserID=current_user.user_id,
        Ticker=ticker,
        StrategyName=clean_name,
        BuyRule=strat_data.buy_rule,
        SellRule=strat_data.sell_rule,
    )
    db.add(new_strategy)
    db.commit()
    db.refresh(new_strategy)
    return {"message": f"Strategy '{clean_name}' saved successfully", "strategy_id": new_strategy.StrategyID}


@app.get("/strategies")
def get_strategies(
    current_user: TokenUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    strategies = (
        db.query(UserStrategy)
        .filter(UserStrategy.UserID == current_user.user_id)
        .order_by(UserStrategy.StrategyID.desc())
        .all()
    )
    return [
        {
            "StrategyID": s.StrategyID,
            "Ticker": s.Ticker,
            "StrategyName": s.StrategyName,
            "BuyRule": s.BuyRule or "",
            "SellRule": s.SellRule or "",
        }
        for s in strategies
    ]


@app.delete("/strategies/{strategy_id}")
def delete_strategy(
    strategy_id: int,
    current_user: TokenUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    strat = (
        db.query(UserStrategy)
        .filter(
            UserStrategy.StrategyID == strategy_id,
            UserStrategy.UserID == current_user.user_id,
        )
        .first()
    )
    if not strat:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Strategy not found")

    user = db.query(User).filter(User.UserID == current_user.user_id).first()
    if user is not None and getattr(user, "AutoTradeStrategyID", None) == strategy_id:
        user.AutoTradeStrategyID = None

    db.delete(strat)
    db.commit()
    return {"message": f"Strategy {strategy_id} deleted"}


@app.post("/trades", status_code=status.HTTP_201_CREATED)
def save_trade(
    trade_data: TradeLogCreate,
    current_user: TokenUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    new_trade = TradeLog(
        UserID=current_user.user_id,
        BrokerOrderID=trade_data.broker_order_id,
        Ticker=trade_data.ticker.strip().upper(),
        EntryDate=trade_data.entry_date,
        EntryPrice=trade_data.entry_price,
        ExitDate=trade_data.exit_date,
        ExitPrice=trade_data.exit_price,
        PnL=trade_data.pnl,
        BarsHeld=trade_data.bars_held,
        OrderStatus=trade_data.order_status,
        Status=trade_data.status,
    )
    db.add(new_trade)
    db.commit()
    db.refresh(new_trade)
    return {"message": "Trade log saved successfully", "trade_id": new_trade.TradeID}


@app.get("/trades")
def get_trades(
    current_user: TokenUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    trades = (
        db.query(TradeLog)
        .filter(TradeLog.UserID == current_user.user_id)
        .order_by(TradeLog.TradeID.desc())
        .all()
    )
    return [
        {
            "TradeID": t.TradeID,
            "Broker Order ID": t.BrokerOrderID,
            "Ticker": t.Ticker,
            "Entry Date": t.EntryDate,
            "Entry Price": t.EntryPrice,
            "Exit Date": t.ExitDate,
            "Exit Price": t.ExitPrice,
            "P&L (%)": t.PnL,
            "Bars Held": t.BarsHeld,
            "Order Status": t.OrderStatus,
            "Status": t.Status,
        }
        for t in trades
    ]

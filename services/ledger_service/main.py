from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, status
from sqlalchemy.orm import Session

from shared.database import check_db_connection, get_db, init_db
from shared.models import TradeLog, UserStrategy
from shared.observability import attach_observability, setup_logging
from shared.security import TokenUser, get_current_user
from services.ledger_service.schemas import StrategyCreate, TradeLogCreate

logger = setup_logging("ledger-service")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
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
    ticker = strat_data.ticker.strip().upper()
    existing = (
        db.query(UserStrategy)
        .filter(
            UserStrategy.UserID == current_user.user_id,
            UserStrategy.Ticker == ticker,
            UserStrategy.StrategyName == strat_data.strategy_name,
        )
        .first()
    )
    if existing:
        return {"message": "Strategy already saved", "strategy_id": existing.StrategyID}

    new_strategy = UserStrategy(
        UserID=current_user.user_id,
        Ticker=ticker,
        StrategyName=strat_data.strategy_name,
    )
    db.add(new_strategy)
    db.commit()
    db.refresh(new_strategy)
    return {"message": "Strategy saved successfully", "strategy_id": new_strategy.StrategyID}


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
        {"StrategyID": s.StrategyID, "Ticker": s.Ticker, "StrategyName": s.StrategyName}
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

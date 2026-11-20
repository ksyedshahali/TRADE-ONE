from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from jose import jwt, JWTError

from database import get_db
from models import UserStrategy, TradeLog
from schemas import StrategyCreate, TradeLogCreate
from auth import oauth2_scheme, SECRET_KEY, ALGORITHM

router = APIRouter(tags=["Strategies"])

@router.post("/strategies")
def save_strategy(strat_data: StrategyCreate, token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)):
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username = payload.get("sub")
        if not username:
            raise HTTPException(status_code=401, detail="Invalid token")
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
        
    new_strategy = UserStrategy(
        Username=username,
        Ticker=strat_data.ticker,
        StrategyName=strat_data.strategy_name
    )
    db.add(new_strategy)
    db.commit()
    return {"message": "Strategy saved successfully"}

@router.get("/strategies")
def get_strategies(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)):
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username = payload.get("sub")
        if not username:
            raise HTTPException(status_code=401, detail="Invalid token")
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
        
    strategies = db.query(UserStrategy).filter(UserStrategy.Username == username).all()
    return [{"StrategyID": s.StrategyID, "Ticker": s.Ticker, "StrategyName": s.StrategyName} for s in strategies]

@router.post("/trades")
def save_trade(trade_data: TradeLogCreate, token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)):
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username = payload.get("sub")
        if not username:
            raise HTTPException(status_code=401, detail="Invalid token")
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
        
    new_trade = TradeLog(
        Username=username,
        Ticker=trade_data.ticker,
        EntryDate=trade_data.entry_date,
        EntryPrice=trade_data.entry_price,
        ExitDate=trade_data.exit_date,
        ExitPrice=trade_data.exit_price,
        PnL=trade_data.pnl,
        BarsHeld=trade_data.bars_held,
        OrderStatus=trade_data.order_status,
        Status=trade_data.status
    )
    db.add(new_trade)
    db.commit()
    return {"message": "Trade log saved successfully"}

@router.get("/trades")
def get_trades(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)):
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username = payload.get("sub")
        if not username:
            raise HTTPException(status_code=401, detail="Invalid token")
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
        
    trades = db.query(TradeLog).filter(TradeLog.Username == username).order_by(TradeLog.TradeID.desc()).all()
    
    return [
        {
            "Ticker": t.Ticker,
            "Entry Date": t.EntryDate,
            "Entry Price": t.EntryPrice,
            "Exit Date": t.ExitDate,
            "Exit Price": t.ExitPrice,
            "P&L (%)": t.PnL,
            "Bars Held": t.BarsHeld,
            "Order Status": t.OrderStatus,
            "Status": t.Status
        }
        for t in trades
    ]

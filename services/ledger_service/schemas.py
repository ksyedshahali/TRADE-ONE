from typing import Optional
from pydantic import BaseModel, Field


class StrategyCreate(BaseModel):
    strategy_name: str = Field(..., min_length=1, max_length=120)
    ticker: str = Field(default="PORTFOLIO", min_length=1, max_length=50)
    buy_rule: Optional[str] = Field(default=None, max_length=1000)
    sell_rule: Optional[str] = Field(default=None, max_length=1000)


class TradeLogCreate(BaseModel):
    broker_order_id: Optional[str] = None
    ticker: str = Field(..., min_length=1, max_length=50)
    entry_date: Optional[str] = None
    entry_price: Optional[float] = None
    exit_date: Optional[str] = None
    exit_price: Optional[float] = None
    pnl: Optional[float] = None
    bars_held: int = 0
    order_status: Optional[str] = None
    status: Optional[str] = None

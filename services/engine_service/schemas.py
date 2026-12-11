import datetime
from typing import Literal, Optional
from pydantic import BaseModel, Field


class BacktestRequest(BaseModel):
    tickers: list[str] = Field(..., min_length=1)
    start_date: Optional[datetime.date] = None
    end_date: Optional[datetime.date] = None
    strategy_name: Literal["SMA_9", "Listing_Month", "Custom"] = "SMA_9"
    include_ohlcv: bool = False
    data_only: bool = False
    market: str = "NSE"
    interval: str = "1d"
    from_listing: bool = False
    buy_rule: Optional[str] = Field(default=None, max_length=1000)
    sell_rule: Optional[str] = Field(default=None, max_length=1000)
    allocation_strategy: str = "Skip Capital Allocation"
    total_capital: float = 0.0
    fixed_limit: Optional[float] = None


class ScanRequest(BaseModel):
    tickers: list[str] = Field(..., min_length=1)
    window: int = Field(default=9, ge=2, le=200)
    end_date: Optional[datetime.date] = None


class OpenPositionInfo(BaseModel):
    entry_price: float = Field(..., gt=0)
    entry_date: Optional[str] = None


class SignalEvaluationRequest(BaseModel):
    tickers: list[str] = Field(..., min_length=1)
    strategy_name: str = Field(default="SMA_9", max_length=120)
    buy_rule: Optional[str] = Field(default=None, max_length=1000)
    sell_rule: Optional[str] = Field(default=None, max_length=1000)
    open_positions: dict[str, OpenPositionInfo] = Field(default_factory=dict)
    market: str = "NSE"

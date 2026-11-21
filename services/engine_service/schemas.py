import datetime
from typing import Literal, Optional
from pydantic import BaseModel, Field


class BacktestRequest(BaseModel):
    tickers: list[str] = Field(..., min_length=1)
    start_date: datetime.date
    end_date: datetime.date
    strategy_name: Literal["SMA_9", "Listing_Month"] = "SMA_9"
    include_ohlcv: bool = False


class ScanRequest(BaseModel):
    tickers: list[str] = Field(..., min_length=1)
    window: int = Field(default=9, ge=2, le=200)
    end_date: Optional[datetime.date] = None

from typing import Literal, Optional
from pydantic import BaseModel, Field, field_validator


class BrokerTokenRequest(BaseModel):
    request_token: str = Field(..., min_length=1)


class OrderRequest(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=30)
    transaction_type: Literal["BUY", "SELL"]
    quantity: int = Field(..., gt=0)
    order_type: Literal["MARKET", "LIMIT"] = "LIMIT"
    variety: Literal["regular", "amo", "REGULAR", "AMO"] = "regular"
    price: float = Field(default=0.0, ge=0.0)


class BrokerConfigUpdate(BaseModel):
    kite_api_key: Optional[str] = Field(default=None, max_length=256)
    kite_api_secret: Optional[str] = Field(default=None, max_length=256)
    request_token: Optional[str] = Field(default=None, max_length=512)
    auto_trade_enabled: Optional[bool] = None
    auto_trade_mode: Optional[Literal["PAPER", "LIVE"]] = None
    clear_credentials: bool = False

    @field_validator("auto_trade_mode", mode="before")
    @classmethod
    def _normalize_mode(cls, v):
        if v is None:
            return None
        return str(v).strip().upper()


class BrokerConfigResponse(BaseModel):
    key_configured: bool
    secret_configured: bool
    token_configured: bool
    using_global_fallback: bool
    auto_trade_enabled: bool
    auto_trade_mode: Literal["PAPER", "LIVE"]


class ScheduledScanRequest(BaseModel):
    tickers: Optional[list[str]] = None
    quantity: int = Field(default=1, gt=0)
    user_id: Optional[int] = None

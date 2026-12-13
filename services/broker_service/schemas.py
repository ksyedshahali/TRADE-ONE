from typing import Any, Literal, Optional
from pydantic import BaseModel, Field, field_validator

from shared.rule_parser import validate_ticker_symbol


class BrokerTokenRequest(BaseModel):
    request_token: str = Field(..., min_length=1)


class OrderRequest(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=30)
    transaction_type: Literal["BUY", "SELL"]
    quantity: int = Field(..., gt=0)
    order_type: Literal["MARKET", "LIMIT"] = "LIMIT"
    variety: Literal["regular", "amo", "REGULAR", "AMO"] = "regular"
    price: float = Field(default=0.0, ge=0.0)

    @field_validator("ticker")
    @classmethod
    def _check_ticker(cls, v: str) -> str:
        return validate_ticker_symbol(v)


class BrokerConfigUpdate(BaseModel):
    kite_api_key: Optional[str] = Field(default=None, max_length=256)
    kite_api_secret: Optional[str] = Field(default=None, max_length=256)
    request_token: Optional[str] = Field(default=None, max_length=512)
    auto_trade_enabled: Optional[bool] = None
    auto_trade_mode: Optional[Literal["PAPER", "LIVE"]] = None
    watchlist: Optional[list[str]] = None
    auto_trade_strategy_id: Optional[int] = None
    auto_trade_market: Optional[Literal["NSE", "BSE", "US"]] = None
    clear_credentials: bool = False

    @field_validator("auto_trade_mode", mode="before")
    @classmethod
    def _normalize_mode(cls, v):
        if v is None:
            return None
        return str(v).strip().upper()

    @field_validator("auto_trade_market", mode="before")
    @classmethod
    def _normalize_market(cls, v):
        if v is None:
            return None
        return str(v).strip().upper()

    @field_validator("watchlist")
    @classmethod
    def _check_watchlist(cls, v: Optional[list[str]]) -> Optional[list[str]]:
        return [validate_ticker_symbol(t) for t in v] if v is not None else None


class BrokerConfigResponse(BaseModel):
    key_configured: bool
    secret_configured: bool
    token_configured: bool
    using_global_fallback: bool
    auto_trade_enabled: bool
    auto_trade_mode: Literal["PAPER", "LIVE"]
    live_eligible: bool = False
    watchlist: list[str] = Field(default_factory=list)
    auto_trade_strategy_id: Optional[int] = None
    auto_trade_market: Literal["NSE", "BSE", "US"] = "NSE"
    last_watchlist_scan_at: Optional[str] = None
    last_watchlist_scan: Optional[dict[str, Any]] = None


class EvaluatedTickerResult(BaseModel):
    strategy: str
    ticker: str
    market_ticker: str = ""
    market: Literal["NSE", "BSE", "US"] = "NSE"
    data_found: bool
    close: Optional[float] = None
    limit_price: Optional[float] = None
    signal_date: Optional[str] = None
    buy_signal: bool = False
    sell_signal: bool = False
    entry_met: bool = False
    exit_met: bool = False
    is_fresh_entry: bool = False
    still_holding: bool = False
    entry_trigger_date: Optional[str] = None
    position_status: str = "Watching"
    preview_status: str = "Watching"
    error: Optional[str] = None
    signal_reason: str = ""
    buy_reason: str = ""
    sell_reason: str = ""
    reason: str = ""
    has_open_position: bool = False
    entry_price: Optional[float] = None
    entry_date: Optional[str] = None


class UserScanResponse(BaseModel):
    ran_at: str
    mode: Literal["PAPER", "LIVE"]
    market: Literal["NSE", "BSE", "US"] = "NSE"
    watchlist: list[str] = Field(default_factory=list)
    auto_trade_enabled: bool = False
    auto_executed: bool = False
    kite_connected: bool = False
    strategies_evaluated: list[dict[str, Any]] = Field(default_factory=list)
    evaluated: list[EvaluatedTickerResult] = Field(default_factory=list)
    buy_candidates: list[EvaluatedTickerResult] = Field(default_factory=list)
    sell_candidates: list[EvaluatedTickerResult] = Field(default_factory=list)
    executions: list[dict[str, Any]] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class ScheduledScanRequest(BaseModel):
    tickers: Optional[list[str]] = None
    quantity: int = Field(default=1, gt=0)
    user_id: Optional[int] = None

    @field_validator("tickers")
    @classmethod
    def _check_tickers(cls, v: Optional[list[str]]) -> Optional[list[str]]:
        return [validate_ticker_symbol(t) for t in v] if v is not None else None


class UserScanRequest(BaseModel):
    tickers: Optional[list[str]] = None
    strategy_id: Optional[int] = None
    auto_execute: bool = False
    quantity: int = Field(default=1, gt=0)
    variety: Literal["regular", "amo", "REGULAR", "AMO"] = "AMO"
    market: Optional[Literal["NSE", "BSE", "US"]] = None
    save_watchlist: bool = True

    @field_validator("market", mode="before")
    @classmethod
    def _normalize_scan_market(cls, v):
        if v is None:
            return None
        return str(v).strip().upper()

    @field_validator("tickers")
    @classmethod
    def _check_tickers(cls, v: Optional[list[str]]) -> Optional[list[str]]:
        return [validate_ticker_symbol(t) for t in v] if v is not None else None

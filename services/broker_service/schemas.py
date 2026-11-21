from typing import Literal
from pydantic import BaseModel, Field


class BrokerTokenRequest(BaseModel):
    request_token: str = Field(..., min_length=1)


class OrderRequest(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=30)
    transaction_type: Literal["BUY", "SELL"]
    quantity: int = Field(..., gt=0)
    order_type: Literal["MARKET", "LIMIT"] = "LIMIT"
    variety: Literal["regular", "amo", "REGULAR", "AMO"] = "regular"
    price: float = Field(default=0.0, ge=0.0)

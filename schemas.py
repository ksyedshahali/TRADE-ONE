from pydantic import BaseModel

class UserCreate(BaseModel):
    first_name: str
    last_name: str
    dob: str
    email: str
    username: str
    password: str

class StrategyCreate(BaseModel):
    ticker: str
    strategy_name: str

class BrokerTokenRequest(BaseModel):
    request_token: str

class OrderRequest(BaseModel):
    ticker: str
    transaction_type: str
    quantity: int
    order_type: str
    variety: str = "regular"
    price: float = 0.0

class TradeLogCreate(BaseModel):
    ticker: str
    entry_date: str
    entry_price: float
    exit_date: str
    exit_price: str
    pnl: str
    bars_held: int
    order_status: str
    status: str

from contextlib import asynccontextmanager
from typing import Optional
from urllib.parse import parse_qs, urlparse

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from shared.config import get_settings
from shared.database import check_db_connection, get_db, init_db
from shared.models import User
from shared.observability import attach_observability, setup_logging
from shared.security import TokenUser, decrypt_secret, encrypt_secret, get_current_user
from services.broker_service.kite_client import get_kite_instance
from services.broker_service.schemas import BrokerTokenRequest, OrderRequest

logger = setup_logging("broker-service")
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    logger.info("Broker Service started (IPv4-pinned Kite Connect)")
    yield


app = FastAPI(title="Trade One - Broker Execution Service", version="2.0.0", lifespan=lifespan)
attach_observability(app, "broker-service", readiness_check=check_db_connection)


def _get_user_kite_token(user_id: int, db: Session) -> Optional[str]:
    user = db.query(User).filter(User.UserID == user_id).first()
    if not user or not user.KiteAccessTokenEncrypted:
        return None
    return decrypt_secret(user.KiteAccessTokenEncrypted)


@app.get("/broker/login-url")
def get_broker_login_url():
    try:
        kite = get_kite_instance()
        return {"login_url": kite.login_url()}
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))


@app.post("/broker/set-token")
def set_broker_token(
    token_data: BrokerTokenRequest,
    current_user: TokenUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not settings.KITE_API_SECRET:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="KITE_API_SECRET not configured")

    try:
        kite = get_kite_instance()
        req_token = token_data.request_token.strip()
        if "request_token=" in req_token:
            qs = parse_qs(urlparse(req_token).query)
            if "request_token" in qs:
                req_token = qs["request_token"][0]

        session_data = kite.generate_session(req_token, api_secret=settings.KITE_API_SECRET)
        access_token = session_data["access_token"]

        user = db.query(User).filter(User.UserID == current_user.user_id).first()
        if not user:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

        user.KiteAccessTokenEncrypted = encrypt_secret(access_token)
        db.commit()
        logger.info(f"Stored encrypted Kite access token for uid={current_user.user_id}")
        return {"message": "Kite session created successfully"}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@app.get("/broker/status")
def get_broker_status(
    current_user: TokenUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    token = _get_user_kite_token(current_user.user_id, db)
    return {"connected": bool(token)}


@app.get("/broker/funds")
def get_funds(
    current_user: TokenUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    access_token = _get_user_kite_token(current_user.user_id, db)
    if not access_token:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Broker not connected")

    try:
        kite = get_kite_instance(access_token=access_token)
        margins = kite.margins()
        equity = margins.get("equity", {})
        return {
            "cash": equity.get("available", {}).get("cash", 0.0),
            "net_margin": equity.get("net", 0.0),
        }
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Failed to fetch funds: {exc}")


@app.post("/broker/order")
def place_order(
    order_data: OrderRequest,
    current_user: TokenUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    access_token = _get_user_kite_token(current_user.user_id, db)
    if not access_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Broker not connected")

    try:
        kite = get_kite_instance(access_token=access_token)
        kite_variety = kite.VARIETY_AMO if order_data.variety.lower() == "amo" else kite.VARIETY_REGULAR
        order_params = {
            "variety": kite_variety,
            "exchange": kite.EXCHANGE_NSE,
            "tradingsymbol": order_data.ticker.strip().upper(),
            "transaction_type": order_data.transaction_type,
            "quantity": order_data.quantity,
            "product": kite.PRODUCT_CNC,
            "order_type": order_data.order_type,
        }
        if order_data.order_type == kite.ORDER_TYPE_LIMIT:
            order_params["price"] = order_data.price

        order_id = kite.place_order(**order_params)
        logger.info(f"Order placed uid={current_user.user_id} ticker={order_data.ticker} order_id={order_id}")
        return {"message": "Order placed successfully", "order_id": str(order_id)}
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@app.get("/broker/orders")
def get_orders(
    current_user: TokenUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    access_token = _get_user_kite_token(current_user.user_id, db)
    if not access_token:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Broker not connected")

    try:
        kite = get_kite_instance(access_token=access_token)
        return kite.orders()
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Failed to fetch orders: {exc}")


@app.get("/kite/callback")
def kite_callback(request_token: Optional[str] = None):
    if request_token:
        redirect_url = f"{settings.FRONTEND_URL}/?request_token={request_token}"
        return RedirectResponse(url=redirect_url)
    return HTMLResponse("<h2>Authentication failed or no token was provided by Kite.</h2>", status_code=400)

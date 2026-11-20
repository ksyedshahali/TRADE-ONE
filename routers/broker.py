import os
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse, HTMLResponse
from sqlalchemy.orm import Session
from jose import jwt, JWTError
from urllib.parse import urlparse, parse_qs

from database import get_db
from models import User
from schemas import BrokerTokenRequest, OrderRequest
from auth import oauth2_scheme, SECRET_KEY, ALGORITHM
from broker_lite import get_kite_instance

router = APIRouter(tags=["Broker"])

@router.get("/broker/login-url")
def get_broker_login_url():
    kite = get_kite_instance()
    return {"login_url": kite.login_url()}

@router.post("/broker/set-token")
def set_broker_token(token_data: BrokerTokenRequest, token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)):
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username = payload.get("sub")
        if not username:
            raise HTTPException(status_code=401, detail="Invalid token")
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    
    kite = get_kite_instance()
    api_secret = os.getenv("KITE_API_SECRET")
    
    try:
        req_token = token_data.request_token
        if "request_token=" in req_token:
            parsed_url = urlparse(req_token)
            qs = parse_qs(parsed_url.query)
            if "request_token" in qs:
                req_token = qs["request_token"][0]
                
        data = kite.generate_session(req_token, api_secret=api_secret)
        access_token = data["access_token"]
        
        user = db.query(User).filter(User.Username == username).first()
        user.KiteAccessToken = access_token
        db.commit()
        
        return {"message": "Kite session created successfully"}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.get("/broker/status")
def get_broker_status(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)):
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username = payload.get("sub")
        if not username:
            raise HTTPException(status_code=401, detail="Invalid token")
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
        
    user = db.query(User).filter(User.Username == username).first()
    if not user or not user.KiteAccessToken:
        return {"connected": False}
    return {"connected": True}

@router.get("/broker/funds")
def get_funds(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)):
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username = payload.get("sub")
        if not username:
            raise HTTPException(status_code=401, detail="Invalid token")
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
        
    user = db.query(User).filter(User.Username == username).first()
    if not user or not user.KiteAccessToken:
        raise HTTPException(status_code=400, detail="Broker not connected")
        
    kite = get_kite_instance()
    kite.set_access_token(user.KiteAccessToken)
    
    try:
        margins = kite.margins()
        equity_margin = margins.get("equity", {})
        available_cash = equity_margin.get("available", {}).get("cash", 0.0)
        net_margin = equity_margin.get("net", 0.0)
        return {"cash": available_cash, "net_margin": net_margin}
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to fetch funds: {str(e)}")

@router.post("/broker/order")
def place_order(order_data: OrderRequest, token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)):
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username = payload.get("sub")
        if not username:
            raise HTTPException(status_code=401, detail="Invalid token")
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    user = db.query(User).filter(User.Username == username).first()
    
    if not user.KiteAccessToken:
        raise HTTPException(status_code=401, detail="Broker not connected")
        
    kite = get_kite_instance(access_token=user.KiteAccessToken)
    
    try:
        kite_variety = kite.VARIETY_AMO if order_data.variety.lower() == "amo" else kite.VARIETY_REGULAR
        order_params = {
            "variety": kite_variety,
            "exchange": kite.EXCHANGE_NSE,
            "tradingsymbol": order_data.ticker,
            "transaction_type": order_data.transaction_type,
            "quantity": order_data.quantity,
            "product": kite.PRODUCT_CNC,
            "order_type": order_data.order_type
        }
        
        if order_data.order_type == kite.ORDER_TYPE_LIMIT:
            order_params["price"] = order_data.price
            
        order_id = kite.place_order(**order_params)
        return {"message": "Order placed successfully", "order_id": order_id}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.get("/broker/orders")
def get_orders(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)):
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username = payload.get("sub")
        if not username:
            raise HTTPException(status_code=401, detail="Invalid token")
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
        
    user = db.query(User).filter(User.Username == username).first()
    if not user or not user.KiteAccessToken:
        raise HTTPException(status_code=400, detail="Broker not connected")
        
    kite = get_kite_instance(access_token=user.KiteAccessToken)
    
    try:
        return kite.orders()
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to fetch orders: {str(e)}")

@router.get("/kite/callback")
def kite_callback(request: Request, request_token: str = None, action: str = None):
    if request_token:
        host = request.url.hostname
        streamlit_url = f"http://{host}:8501/?request_token={request_token}"
        return RedirectResponse(url=streamlit_url)
    return HTMLResponse("<h2>Authentication failed or no token was provided by Kite.</h2>")

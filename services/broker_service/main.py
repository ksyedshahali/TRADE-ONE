from contextlib import asynccontextmanager
import json
from typing import Optional

from fastapi import Body, Depends, FastAPI, Header, HTTPException, status
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from shared.config import get_settings
from shared.database import check_db_connection, get_db, init_db
from shared.models import User, UserStrategy
from shared.observability import attach_observability, setup_logging
from shared.security import (
    TokenUser,
    decode_access_token,
    decrypt_secret,
    encrypt_secret,
    get_current_user,
    require_admin,
)
from services.broker_service.kite_client import (
    extract_request_token,
    get_kite_instance,
    resolve_user_kite_credentials,
)
from services.broker_service.scheduler import (
    hydrate_scan_snapshot,
    normalize_ticker_for_market,
    run_scheduled_scan,
    run_user_scan,
    start_scheduler,
    stop_scheduler,
)
from services.broker_service.schemas import (
    BrokerConfigResponse,
    BrokerConfigUpdate,
    BrokerTokenRequest,
    OrderRequest,
    ScheduledScanRequest,
    UserScanRequest,
    UserScanResponse,
)

logger = setup_logging("broker-service")
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    if settings.ENABLE_AUTO_TRADE_SCHEDULER:
        start_scheduler()
    logger.info("Broker Service started (IPv4-pinned Kite Connect)")
    try:
        yield
    finally:
        stop_scheduler()


app = FastAPI(title="Trade One - Broker Execution Service", version="2.0.0", lifespan=lifespan)
attach_observability(app, "broker-service", readiness_check=check_db_connection)


def _get_user(user_id: int, db: Session) -> User:
    user = db.query(User).filter(User.UserID == user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user


def _get_user_kite_token(user_id: int, db: Session) -> Optional[str]:
    user = db.query(User).filter(User.UserID == user_id).first()
    if not user or not user.KiteAccessTokenEncrypted:
        return None
    return decrypt_secret(user.KiteAccessTokenEncrypted)


def _has_live_eligibility(user: User) -> bool:
    return (
        bool(user.KiteApiKeyEncrypted)
        and bool(user.KiteApiSecretEncrypted)
        and bool(user.KiteAccessTokenEncrypted)
    )


def _build_config_response(user: User) -> BrokerConfigResponse:
    _, _, using_global_fallback = resolve_user_kite_credentials(user)
    mode = (user.AutoTradeMode or "PAPER").strip().upper()
    if mode not in ("PAPER", "LIVE"):
        mode = "PAPER"
    market = (getattr(user, "AutoTradeMarket", None) or "NSE").strip().upper()
    if market not in ("NSE", "BSE", "US"):
        market = "NSE"
    raw_wl = getattr(user, "AutoTradeWatchlist", None) or ""
    seen_wl: set[str] = set()
    watchlist: list[str] = []
    for p in raw_wl.split(","):
        clean = normalize_ticker_for_market(p, market)
        if clean and clean not in seen_wl:
            seen_wl.add(clean)
            watchlist.append(clean)

    last_scan = None
    raw_scan_json = getattr(user, "LastWatchlistScanJson", None)
    if raw_scan_json:
        try:
            parsed = json.loads(raw_scan_json)
            last_scan = hydrate_scan_snapshot(parsed)
        except Exception:
            last_scan = None

    return BrokerConfigResponse(
        key_configured=bool(user.KiteApiKeyEncrypted),
        secret_configured=bool(user.KiteApiSecretEncrypted),
        token_configured=bool(user.KiteAccessTokenEncrypted),
        using_global_fallback=using_global_fallback,
        auto_trade_enabled=bool(user.AutoTradeEnabled),
        auto_trade_mode=mode,
        live_eligible=_has_live_eligibility(user),
        watchlist=watchlist,
        auto_trade_strategy_id=getattr(user, "AutoTradeStrategyID", None),
        auto_trade_market=market,
        last_watchlist_scan_at=getattr(user, "LastWatchlistScanAt", None),
        last_watchlist_scan=last_scan,
    )


@app.get("/broker/config", response_model=BrokerConfigResponse)
def get_broker_config(
    current_user: TokenUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user = _get_user(current_user.user_id, db)
    return _build_config_response(user)


@app.put("/broker/config", response_model=BrokerConfigResponse)
def update_broker_config(
    payload: BrokerConfigUpdate,
    current_user: TokenUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user = _get_user(current_user.user_id, db)

    if payload.clear_credentials:
        user.KiteApiKeyEncrypted = None
        user.KiteApiSecretEncrypted = None
        user.KiteAccessTokenEncrypted = None
        user.AutoTradeEnabled = False
        if (user.AutoTradeMode or "PAPER").strip().upper() == "LIVE":
            user.AutoTradeMode = "PAPER"
    else:
        if payload.kite_api_key is not None and payload.kite_api_key.strip():
            user.KiteApiKeyEncrypted = encrypt_secret(payload.kite_api_key.strip())
        if payload.kite_api_secret is not None and payload.kite_api_secret.strip():
            user.KiteApiSecretEncrypted = encrypt_secret(payload.kite_api_secret.strip())

    if payload.request_token is not None and payload.request_token.strip():
        api_key, api_secret, _ = resolve_user_kite_credentials(user)
        if not api_key or not api_secret:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Kite API key and secret must be configured before exchanging a request token",
            )
        try:
            kite = get_kite_instance(api_key=api_key)
            req_token = extract_request_token(payload.request_token)
            session_data = kite.generate_session(req_token, api_secret=api_secret)
            user.KiteAccessTokenEncrypted = encrypt_secret(session_data["access_token"])
        except HTTPException:
            db.rollback()
            raise
        except Exception as exc:
            db.rollback()
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    # Tier 2B fail-closed gating: LIVE requires personal Kite API credentials + active daily Kite session.
    target_enabled = (
        bool(user.AutoTradeEnabled)
        if payload.auto_trade_enabled is None
        else bool(payload.auto_trade_enabled)
    )
    current_mode = (user.AutoTradeMode or "PAPER").strip().upper()
    if current_mode not in ("PAPER", "LIVE"):
        current_mode = "PAPER"
    target_mode = current_mode if payload.auto_trade_mode is None else payload.auto_trade_mode

    wants_live = (payload.auto_trade_mode == "LIVE") or (target_enabled and target_mode == "LIVE")
    if wants_live:
        has_personal_creds = bool(user.KiteApiKeyEncrypted) and bool(user.KiteApiSecretEncrypted)
        has_active_session = bool(user.KiteAccessTokenEncrypted)
        if not has_personal_creds:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="LIVE auto-trading requires personal Zerodha Kite API credentials (API key and secret) to be saved first.",
            )
        if not has_active_session:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="LIVE auto-trading requires an active daily Kite session (exchange a request_token first).",
            )

    if payload.auto_trade_enabled is not None:
        user.AutoTradeEnabled = bool(payload.auto_trade_enabled)
    if payload.auto_trade_mode is not None:
        user.AutoTradeMode = payload.auto_trade_mode

    prev_market = (getattr(user, "AutoTradeMarket", None) or "NSE").strip().upper()
    target_market = payload.auto_trade_market if payload.auto_trade_market is not None else prev_market
    if target_market not in ("NSE", "BSE", "US"):
        target_market = "NSE"
    if payload.auto_trade_market is not None:
        user.AutoTradeMarket = target_market
        if target_market != prev_market:
            user.LastWatchlistScanAt = None
            user.LastWatchlistScanJson = None

    if payload.watchlist is not None:
        seen_wl: set[str] = set()
        deduped_wl: list[str] = []
        for sym in payload.watchlist:
            clean = normalize_ticker_for_market(sym, target_market)
            if clean and clean not in seen_wl:
                seen_wl.add(clean)
                deduped_wl.append(clean)
        new_wl_str = ",".join(deduped_wl)
        if new_wl_str != (getattr(user, "AutoTradeWatchlist", None) or ""):
            user.LastWatchlistScanAt = None
            user.LastWatchlistScanJson = None
        user.AutoTradeWatchlist = new_wl_str

    if payload.auto_trade_strategy_id is not None:
        owned_strat = (
            db.query(UserStrategy)
            .filter(
                UserStrategy.StrategyID == payload.auto_trade_strategy_id,
                UserStrategy.UserID == current_user.user_id,
            )
            .first()
        )
        if owned_strat is None:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Saved strategy #{payload.auto_trade_strategy_id} not found",
            )
        user.AutoTradeStrategyID = owned_strat.StrategyID

    db.commit()
    db.refresh(user)
    logger.info(f"Updated broker config uid={user.UserID} auto_trade={bool(user.AutoTradeEnabled)} mode={user.AutoTradeMode}")
    return _build_config_response(user)


@app.get("/broker/login-url")
def get_broker_login_url(
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    user: Optional[User] = None
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
        if token:
            try:
                token_user = decode_access_token(token)
                user = db.query(User).filter(User.UserID == token_user.user_id).first()
            except HTTPException:
                user = None

    try:
        api_key, _, _ = resolve_user_kite_credentials(user)
        kite = get_kite_instance(api_key=api_key)
        return {"login_url": kite.login_url()}
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))


@app.post("/broker/set-token")
def set_broker_token(
    token_data: BrokerTokenRequest,
    current_user: TokenUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user = _get_user(current_user.user_id, db)
    api_key, api_secret, _ = resolve_user_kite_credentials(user)
    if not api_secret:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="KITE_API_SECRET not configured")

    try:
        kite = get_kite_instance(api_key=api_key)
        req_token = extract_request_token(token_data.request_token)
        session_data = kite.generate_session(req_token, api_secret=api_secret)
        access_token = session_data["access_token"]

        user.KiteAccessTokenEncrypted = encrypt_secret(access_token)
        db.commit()
        logger.info(f"Stored encrypted Kite access token for uid={current_user.user_id}")
        return {"message": "Kite session created successfully"}
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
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
    user = _get_user(current_user.user_id, db)
    access_token = decrypt_secret(user.KiteAccessTokenEncrypted) if user.KiteAccessTokenEncrypted else None
    if not access_token:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Broker not connected")

    try:
        api_key, _, _ = resolve_user_kite_credentials(user)
        kite = get_kite_instance(access_token=access_token, api_key=api_key)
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
    user = _get_user(current_user.user_id, db)
    access_token = decrypt_secret(user.KiteAccessTokenEncrypted) if user.KiteAccessTokenEncrypted else None
    if not access_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Broker not connected")

    try:
        api_key, _, _ = resolve_user_kite_credentials(user)
        kite = get_kite_instance(access_token=access_token, api_key=api_key)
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
    user = _get_user(current_user.user_id, db)
    access_token = decrypt_secret(user.KiteAccessTokenEncrypted) if user.KiteAccessTokenEncrypted else None
    if not access_token:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Broker not connected")

    try:
        api_key, _, _ = resolve_user_kite_credentials(user)
        kite = get_kite_instance(access_token=access_token, api_key=api_key)
        return kite.orders()
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Failed to fetch orders: {exc}")


@app.post("/broker/scan-now", response_model=UserScanResponse)
def trigger_user_scan(
    req: UserScanRequest = Body(default_factory=UserScanRequest),
    current_user: TokenUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user = _get_user(current_user.user_id, db)
    if req.auto_execute:
        mode = (user.AutoTradeMode or "PAPER").strip().upper()
        if mode == "LIVE" and not _has_live_eligibility(user):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="LIVE order execution requires personal Zerodha Kite API credentials and an active daily Kite session.",
            )
    try:
        return run_user_scan(
            db=db,
            user=user,
            tickers_override=req.tickers,
            strategy_id=req.strategy_id,
            auto_execute=req.auto_execute,
            quantity=req.quantity,
            variety=req.variety,
            market=req.market,
            save_watchlist=req.save_watchlist,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@app.get("/broker/watchlist/signals", response_model=UserScanResponse)
def get_watchlist_signals(
    strategy_id: Optional[int] = None,
    current_user: TokenUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Evaluate only the authenticated user's persisted watchlist (plus open trades) without placing orders."""
    user = _get_user(current_user.user_id, db)
    try:
        return run_user_scan(
            db=db,
            user=user,
            tickers_override=None,
            strategy_id=strategy_id,
            auto_execute=False,
            save_watchlist=False,
            require_saved_watchlist=True,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@app.post("/broker/auto-trade/run")
def trigger_auto_trade_run(
    req: ScheduledScanRequest = Body(default_factory=ScheduledScanRequest),
    admin_user: TokenUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    logger.info(f"Manual scheduled-scan triggered by admin={admin_user.username}")
    return run_scheduled_scan(
        db=db,
        tickers_override=req.tickers,
        quantity=req.quantity,
        user_id=req.user_id,
    )


@app.get("/kite/callback")
def kite_callback(request_token: Optional[str] = None):
    if request_token:
        redirect_url = f"{settings.FRONTEND_URL}/?request_token={request_token}"
        return RedirectResponse(url=redirect_url)
    return HTMLResponse("<h2>Authentication failed or no token was provided by Kite.</h2>", status_code=400)

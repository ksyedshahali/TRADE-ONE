import datetime
import os
import time
from collections import defaultdict, deque
from typing import Optional

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from shared.config import get_settings
from shared.observability import attach_observability, setup_logging
from shared.security import TokenUser, get_current_user, require_admin

logger = setup_logging("api-gateway")
settings = get_settings()


def _parse_allowed_origins() -> list[str]:
    raw = os.getenv("ALLOWED_ORIGINS", settings.ALLOWED_ORIGINS)
    origins = [o.strip() for o in raw.split(",") if o.strip() and o.strip() != "*"]
    return origins or ["http://localhost:5173"]


app = FastAPI(title="Trade One - API Gateway", version="2.0.0")
attach_observability(app, "api-gateway")

# Sliding-window rate limiter buckets keyed by (route_group, client_ip)
_rate_buckets: dict[tuple[str, str], deque] = defaultdict(deque)


def _resolve_rate_limit(path: str) -> Optional[tuple[str, int, str]]:
    if path in ("/api/auth/token", "/api/auth/register"):
        return ("auth", settings.AUTH_RATE_LIMIT_PER_MINUTE, "Too many authentication requests. Please wait a minute.")
    if path == "/api/engine/backtest":
        return ("backtest", settings.BACKTEST_RATE_LIMIT_PER_MINUTE, "Too many backtest requests. Please wait a minute.")
    if path.startswith("/api/ai/"):
        return ("ai", settings.AI_RATE_LIMIT_PER_MINUTE, "Too many AI requests. Please wait a minute.")
    return None


@app.middleware("http")
async def auth_rate_limit_middleware(request: Request, call_next):
    if request.method != "OPTIONS":
        rule = _resolve_rate_limit(request.url.path)
        if rule is not None:
            group, limit, detail = rule
            client_ip = request.client.host if request.client else "unknown"
            now = time.time()
            window = 60.0
            bucket = _rate_buckets[(group, client_ip)]
            while bucket and now - bucket[0] > window:
                bucket.popleft()
            if len(bucket) >= limit:
                return JSONResponse(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    content={"detail": detail},
                )
            bucket.append(now)
    return await call_next(request)


# Register CORSMiddleware after the HTTP middleware so it wraps outermost (including 429/401/403 responses)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_parse_allowed_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Seed-Secret", "Accept"],
)


async def _proxy(request: Request, target_base_url: str, target_path: str) -> Response:
    url = f"{target_base_url}{target_path}"
    forward_headers = {}
    for hdr in ("authorization", "content-type", "x-seed-secret", "accept"):
        if hdr in request.headers:
            forward_headers[hdr] = request.headers[hdr]

    body = await request.body()
    try:
        async with httpx.AsyncClient(follow_redirects=False, timeout=60.0) as client:
            upstream = await client.request(
                method=request.method,
                url=url,
                params=request.query_params,
                headers=forward_headers,
                content=body,
            )
    except httpx.RequestError as exc:
        logger.error(f"Upstream error calling {url}: {exc}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Downstream service unavailable: {target_base_url}",
        )

    excluded = {"content-encoding", "transfer-encoding", "connection"}
    resp_headers = {k: v for k, v in upstream.headers.items() if k.lower() not in excluded}
    return Response(content=upstream.content, status_code=upstream.status_code, headers=resp_headers)


# --- Orchestrated Workflow: Safe Scan & Auto-Execute (Fixes Ghost-Trade Bug) ---
class ScanAndExecuteRequest(BaseModel):
    tickers: list[str] = Field(..., min_length=1)
    window: int = Field(default=9, ge=2, le=200)
    auto_execute: bool = True
    quantity: int = Field(default=1, gt=0)
    variety: str = "AMO"
    strategy_id: Optional[int] = None


@app.post("/api/orchestrator/scan-and-execute")
async def scan_and_execute(
    req: ScanAndExecuteRequest,
    request: Request,
    current_user: TokenUser = Depends(get_current_user),
):
    """
    1. When strategy_id is specified, delegates to Broker Service /broker/scan-now
       (evaluates saved Buy/Sell rules + open positions and honors PAPER/LIVE).
    2. Otherwise scans tickers via Engine Service (:8003), checks user's PAPER/LIVE mode
       and Kite status (:8004), and ONLY logs confirmed PAPER or LIVE orders to Ledger (:8005).
    """
    auth_header = {"Authorization": request.headers.get("authorization", "")}
    async with httpx.AsyncClient(timeout=60.0) as client:
        if req.strategy_id is not None:
            scan_now_resp = await client.post(
                f"{settings.BROKER_SERVICE_URL}/broker/scan-now",
                json={
                    "tickers": req.tickers,
                    "strategy_id": req.strategy_id,
                    "auto_execute": req.auto_execute,
                    "quantity": req.quantity,
                    "variety": req.variety,
                },
                headers=auth_header,
            )
            if scan_now_resp.status_code != 200:
                detail = scan_now_resp.json().get("detail", "Broker scan failed")
                raise HTTPException(status_code=scan_now_resp.status_code, detail=detail)
            data = scan_now_resp.json()
            return {
                "kite_connected": data.get("kite_connected", False),
                "mode": data.get("mode", "PAPER"),
                "scanned": data.get("evaluated", []),
                "buy_candidates": data.get("buy_candidates", []),
                "sell_candidates": data.get("sell_candidates", []),
                "executions": data.get("executions", []),
            }

        # Step 1: Scan via Engine Service
        scan_resp = await client.post(
            f"{settings.ENGINE_SERVICE_URL}/engine/scan",
            json={"tickers": req.tickers, "window": req.window},
        )
        if scan_resp.status_code != 200:
            raise HTTPException(status_code=502, detail="Engine Service scan failed")
        scan_data = scan_resp.json()
        candidates = scan_data.get("buy_candidates", [])

        # Step 2: Check real Broker status & user's PAPER/LIVE execution mode
        cfg_resp = await client.get(f"{settings.BROKER_SERVICE_URL}/broker/config", headers=auth_header)
        auto_mode = "LIVE"
        if cfg_resp.status_code == 200:
            auto_mode = str(cfg_resp.json().get("auto_trade_mode", "PAPER")).strip().upper()
            if auto_mode not in ("PAPER", "LIVE"):
                auto_mode = "PAPER"

        status_resp = await client.get(f"{settings.BROKER_SERVICE_URL}/broker/status", headers=auth_header)
        kite_connected = status_resp.status_code == 200 and status_resp.json().get("connected", False)

        executions = []
        for cand in candidates:
            ticker = cand["ticker"]
            close_price = float(cand["close"])
            if not req.auto_execute:
                executions.append({"ticker": ticker, "executed": False, "reason": "Dry-run scan only"})
                continue

            if auto_mode == "PAPER":
                import uuid

                paper_id = f"PAPER-{uuid.uuid4().hex[:12].upper()}"
                trade_payload = {
                    "broker_order_id": paper_id,
                    "ticker": ticker,
                    "entry_date": datetime.date.today().isoformat(),
                    "entry_price": close_price,
                    "exit_date": None,
                    "exit_price": None,
                    "pnl": None,
                    "bars_held": 0,
                    "order_status": f"PAPER ({req.variety} BUY)",
                    "status": "Paper Executed",
                }
                await client.post(
                    f"{settings.LEDGER_SERVICE_URL}/trades",
                    json=trade_payload,
                    headers=auth_header,
                )
                executions.append(
                    {
                        "ticker": ticker,
                        "executed": True,
                        "mode": "PAPER",
                        "order_id": paper_id,
                        "price": close_price,
                    }
                )
                continue

            if not kite_connected:
                executions.append(
                    {
                        "ticker": ticker,
                        "executed": False,
                        "reason": "Broker not connected. Order skipped and NOT logged.",
                    }
                )
                continue

            # Step 3: Place LIVE order via Broker Service
            order_payload = {
                "ticker": ticker,
                "transaction_type": "BUY",
                "quantity": req.quantity,
                "order_type": "LIMIT",
                "variety": req.variety,
                "price": close_price,
            }
            order_resp = await client.post(
                f"{settings.BROKER_SERVICE_URL}/broker/order",
                json=order_payload,
                headers=auth_header,
            )
            if order_resp.status_code != 200:
                err_detail = order_resp.json().get("detail", "Broker rejected order")
                executions.append({"ticker": ticker, "executed": False, "reason": err_detail})
                continue

            order_id = order_resp.json().get("order_id")

            # Step 4: ONLY log trade after confirmed broker execution
            trade_payload = {
                "broker_order_id": str(order_id),
                "ticker": ticker,
                "entry_date": datetime.date.today().isoformat(),
                "entry_price": close_price,
                "exit_date": None,
                "exit_price": None,
                "pnl": None,
                "bars_held": 0,
                "order_status": f"Submitted ({req.variety})",
                "status": "Strategy Triggered",
            }
            await client.post(
                f"{settings.LEDGER_SERVICE_URL}/trades",
                json=trade_payload,
                headers=auth_header,
            )
            executions.append(
                {
                    "ticker": ticker,
                    "executed": True,
                    "mode": "LIVE",
                    "order_id": order_id,
                    "price": close_price,
                }
            )

    return {
        "kite_connected": kite_connected,
        "mode": auto_mode,
        "scanned": scan_data.get("scanned", []),
        "buy_candidates": candidates,
        "executions": executions,
    }


@app.post("/api/orchestrator/run-scheduled-scan")
async def run_scheduled_scan_admin(
    request: Request,
    admin_user: TokenUser = Depends(require_admin),
):
    return await _proxy(request, settings.BROKER_SERVICE_URL, "/broker/auto-trade/run")


# --- Proxy Routes ---
@app.api_route("/api/auth/{path:path}", methods=["GET", "POST", "PUT", "DELETE"])
async def proxy_auth(path: str, request: Request):
    return await _proxy(request, settings.AUTH_SERVICE_URL, f"/{path}")


@app.api_route("/api/users", methods=["GET", "POST"])
async def proxy_users_root(request: Request, admin_user: TokenUser = Depends(require_admin)):
    return await _proxy(request, settings.AUTH_SERVICE_URL, "/users")


@app.api_route("/api/users/{path:path}", methods=["GET", "POST", "PUT", "DELETE"])
async def proxy_users(path: str, request: Request, current_user: TokenUser = Depends(get_current_user)):
    if path.strip("/") != "me":
        require_admin(current_user)
    return await _proxy(request, settings.AUTH_SERVICE_URL, f"/users/{path}")


@app.api_route("/api/market/{path:path}", methods=["GET"])
async def proxy_market(path: str, request: Request, current_user: TokenUser = Depends(get_current_user)):
    return await _proxy(request, settings.MARKET_DATA_SERVICE_URL, f"/market/{path}")


@app.api_route("/api/engine/{path:path}", methods=["POST"])
async def proxy_engine(path: str, request: Request, current_user: TokenUser = Depends(get_current_user)):
    return await _proxy(request, settings.ENGINE_SERVICE_URL, f"/engine/{path}")


@app.get("/api/broker/login-url")
async def proxy_broker_login_url(request: Request):
    return await _proxy(request, settings.BROKER_SERVICE_URL, "/broker/login-url")


@app.get("/kite/callback")
async def proxy_kite_callback(request: Request):
    return await _proxy(request, settings.BROKER_SERVICE_URL, "/kite/callback")


@app.api_route("/api/broker/{path:path}", methods=["GET", "POST", "PUT", "DELETE"])
async def proxy_broker(path: str, request: Request, current_user: TokenUser = Depends(get_current_user)):
    return await _proxy(request, settings.BROKER_SERVICE_URL, f"/broker/{path}")


@app.api_route("/api/strategies", methods=["GET", "POST"])
async def proxy_strategies_root(request: Request, current_user: TokenUser = Depends(get_current_user)):
    return await _proxy(request, settings.LEDGER_SERVICE_URL, "/strategies")


@app.api_route("/api/strategies/{path:path}", methods=["GET", "DELETE"])
async def proxy_strategies(path: str, request: Request, current_user: TokenUser = Depends(get_current_user)):
    return await _proxy(request, settings.LEDGER_SERVICE_URL, f"/strategies/{path}")


@app.api_route("/api/trades", methods=["GET", "POST"])
async def proxy_trades_root(request: Request, current_user: TokenUser = Depends(get_current_user)):
    return await _proxy(request, settings.LEDGER_SERVICE_URL, "/trades")


@app.post("/api/ai/aiops/diagnose")
async def proxy_aiops_diagnose(request: Request, admin_user: TokenUser = Depends(require_admin)):
    return await _proxy(request, settings.AI_ASSISTANT_URL, "/aiops/diagnose")


@app.api_route("/api/ai/{path:path}", methods=["GET", "POST"])
async def proxy_ai_assistant(path: str, request: Request, current_user: TokenUser = Depends(get_current_user)):
    if path.strip("/").startswith("aiops"):
        require_admin(current_user)
    return await _proxy(request, settings.AI_ASSISTANT_URL, f"/{path}")


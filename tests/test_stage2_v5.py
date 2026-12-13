import datetime
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pandas as pd
from botocore.exceptions import NoCredentialsError
from fastapi.responses import Response
from fastapi.testclient import TestClient


def _sample_ohlcv_df():
    dates = [datetime.date(2026, 1, 1) + datetime.timedelta(days=i) for i in range(15)]
    return pd.DataFrame(
        {
            "Open": [100.0] * 10 + [110.0, 112.0, 115.0, 90.0, 88.0],
            "High": [101.0] * 10 + [111.0, 113.0, 116.0, 91.0, 89.0],
            "Low": [99.0] * 10 + [109.0, 111.0, 114.0, 89.0, 87.0],
            "Close": [100.0] * 10 + [110.0, 112.0, 115.0, 90.0, 88.0],
            "Volume": [10000] * 15,
        },
        index=dates,
    )


def test_prometheus_counters_engine_and_market_cache(tmp_path, monkeypatch):
    import services.engine_service.main as engine_main
    import services.market_data_service.provider as provider

    # 1. Verify tradeone_backtests_total increments and appears on /metrics
    async def fake_fetch_ticker_df(client, ticker, **kwargs):
        return _sample_ohlcv_df()

    monkeypatch.setattr(engine_main, "_fetch_ticker_df", fake_fetch_ticker_df)
    engine_client = TestClient(engine_main.app)

    before = engine_main.BACKTESTS_TOTAL.labels(strategy="SMA_9", market="NSE")._value.get()
    resp = engine_client.post(
        "/engine/backtest",
        json={"tickers": ["TCS"], "strategy_name": "SMA_9", "market": "NSE"},
    )
    assert resp.status_code == 200
    after = engine_main.BACKTESTS_TOTAL.labels(strategy="SMA_9", market="NSE")._value.get()
    assert after == before + 1.0

    metrics_resp = engine_client.get("/metrics")
    assert metrics_resp.status_code == 200
    assert "tradeone_backtests_total" in metrics_resp.text

    # 2. Verify tradeone_market_cache_requests_total tracks upstream miss + disk/redis hit
    monkeypatch.setattr(provider, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(provider, "_get_redis_client", lambda: None)
    monkeypatch.setattr(provider, "_fetch_from_nse", lambda t, f, e: _sample_ohlcv_df())
    monkeypatch.setattr(provider, "_fetch_from_yfinance", lambda *a, **kw: pd.DataFrame())

    miss_before = provider.MARKET_CACHE_REQUESTS_TOTAL.labels(result="miss", tier="upstream")._value.get()
    disk_before = provider.MARKET_CACHE_REQUESTS_TOTAL.labels(result="hit", tier="disk")._value.get()
    redis_before = provider.MARKET_CACHE_REQUESTS_TOTAL.labels(result="hit", tier="redis")._value.get()

    # First call writes disk cache -> upstream miss
    df1 = provider.get_historical_data("TCS", start_date=datetime.date(2026, 1, 1), end_date=datetime.date(2026, 1, 15))
    assert not df1.empty
    assert provider.MARKET_CACHE_REQUESTS_TOTAL.labels(result="miss", tier="upstream")._value.get() == miss_before + 1.0

    # Second call reads from disk cache -> disk hit
    df2 = provider.get_historical_data("TCS", start_date=datetime.date(2026, 1, 1), end_date=datetime.date(2026, 1, 15))
    assert not df2.empty
    assert provider.MARKET_CACHE_REQUESTS_TOTAL.labels(result="hit", tier="disk")._value.get() == disk_before + 1.0

    # Third call with fake Redis populated -> redis hit
    csv_blob = df1.copy()
    csv_blob.index.name = "DATE"
    csv_text = csv_blob.to_csv()

    class FakeRedis:
        def get(self, key):
            return csv_text

        def setex(self, key, ttl, val):
            pass

    monkeypatch.setattr(provider, "_get_redis_client", lambda: FakeRedis())
    df3 = provider.get_historical_data("TCS", start_date=datetime.date(2026, 1, 1), end_date=datetime.date(2026, 1, 15))
    assert not df3.empty
    assert provider.MARKET_CACHE_REQUESTS_TOTAL.labels(result="hit", tier="redis")._value.get() == redis_before + 1.0


def test_grafana_dashboard_has_stage2_panels():
    dash_path = (
        Path(__file__).resolve().parent.parent
        / "monitoring"
        / "grafana"
        / "provisioning"
        / "dashboards"
        / "trade_one_overview.json"
    )
    data = json.loads(dash_path.read_text(encoding="utf-8"))
    raw = json.dumps(data)
    assert "5xx Error Ratio (%)" in raw
    assert "429" in raw
    assert "tradeone_backtests_total" in raw
    assert "tradeone_market_cache_requests_total" in raw
    assert "Market Cache Hit Ratio (%)" in raw


def test_aiops_tools_and_gemini_tool_calling_diagnose(monkeypatch):
    import services.ai_assistant.main as ai_main

    # 1. Graceful CloudWatch fallback when credentials are missing
    def fake_boto_client(*args, **kwargs):
        class BrokenLogs:
            def filter_log_events(self, **kw):
                raise NoCredentialsError()

        return BrokenLogs()

    monkeypatch.setattr(ai_main.boto3, "client", fake_boto_client)
    cw_fallback = ai_main.fetch_cloudwatch_logs("ERROR", 15)
    assert cw_fallback["available"] is False
    assert cw_fallback["events"] == []
    assert "unavailable" in cw_fallback["note"].lower()

    # 2. Mock httpx.Client for check_services_health and query_prometheus_metrics
    class FakeHttpResponse:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self._payload = payload

        def raise_for_status(self):
            if self.status_code >= 400:
                raise httpx.HTTPStatusError("err", request=None, response=None)

        def json(self):
            return self._payload

    class FakeHttpClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, params=None):
            if "/api/v1/query" in url:
                return FakeHttpResponse(200, {"status": "success", "data": {"resultType": "vector", "result": [{"metric": {"job": "engine"}, "value": [1, "0"]}]}})
            if "8003/health" in url:
                raise httpx.ConnectError("connection refused")
            return FakeHttpResponse(200, {"status": "ok"})

    monkeypatch.setattr(ai_main.httpx, "Client", FakeHttpClient)

    # 3. Mock Gemini client performing function calls on turn 1 and structured JSON on turn 2
    class FakeModels:
        def __init__(self):
            self.calls = 0

        def generate_content(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return SimpleNamespace(
                    function_calls=[
                        SimpleNamespace(name="check_services_health", args={}),
                        SimpleNamespace(name="query_prometheus_metrics", args={"promql": "up"}),
                        SimpleNamespace(name="fetch_cloudwatch_logs", args={"filter_pattern": "ERROR", "minutes": 15}),
                    ],
                    candidates=[SimpleNamespace(content=ai_main.types.Content(role="model", parts=[]))],
                    text="",
                )
            return SimpleNamespace(
                function_calls=[],
                candidates=[],
                text=json.dumps(
                    {
                        "summary": "engine-service is unreachable on port 8003.",
                        "root_cause": "engine-service process down or stopped.",
                        "evidence": ["check_services_health reported engine unhealthy"],
                        "recommended_fix": "Restart engine-service container and inspect logs.",
                    }
                ),
            )

    monkeypatch.setattr(ai_main, "_get_gemini_client", lambda: SimpleNamespace(models=FakeModels()))

    client = TestClient(ai_main.app)
    resp = client.post("/aiops/diagnose", json={"question": "Why are backtests failing?"})
    assert resp.status_code == 200
    body = resp.json()
    assert "engine-service" in body["summary"]
    assert body["root_cause"]
    assert len(body["evidence"]) == 1
    assert body["recommended_fix"]
    assert body["tools_called"] == [
        "check_services_health",
        "query_prometheus_metrics",
        "fetch_cloudwatch_logs",
    ]


def test_gateway_aiops_rbac_cors_and_rate_limiting(monkeypatch):
    import gateway.main as gateway_main
    import services.ai_assistant.main as ai_main
    from shared.security import create_access_token

    gateway_main._rate_buckets.clear()
    user_jwt = create_access_token(10, "trader", "user")
    admin_jwt = create_access_token(1, "admin", "admin")

    orig_proxy = gateway_main._proxy

    async def inproc_proxy(request, target_base_url, target_path):
        if target_base_url == gateway_main.settings.AI_ASSISTANT_URL:
            hdrs = {k: v for k, v in request.headers.items() if k.lower() in {"authorization", "content-type", "accept"}}
            body = await request.body()
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=ai_main.app), base_url=target_base_url) as c:
                r = await c.request(method=request.method, url=target_path, headers=hdrs, content=body)
            return Response(content=r.content, status_code=r.status_code)
        return Response(content=b'{"ok":true}', status_code=200, media_type="application/json")

    monkeypatch.setattr(gateway_main, "_proxy", inproc_proxy)
    monkeypatch.setattr(
        ai_main,
        "_get_gemini_client",
        lambda: SimpleNamespace(
            models=SimpleNamespace(
                generate_content=lambda **kw: SimpleNamespace(
                    function_calls=[],
                    candidates=[],
                    text=json.dumps(
                        {
                            "summary": "All services healthy",
                            "root_cause": "None",
                            "evidence": ["all /health 200"],
                            "recommended_fix": "No action needed",
                        }
                    ),
                )
            )
        ),
    )

    try:
        gw_client = TestClient(gateway_main.app)
        ai_client = TestClient(ai_main.app)

        # 1. RBAC: non-admin gets 403 on /api/ai/aiops/diagnose; admin gets 200
        unauth = gw_client.post("/api/ai/aiops/diagnose", json={"question": "status?"})
        assert unauth.status_code == 401

        non_admin = gw_client.post(
            "/api/ai/aiops/diagnose",
            headers={"Authorization": f"Bearer {user_jwt}"},
            json={"question": "status?"},
        )
        assert non_admin.status_code == 403

        admin_ok = gw_client.post(
            "/api/ai/aiops/diagnose",
            headers={"Authorization": f"Bearer {admin_jwt}"},
            json={"question": "status?"},
        )
        assert admin_ok.status_code == 200
        assert admin_ok.json()["summary"] == "All services healthy"

        # 2. CORS lock: allowed origin gets echoed, disallowed origin does NOT get wildcard or echoed origin
        for cli in (gw_client, ai_client):
            ok_cors = cli.options(
                "/health",
                headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
            )
            assert ok_cors.headers.get("access-control-allow-origin") == "http://localhost:5173"

            bad_cors = cli.options(
                "/health",
                headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
            )
            assert bad_cors.headers.get("access-control-allow-origin") is None

        # 3. Rate limits: /api/engine/backtest (10/min) and /api/ai/* (10/min) -> 429 on 11th request
        gateway_main._rate_buckets.clear()
        for _ in range(10):
            r = gw_client.post(
                "/api/engine/backtest",
                headers={"Authorization": f"Bearer {user_jwt}"},
                json={"tickers": ["TCS"]},
            )
            assert r.status_code == 200
        r_429_bt = gw_client.post(
            "/api/engine/backtest",
            headers={"Authorization": f"Bearer {user_jwt}", "Origin": "http://localhost:5173"},
            json={"tickers": ["TCS"]},
        )
        assert r_429_bt.status_code == 429
        assert r_429_bt.headers.get("access-control-allow-origin") == "http://localhost:5173"

        gateway_main._rate_buckets.clear()
        for _ in range(10):
            r = gw_client.post(
                "/api/ai/aiops/diagnose",
                headers={"Authorization": f"Bearer {admin_jwt}"},
                json={"question": "status?"},
            )
            assert r.status_code == 200
        r_429_ai = gw_client.post(
            "/api/ai/aiops/diagnose",
            headers={"Authorization": f"Bearer {admin_jwt}"},
            json={"question": "status?"},
        )
        assert r_429_ai.status_code == 429
    finally:
        gateway_main._rate_buckets.clear()
        monkeypatch.setattr(gateway_main, "_proxy", orig_proxy)

import datetime
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pandas as pd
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


def test_aiops_removed_stock_analyst_cors_and_rate_limiting(monkeypatch):
    import gateway.main as gateway_main
    import services.ai_assistant.main as ai_main
    from shared.security import create_access_token

    gateway_main._rate_buckets.clear()
    user_jwt = create_access_token(10, "trader", "user")

    # 1. Removed in-app AIOps tool functions no longer exist on ai_assistant
    assert not hasattr(ai_main, "check_services_health")
    assert not hasattr(ai_main, "query_prometheus_metrics")
    assert not hasattr(ai_main, "fetch_cloudwatch_logs")

    orig_proxy = gateway_main._proxy

    async def inproc_proxy(request, target_base_url, target_path):
        if target_base_url == gateway_main.settings.AI_ASSISTANT_URL:
            hdrs = {k: v for k, v in request.headers.items() if k.lower() in {"authorization", "content-type", "accept"}}
            body = await request.body()
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=ai_main.app), base_url=target_base_url) as c:
                r = await c.request(method=request.method, url=target_path, headers=hdrs, content=body)
            return Response(content=r.content, status_code=r.status_code, media_type=r.headers.get("content-type"))
        return Response(content=b'{"ok":true}', status_code=200, media_type="application/json")

    monkeypatch.setattr(gateway_main, "_proxy", inproc_proxy)
    monkeypatch.setattr(ai_main, "_web_search", lambda queries, max_results=3: [])
    monkeypatch.setattr(
        ai_main,
        "_get_gemini_client",
        lambda: SimpleNamespace(
            models=SimpleNamespace(
                generate_content=lambda **kw: SimpleNamespace(text="TCS shows strong operating margins.")
            )
        ),
    )

    try:
        gw_client = TestClient(gateway_main.app)
        ai_client = TestClient(ai_main.app)

        # 2. Deprecated AIOps endpoint returns 404 directly and via gateway
        assert ai_client.post("/aiops/diagnose", json={"question": "status?"}).status_code == 404
        gw_aiops = gw_client.post(
            "/api/ai/aiops/diagnose",
            headers={"Authorization": f"Bearer {user_jwt}"},
            json={"question": "status?"},
        )
        assert gw_aiops.status_code == 404

        # 3. User-facing AI Stock Analyst remains intact via /health and /api/ai/chat
        assert ai_client.get("/health").status_code == 200
        chat_unauth = gw_client.post("/api/ai/chat", json={"ticker": "TCS", "question": "Margins?"})
        assert chat_unauth.status_code == 401
        chat_ok = gw_client.post(
            "/api/ai/chat",
            headers={"Authorization": f"Bearer {user_jwt}"},
            json={"ticker": "TCS", "question": "Margins?"},
        )
        assert chat_ok.status_code == 200
        assert "TCS" in chat_ok.json()["answer"]

        # 4. CORS lock: allowed origin gets echoed, disallowed origin does NOT get wildcard or echoed origin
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

        # 5. Rate limits: /api/engine/backtest (10/min) and /api/ai/* (10/min) -> 429 on 11th request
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
                "/api/ai/chat",
                headers={"Authorization": f"Bearer {user_jwt}"},
                json={"ticker": "TCS", "question": "Margins?"},
            )
            assert r.status_code == 200
        r_429_ai = gw_client.post(
            "/api/ai/chat",
            headers={"Authorization": f"Bearer {user_jwt}"},
            json={"ticker": "TCS", "question": "Margins?"},
        )
        assert r_429_ai.status_code == 429
    finally:
        gateway_main._rate_buckets.clear()
        monkeypatch.setattr(gateway_main, "_proxy", orig_proxy)

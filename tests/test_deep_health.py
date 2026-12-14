from pathlib import Path

import httpx
from fastapi.testclient import TestClient


REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_fake_async_client(failing_hosts: dict[str, Exception | int] | None = None):
    failing = failing_hosts or {}

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url: str):
            for host_key, outcome in failing.items():
                if host_key in url:
                    if isinstance(outcome, Exception):
                        raise outcome
                    return httpx.Response(status_code=outcome, json={"status": "error"})
            return httpx.Response(status_code=200, json={"status": "ok"})

    return FakeAsyncClient


def test_deep_health_token_auth_503_and_401(monkeypatch):
    import gateway.main as gateway_main

    client = TestClient(gateway_main.app)

    monkeypatch.delenv("HEALTH_CHECK_TOKEN", raising=False)
    unconfigured = client.get("/health/deep")
    assert unconfigured.status_code == 503

    monkeypatch.setenv("HEALTH_CHECK_TOKEN", "super-secret-health-token")
    missing_hdr = client.get("/health/deep")
    assert missing_hdr.status_code == 401

    wrong_hdr = client.get("/health/deep", headers={"X-Health-Token": "wrong-token"})
    assert wrong_hdr.status_code == 401


def test_deep_health_healthy_200_and_degraded_503(monkeypatch):
    import gateway.main as gateway_main

    monkeypatch.setenv("HEALTH_CHECK_TOKEN", "super-secret-health-token")
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:6379/0")
    monkeypatch.setattr(gateway_main, "_ping_postgres_sync", lambda: None)
    monkeypatch.setattr(gateway_main, "_ping_redis_sync", lambda url: None)
    monkeypatch.setattr(gateway_main.httpx, "AsyncClient", _make_fake_async_client())

    client = TestClient(gateway_main.app)
    for path in ("/health/deep", "/api/health/deep"):
        resp = client.get(path, headers={"X-Health-Token": "super-secret-health-token"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "healthy"
        assert "timestamp_utc" in body
        expected_components = {
            "auth",
            "market-data",
            "engine",
            "broker",
            "ledger",
            "ai-assistant",
            "postgres",
            "redis",
        }
        assert set(body["components"].keys()) == expected_components
        for comp in body["components"].values():
            assert comp["ok"] is True
            assert isinstance(comp["latency_ms"], float)
            assert comp["error"] is None

    # Downstream service failure (engine HTTP 503 + ai-assistant ConnectError) -> 503 degraded
    monkeypatch.setattr(
        gateway_main.httpx,
        "AsyncClient",
        _make_fake_async_client(
            {
                "8003": 503,
                "8006": httpx.ConnectError("connection refused"),
            }
        ),
    )
    degraded = client.get("/health/deep", headers={"X-Health-Token": "super-secret-health-token"})
    assert degraded.status_code == 503
    deg_body = degraded.json()
    assert deg_body["status"] == "degraded"
    assert deg_body["components"]["engine"]["ok"] is False
    assert "503" in deg_body["components"]["engine"]["error"]
    assert deg_body["components"]["ai-assistant"]["ok"] is False
    assert "connection refused" in deg_body["components"]["ai-assistant"]["error"]
    assert deg_body["components"]["auth"]["ok"] is True
    assert deg_body["components"]["postgres"]["ok"] is True
    assert deg_body["components"]["redis"]["ok"] is True

    # Infrastructure failure (Redis down, services up) -> 503 degraded
    monkeypatch.setattr(gateway_main.httpx, "AsyncClient", _make_fake_async_client())
    monkeypatch.setattr(
        gateway_main,
        "_ping_redis_sync",
        lambda url: (_ for _ in ()).throw(RuntimeError("redis connection error")),
    )
    redis_down = client.get("/health/deep", headers={"X-Health-Token": "super-secret-health-token"})
    assert redis_down.status_code == 503
    assert redis_down.json()["status"] == "degraded"
    assert redis_down.json()["components"]["redis"]["ok"] is False
    assert "redis connection error" in redis_down.json()["components"]["redis"]["error"]


def test_compose_has_no_docker_sock_and_wires_gateway_health_deep():
    for fname in ("docker-compose.yml", "docker-compose.prod.yml"):
        text = (REPO_ROOT / fname).read_text(encoding="utf-8")
        assert "docker.sock" not in text
        assert "HEALTH_CHECK_TOKEN" in text
        assert "REDIS_URL" in text

import datetime
from pathlib import Path

import pandas as pd


REPO_ROOT = Path(__file__).resolve().parents[1]


def test_us_market_uses_empty_suffix_not_ns(monkeypatch, tmp_path):
    import services.market_data_service.provider as provider

    assert provider._normalize_market("US") == ("US", "")
    assert provider._normalize_market("USA") == ("US", "")
    assert provider._normalize_market("US (NASDAQ/NYSE)") == ("US", "")
    assert provider._normalize_market("NASDAQ") == ("US", "")
    assert provider._normalize_market("NYSE") == ("US", "")
    assert provider._normalize_market("NSE") == ("NSE", ".NS")
    assert provider._normalize_market("BSE") == ("BSE", ".BO")

    captured: dict = {}

    def fake_yfinance(ticker, from_date, to_date, suffix=".NS", interval="1d", from_listing=False):
        captured["ticker"] = ticker
        captured["suffix"] = suffix
        idx = [datetime.date(2025, 1, 2), datetime.date(2025, 1, 3)]
        return pd.DataFrame(
            {
                "Open": [240.0, 241.0],
                "High": [242.0, 243.0],
                "Low": [239.0, 240.0],
                "Close": [241.5, 242.5],
                "Volume": [1000000, 1100000],
            },
            index=idx,
        )

    def fail_nse(*args, **kwargs):
        raise AssertionError("NSE fetcher should not be called for market='US'")

    monkeypatch.setattr(provider, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(provider, "_get_redis_client", lambda: None)
    monkeypatch.setattr(provider, "_fetch_from_yfinance", fake_yfinance)
    monkeypatch.setattr(provider, "_fetch_from_nse", fail_nse)

    df = provider.get_historical_data(
        "AAPL",
        start_date=datetime.date(2025, 1, 1),
        end_date=datetime.date(2025, 1, 5),
        market="US",
    )
    assert not df.empty
    assert captured["ticker"] == "AAPL"
    assert captured["suffix"] == ""


def test_us_disk_cache_stale_end_date_refetches(monkeypatch, tmp_path):
    import services.market_data_service.provider as provider

    stale_csv = tmp_path / "AAPL_US_1d.csv"
    stale_csv.write_text(
        "DATE,Open,High,Low,Close,Volume\n2025-01-02,240.0,242.0,239.0,241.5,1000000\n",
        encoding="utf-8",
    )

    calls: list[tuple] = []

    def fake_yfinance(ticker, from_date, to_date, suffix="", interval="1d", from_listing=False):
        calls.append((ticker, from_date, to_date, suffix))
        idx = [datetime.date(2026, 1, 2), datetime.date(2026, 6, 15)]
        return pd.DataFrame(
            {
                "Open": [250.0, 260.0],
                "High": [252.0, 262.0],
                "Low": [249.0, 259.0],
                "Close": [251.0, 261.0],
                "Volume": [1200000, 1300000],
            },
            index=idx,
        )

    monkeypatch.setattr(provider, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(provider, "_get_redis_client", lambda: None)
    monkeypatch.setattr(provider, "_fetch_from_yfinance", fake_yfinance)

    df = provider.get_historical_data(
        "AAPL",
        start_date=datetime.date(2026, 1, 1),
        end_date=datetime.date(2026, 6, 15),
        market="US",
    )
    assert len(calls) == 1
    assert len(df) == 2
    assert df.index[0] == datetime.date(2026, 1, 2)


def test_nse_ticker_directory_redis_24h_cache_and_removed_search(monkeypatch):
    import datetime as dt
    from fastapi.testclient import TestClient
    import services.market_data_service.main as market_main
    import services.market_data_service.provider as provider

    provider._ticker_dir_cache.clear()
    store: dict[str, tuple[str, int | None]] = {}

    class FakeRedis:
        def get(self, key: str):
            item = store.get(key)
            return item[0] if item else None

        def set(self, key: str, value: str, ex: int | None = None):
            store[key] = (value, ex)

    fetch_calls: list[str] = []
    sample_nse_csv = (
        "\ufeffSYMBOL,NAME OF COMPANY, SERIES ,DATE OF LISTING\n"
        "RELIANCE,Reliance Industries Limited,EQ,29-NOV-1995\n"
        "NEWIPO2026,New IPO Tech Ltd,BE,30-DEC-2026\n"
        "DEBTBOND1,Some Debt NCD,N1,01-JAN-2025\n"
    )

    def fake_fetch(url: str, *, referer=None, timeout: float = 10.0):
        fetch_calls.append(url)
        return sample_nse_csv

    monkeypatch.setattr(provider, "_get_redis_client", lambda: FakeRedis())
    monkeypatch.setattr(provider, "_fetch_remote_text", fake_fetch)

    client = TestClient(market_main.app)

    # Live Yahoo search endpoint is removed so typing cannot trigger Yahoo 429 bans
    assert client.get("/market/search?q=apple").status_code == 404
    assert not hasattr(provider, "search_symbols")

    # 1st call populates Redis for 24h (86400s) with today's UTC updated_at timestamp
    resp1 = client.get("/market/tickers?market=NSE")
    assert resp1.status_code == 200
    body1 = resp1.json()
    assert body1["market"] == "NSE"
    assert body1["source"] == "nse_live"
    assert body1["cached"] is False
    assert body1["updated_at"].startswith(dt.datetime.now(dt.timezone.utc).date().isoformat())
    assert [t["symbol"] for t in body1["tickers"]] == ["RELIANCE", "NEWIPO2026"]
    assert store["tradeone:tickers:NSE:v1"][1] == 86400
    assert len(fetch_calls) == 1

    # 2nd call hits Redis cache without re-fetching upstream
    resp2 = client.get("/market/tickers?market=NSE")
    assert resp2.status_code == 200
    body2 = resp2.json()
    assert body2["cached"] is True
    assert body2["updated_at"] == body1["updated_at"]
    assert [t["symbol"] for t in body2["tickers"]] == ["RELIANCE", "NEWIPO2026"]
    assert len(fetch_calls) == 1


def test_nse_403_fails_over_silently_to_fallback(monkeypatch):
    import urllib.error
    import urllib.request
    from fastapi.testclient import TestClient
    import services.market_data_service.main as market_main
    import services.market_data_service.provider as provider

    provider._ticker_dir_cache.clear()
    store: dict[str, tuple[str, int | None]] = {}

    class FakeRedis:
        def get(self, key: str):
            item = store.get(key)
            return item[0] if item else None

        def set(self, key: str, value: str, ex: int | None = None):
            store[key] = (value, ex)

    url_calls: list[str] = []

    def fake_urlopen(req, timeout=10.0):
        url_calls.append(req.full_url)
        raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", None, None)

    monkeypatch.setattr(provider, "_get_redis_client", lambda: FakeRedis())
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    client = TestClient(market_main.app)
    resp = client.get("/market/tickers?market=NSE")
    assert resp.status_code == 200
    body = resp.json()
    assert body == {
        "market": "NSE",
        "source": "fallback",
        "cached": False,
        "updated_at": None,
        "count": 0,
        "tickers": [],
    }
    assert store["tradeone:tickers:NSE:cooldown"] == ("1", 900)
    assert len(url_calls) == 2

    # Subsequent call during cooldown skips upstream HTTP requests completely
    resp2 = client.get("/market/tickers?market=NSE")
    assert resp2.status_code == 200
    assert resp2.json()["source"] == "fallback"
    assert len(url_calls) == 2


def test_us_nasdaq_trader_directory_parsing_and_redis_cache(monkeypatch):
    from fastapi.testclient import TestClient
    import services.market_data_service.main as market_main
    import services.market_data_service.provider as provider

    provider._ticker_dir_cache.clear()
    store: dict[str, tuple[str, int | None]] = {}

    class FakeRedis:
        def get(self, key: str):
            item = store.get(key)
            return item[0] if item else None

        def set(self, key: str, value: str, ex: int | None = None):
            store[key] = (value, ex)

    nasdaq_sample = (
        "Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares\n"
        "AAPL|Apple Inc. - Common Stock|Q|N|N|100|N|N\n"
        "NEWUSIPO|New US IPO Inc. - Common Stock|Q|N|N|100|N|N\n"
        "ZTST|Test Security|G|Y|N|100|N|N\n"
        "File Creation Time: 1230202621:31|||||||\n"
    )
    other_sample = (
        "ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol\n"
        "JPM|J P Morgan Chase & Co Common Stock|N|JPM|N|100|N|JPM\n"
        "SPY|SPDR S&P 500|P|SPY|Y|100|N|SPY\n"
        "BAC$B|Bank of America Preferred|N|BACpB|N|100|N|BAC-B\n"
        "File Creation Time: 1230202621:31|||||||\n"
    )

    def fake_fetch(url: str, *, referer=None, timeout: float = 10.0):
        if "nasdaqlisted.txt" in url:
            return nasdaq_sample
        if "otherlisted.txt" in url:
            return other_sample
        return None

    monkeypatch.setattr(provider, "_get_redis_client", lambda: FakeRedis())
    monkeypatch.setattr(provider, "_fetch_remote_text", fake_fetch)

    client = TestClient(market_main.app)
    resp = client.get("/market/tickers?market=US")
    assert resp.status_code == 200
    body = resp.json()
    assert body["market"] == "US"
    assert body["source"] == "nasdaq_trader"
    assert body["cached"] is False
    assert body["updated_at"] is not None
    assert [(t["symbol"], t["exchange"]) for t in body["tickers"]] == [
        ("AAPL", "NASDAQ"),
        ("NEWUSIPO", "NASDAQ"),
        ("JPM", "NYSE"),
        ("SPY", "NYSE Arca"),
    ]
    assert store["tradeone:tickers:US:v1"][1] == 86400

    # BSE skips upstream fetches and returns clean silent fallback
    bse_resp = client.get("/market/tickers?market=BSE")
    assert bse_resp.status_code == 200
    assert bse_resp.json()["source"] == "fallback"


def test_caddyfile_and_dockerfile_stage3_contract():
    caddy = (REPO_ROOT / "Caddyfile").read_text(encoding="utf-8")
    assert "{$TRADEONE_DOMAIN::80}" in caddy
    assert "Strict-Transport-Security" in caddy
    assert "X-Content-Type-Options" in caddy
    assert "X-Frame-Options" in caddy
    assert "handle /api/*" in caddy
    assert "handle /kite/callback*" in caddy
    assert "reverse_proxy gateway:8000" in caddy
    assert "root * /srv/frontend" in caddy
    assert "try_files {path} /index.html" in caddy
    assert "file_server" in caddy

    dockerfile = (REPO_ROOT / "frontend-react" / "Dockerfile").read_text(encoding="utf-8")
    assert "FROM node:22-alpine" in dockerfile
    assert "npm ci" in dockerfile
    assert "npm run build" in dockerfile
    assert "FROM caddy:2-alpine" in dockerfile
    assert "COPY --from=builder /app/dist /srv/frontend" in dockerfile
    assert "COPY Caddyfile /etc/caddy/Caddyfile" in dockerfile


def test_frontend_react_zero_secrets_or_vite_env_leaks():
    forbidden = [
        "VITE_",
        "GEMINI_API_KEY",
        "JWT_SECRET_KEY",
        "KITE_API_SECRET",
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "github_pat_",
    ]
    files_to_scan = [
        REPO_ROOT / "frontend-react" / "index.html",
        REPO_ROOT / "frontend-react" / "vite.config.ts",
        *(REPO_ROOT / "frontend-react" / "src").rglob("*"),
    ]
    for path in files_to_scan:
        if path.is_file():
            content = path.read_text(encoding="utf-8")
            for needle in forbidden:
                assert needle not in content, f"Forbidden secret/env pattern {needle} found in {path}"


def test_ci_workflow_points_frontend_to_react_and_ignores_infra():
    ci_text = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "paths-ignore:" in ci_text
    assert '"infra/**"' in ci_text
    assert "working-directory: frontend-react" in ci_text
    assert "npx tsc --noEmit" in ci_text
    assert "npm run build" in ci_text
    assert "frontend/Dockerfile" not in ci_text
    assert "ecr-push" not in ci_text


def test_admin_users_tab_restored_without_aiops():
    src_dir = REPO_ROOT / "frontend-react" / "src"
    api_text = (src_dir / "api.ts").read_text(encoding="utf-8")
    app_text = (src_dir / "App.tsx").read_text(encoding="utf-8")
    topbar_text = (src_dir / "components" / "WorkspaceTopBar.tsx").read_text(encoding="utf-8")
    admin_view_text = (src_dir / "components" / "AdminUsersView.tsx").read_text(encoding="utf-8")

    assert '"/api/users"' in api_text
    assert "`/api/users/${userId}`" in api_text
    assert "aiops" not in api_text.lower()
    assert not (src_dir / "components" / "AdminAIOpsView.tsx").exists()
    assert "AdminUsersView" in app_text
    assert 'activeTab === "admin"' in app_text
    assert "isAdmin" in topbar_text
    assert "Delete User" in admin_view_text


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


def test_us_symbol_search_filters_nasdaq_and_nyse(monkeypatch):
    import yfinance as yf
    import services.market_data_service.provider as provider

    provider._search_cache.clear()

    class FakeSearch:
        def __init__(self, query, **kwargs):
            self.quotes = [
                {"symbol": "AAPL", "shortname": "Apple Inc.", "exchange": "NMS", "quoteType": "EQUITY"},
                {"symbol": "JPM", "shortname": "JPMorgan Chase & Co.", "exchange": "NYQ", "quoteType": "EQUITY"},
                {"symbol": "APC.DE", "shortname": "Apple Inc.", "exchange": "GER", "quoteType": "EQUITY"},
                {"symbol": "TCS.NS", "shortname": "TCS", "exchange": "NSI", "quoteType": "EQUITY"},
            ]

    monkeypatch.setattr(yf, "Search", FakeSearch)
    res = provider.search_symbols("apple", market="US", limit=10)
    assert [r["symbol"] for r in res] == ["AAPL", "JPM"]
    assert res[0]["exchange"] == "NASDAQ"
    assert res[1]["exchange"] == "NYSE"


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
    assert "npx tsc --noEmit" in ci_text
    assert "npm run build" in ci_text
    assert "dockerfile: frontend-react/Dockerfile" in ci_text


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


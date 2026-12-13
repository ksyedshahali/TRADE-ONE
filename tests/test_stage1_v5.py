import datetime
import json
import logging
import os
import subprocess
import sys

import httpx
import pandas as pd
import pytest
from fastapi.responses import Response
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def isolated_stage1_db(tmp_path):
    from shared.database import Base
    import shared.models  # noqa: F401

    db_path = tmp_path / "stage1_test.db"
    test_engine = create_engine(
        f"sqlite:///{db_path.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    TestSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
    Base.metadata.create_all(bind=test_engine)
    try:
        yield test_engine, TestSessionLocal
    finally:
        test_engine.dispose()


def test_alembic_upgrade_0003_on_temp_sqlite(tmp_path):
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    db_file = tmp_path / "alembic_0003.db"
    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite:///{db_file.as_posix()}"
    env["SQLSERVER_ODBC_STR"] = ""

    up = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=repo_root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert up.returncode == 0, up.stderr

    eng = create_engine(f"sqlite:///{db_file.as_posix()}")
    try:
        cols = {c["name"]: c for c in inspect(eng).get_columns("Users")}
        assert "KiteApiKeyEncrypted" in cols
        assert "KiteApiSecretEncrypted" in cols
        assert "AutoTradeEnabled" in cols
        assert "AutoTradeMode" in cols
        assert "AutoTradeWatchlist" in cols
        assert "AutoTradeStrategyID" in cols
        assert "AutoTradeMarket" in cols
        assert "LastWatchlistScanAt" in cols
        assert "LastWatchlistScanJson" in cols
    finally:
        eng.dispose()


def test_auth_startup_auto_bootstrap_idempotent_and_never_logs_password(isolated_stage1_db, monkeypatch, caplog):
    _, TestSessionLocal = isolated_stage1_db
    from shared.database import get_db
    from shared.models import User
    from shared.security import verify_password
    import services.auth_service.main as auth_main

    secret = "V5StartupSecret!2026"
    monkeypatch.setenv("BOOTSTRAP_ADMIN_USERNAME", "v5admin")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "V5Admin@TradeOne.local")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", secret)
    monkeypatch.setattr(auth_main, "init_db", lambda: None)

    def override_get_db():
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    auth_main.app.dependency_overrides[get_db] = override_get_db
    try:
        with caplog.at_level(logging.DEBUG):
            with TestClient(auth_main.app):
                pass
            # Second startup must be idempotent
            with TestClient(auth_main.app):
                pass
    finally:
        auth_main.app.dependency_overrides.clear()

    assert secret not in caplog.text

    with TestSessionLocal() as db:
        admins = db.query(User).filter(User.Username == "v5admin").all()
        assert len(admins) == 1
        assert admins[0].Role == "admin"
        assert admins[0].Email == "v5admin@tradeone.local"
        assert admins[0].PasswordHash.startswith("$2")
        assert verify_password(secret, admins[0].PasswordHash) is True


def test_per_user_encrypted_kite_config_and_fallback(isolated_stage1_db, monkeypatch):
    _, TestSessionLocal = isolated_stage1_db
    from shared.database import get_db
    from shared.models import User
    from shared.security import create_access_token, decrypt_secret, hash_password
    import services.broker_service.main as broker_main
    import services.broker_service.kite_client as kite_client

    monkeypatch.setattr(broker_main, "init_db", lambda: None)
    monkeypatch.setattr(broker_main.settings, "ENABLE_AUTO_TRADE_SCHEDULER", False)
    monkeypatch.setattr(broker_main.settings, "KITE_API_KEY", "global_env_key")
    monkeypatch.setattr(broker_main.settings, "KITE_API_SECRET", "global_env_secret")

    with TestSessionLocal() as db:
        u1 = User(Username="trader_a", Email="a@t.local", PasswordHash=hash_password("Pass123!"), Role="user")
        u2 = User(Username="trader_b", Email="b@t.local", PasswordHash=hash_password("Pass123!"), Role="user")
        db.add_all([u1, u2])
        db.commit()
        db.refresh(u1)
        db.refresh(u2)
        u1_id, u2_id = u1.UserID, u2.UserID

    tok_a = create_access_token(u1_id, "trader_a", "user")
    tok_b = create_access_token(u2_id, "trader_b", "user")

    def override_get_db():
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    broker_main.app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(broker_main.app)

        # User B has no personal keys -> falls back to global env KITE_API_KEY, OFF by default
        cfg_b = client.get("/broker/config", headers={"Authorization": f"Bearer {tok_b}"})
        assert cfg_b.status_code == 200
        assert cfg_b.json()["key_configured"] is False
        assert cfg_b.json()["using_global_fallback"] is True
        assert cfg_b.json()["auto_trade_enabled"] is False
        assert cfg_b.json()["auto_trade_mode"] == "PAPER"
        assert cfg_b.json()["live_eligible"] is False

        # Tier 2B fail-closed: User B cannot enable LIVE with global fallback / no personal keys
        bad_live_b = client.put(
            "/broker/config",
            headers={"Authorization": f"Bearer {tok_b}"},
            json={"auto_trade_enabled": True, "auto_trade_mode": "LIVE"},
        )
        assert bad_live_b.status_code == 400

        # Tier 2A opt-in: User B CAN toggle PAPER auto-trade without Kite keys
        paper_b = client.put(
            "/broker/config",
            headers={"Authorization": f"Bearer {tok_b}"},
            json={"auto_trade_enabled": True, "auto_trade_mode": "PAPER"},
        )
        assert paper_b.status_code == 200
        assert paper_b.json()["auto_trade_enabled"] is True
        assert paper_b.json()["auto_trade_mode"] == "PAPER"

        # Tier 2B fail-closed: Saving personal keys WITHOUT an active daily Kite session cannot enable LIVE
        no_sess_a = client.put(
            "/broker/config",
            headers={"Authorization": f"Bearer {tok_a}"},
            json={
                "kite_api_key": "user_a_secret_key",
                "kite_api_secret": "user_a_secret_val",
                "auto_trade_enabled": True,
                "auto_trade_mode": "LIVE",
            },
        )
        assert no_sess_a.status_code == 400

        # User A saves personal encrypted Kite API key/secret first (OFF by default)
        put_a_keys = client.put(
            "/broker/config",
            headers={"Authorization": f"Bearer {tok_a}"},
            json={
                "kite_api_key": "user_a_secret_key",
                "kite_api_secret": "user_a_secret_val",
            },
        )
        assert put_a_keys.status_code == 200
        assert put_a_keys.json()["key_configured"] is True
        assert put_a_keys.json()["secret_configured"] is True
        assert put_a_keys.json()["live_eligible"] is False
        assert put_a_keys.json()["auto_trade_enabled"] is False

        # Still cannot enable LIVE without exchanging a daily request_token
        still_locked_a = client.put(
            "/broker/config",
            headers={"Authorization": f"Bearer {tok_a}"},
            json={"auto_trade_enabled": True, "auto_trade_mode": "LIVE"},
        )
        assert still_locked_a.status_code == 400

        # Exchange request_token (mocked) -> User A unlocks LIVE auto-trade
        class FakeKiteSession:
            def generate_session(self, req_token, api_secret=None):
                assert req_token == "req_tok_123"
                assert api_secret == "user_a_secret_val"
                return {"access_token": "daily_access_tok_a"}

        with monkeypatch.context() as m:
            m.setattr(broker_main, "get_kite_instance", lambda **kw: FakeKiteSession())
            put_a = client.put(
                "/broker/config",
                headers={"Authorization": f"Bearer {tok_a}"},
                json={
                    "request_token": "req_tok_123",
                    "auto_trade_enabled": True,
                    "auto_trade_mode": "LIVE",
                },
            )
        assert put_a.status_code == 200
        body_a = put_a.json()
        assert body_a["key_configured"] is True
        assert body_a["secret_configured"] is True
        assert body_a["token_configured"] is True
        assert body_a["live_eligible"] is True
        assert body_a["using_global_fallback"] is False
        assert body_a["auto_trade_enabled"] is True
        assert body_a["auto_trade_mode"] == "LIVE"
        assert "user_a_secret_key" not in json.dumps(body_a)
        assert "user_a_secret_val" not in json.dumps(body_a)

        # Verify /broker/login-url uses user A's key when Bearer token is passed, and global fallback without
        url_a = client.get("/broker/login-url", headers={"Authorization": f"Bearer {tok_a}"})
        assert url_a.status_code == 200
        assert "user_a_secret_key" in url_a.json()["login_url"]

        url_anon = client.get("/broker/login-url")
        assert url_anon.status_code == 200
        assert "global_env_key" in url_anon.json()["login_url"]

        with TestSessionLocal() as db:
            db_a = db.query(User).filter(User.UserID == u1_id).one()
            assert db_a.KiteApiKeyEncrypted != "user_a_secret_key"
            assert db_a.KiteApiSecretEncrypted != "user_a_secret_val"
            assert decrypt_secret(db_a.KiteApiKeyEncrypted) == "user_a_secret_key"
            assert decrypt_secret(db_a.KiteApiSecretEncrypted) == "user_a_secret_val"
            k, s, fb = kite_client.resolve_user_kite_credentials(db_a)
            assert (k, s, fb) == ("user_a_secret_key", "user_a_secret_val", False)

        # Clearing credentials resets LIVE & AutoTradeEnabled to fail-closed OFF / PAPER
        cleared_a = client.put(
            "/broker/config",
            headers={"Authorization": f"Bearer {tok_a}"},
            json={"clear_credentials": True},
        )
        assert cleared_a.status_code == 200
        assert cleared_a.json()["key_configured"] is False
        assert cleared_a.json()["token_configured"] is False
        assert cleared_a.json()["live_eligible"] is False
        assert cleared_a.json()["auto_trade_enabled"] is False
        assert cleared_a.json()["auto_trade_mode"] == "PAPER"
    finally:
        broker_main.app.dependency_overrides.clear()


def test_scheduler_cron_paper_live_zero_ghost_trades_and_admin_trigger(isolated_stage1_db, monkeypatch):
    _, TestSessionLocal = isolated_stage1_db
    from shared.database import get_db
    from shared.models import TradeLog, User, UserStrategy
    from shared.security import create_access_token, encrypt_secret, hash_password
    from services.broker_service.scheduler import create_scheduler, run_scheduled_scan
    from services.engine_service.custom_strategy import evaluate_latest_custom_signals
    import services.broker_service.main as broker_main
    import gateway.main as gateway_main

    # 1. Verify APScheduler triggers at 08:40 Asia/Kolkata Mon-Fri + daily watchlist scans
    sched = create_scheduler(lambda: None)
    job = sched.get_job("tradeone_premarket_autotrade")
    assert job is not None
    assert str(job.trigger.timezone) == "Asia/Kolkata"
    assert "08:40" in str(job.trigger) or "hour='8', minute='40'" in str(job.trigger)
    assert sched.get_job("tradeone_watchlist_nightly_refresh") is not None
    assert sched.get_job("tradeone_watchlist_premarket_scan") is not None

    # 2. Verify zero-eval custom BUY & SELL rule signal evaluation
    dates = [datetime.date(2026, 1, 1) + datetime.timedelta(days=i) for i in range(15)]
    df_buy = pd.DataFrame(
        {
            "Open": [100.0] * 14 + [110.0],
            "High": [101.0] * 14 + [115.0],
            "Low": [99.0] * 14 + [109.0],
            "Close": [100.0] * 14 + [112.0],
            "Volume": [1000] * 15,
        },
        index=dates,
    )
    buy_res = evaluate_latest_custom_signals(df_buy, "Close > SMA(9)", "Close < SMA(9)")
    assert buy_res["buy_signal"] is True
    assert buy_res["sell_signal"] is False

    df_sell = pd.DataFrame(
        {
            "Open": [110.0] * 14 + [95.0],
            "High": [111.0] * 14 + [96.0],
            "Low": [109.0] * 14 + [90.0],
            "Close": [110.0] * 14 + [91.0],
            "Volume": [1000] * 15,
        },
        index=dates,
    )
    sell_res = evaluate_latest_custom_signals(df_sell, "Close > SMA(9)", "Close < SMA(9)")
    assert sell_res["buy_signal"] is False
    assert sell_res["sell_signal"] is True

    # 3. Verify PAPER buy -> PAPER sell & LIVE zero-ghost-trades
    with TestSessionLocal() as db:
        paper_user = User(
            Username="paper_trader",
            Email="paper@t.local",
            PasswordHash=hash_password("Pass123!"),
            Role="user",
            AutoTradeEnabled=True,
            AutoTradeMode="PAPER",
        )
        live_no_token = User(
            Username="live_notok",
            Email="notok@t.local",
            PasswordHash=hash_password("Pass123!"),
            Role="user",
            AutoTradeEnabled=True,
            AutoTradeMode="LIVE",
        )
        live_ok = User(
            Username="live_ok",
            Email="ok@t.local",
            PasswordHash=hash_password("Pass123!"),
            Role="user",
            KiteApiKeyEncrypted=encrypt_secret("live_k"),
            KiteAccessTokenEncrypted=encrypt_secret("live_tok"),
            AutoTradeEnabled=True,
            AutoTradeMode="LIVE",
        )
        admin_user = User(
            Username="boss",
            Email="boss@t.local",
            PasswordHash=hash_password("AdminPass123!"),
            Role="admin",
            AutoTradeEnabled=False,
        )
        db.add_all([paper_user, live_no_token, live_ok, admin_user])
        db.commit()
        for u in (paper_user, live_no_token, live_ok, admin_user):
            db.refresh(u)

        db.add_all(
            [
                UserStrategy(UserID=paper_user.UserID, Ticker="TCS", StrategyName="Custom", BuyRule="Close > SMA(9)", SellRule="Close < SMA(9)"),
                UserStrategy(UserID=live_no_token.UserID, Ticker="INFY", StrategyName="Custom", BuyRule="Close > SMA(9)", SellRule="Close < SMA(9)"),
                UserStrategy(UserID=live_ok.UserID, Ticker="RELIANCE", StrategyName="Custom", BuyRule="Close > SMA(9)", SellRule="Close < SMA(9)"),
            ]
        )
        db.commit()

        def fake_buy_eval(payload):
            return {
                "strategy_name": payload["strategy_name"],
                "items": [
                    {
                        "ticker": t,
                        "data_found": True,
                        "close": 112.0,
                        "limit_price": 112.0,
                        "buy_signal": True,
                        "sell_signal": False,
                    }
                    for t in payload["tickers"]
                ],
            }

        class FakeKite:
            VARIETY_AMO = "amo"
            EXCHANGE_NSE = "NSE"
            PRODUCT_CNC = "CNC"
            ORDER_TYPE_LIMIT = "LIMIT"

            def place_order(self, **kwargs):
                return "KITE-AMO-12345"

        buy_run = run_scheduled_scan(
            db=db,
            signal_evaluator=fake_buy_eval,
            kite_factory=lambda **kw: FakeKite(),
        )
        assert buy_run["users_scanned"] == 3
        paper_logs = db.query(TradeLog).filter(TradeLog.UserID == paper_user.UserID).all()
        assert len(paper_logs) == 1
        assert paper_logs[0].BrokerOrderID.startswith("PAPER-")
        assert paper_logs[0].Status == "Paper Executed"

        # Zero ghost trades when LIVE user has no access token
        assert db.query(TradeLog).filter(TradeLog.UserID == live_no_token.UserID).count() == 0

        # Live user with token gets confirmed receipt
        live_logs = db.query(TradeLog).filter(TradeLog.UserID == live_ok.UserID).all()
        assert len(live_logs) == 1
        assert live_logs[0].BrokerOrderID == "KITE-AMO-12345"

        # Now simulate SELL signal -> closes PAPER trade and computes PnL
        def fake_sell_eval(payload):
            return {
                "strategy_name": payload["strategy_name"],
                "items": [
                    {
                        "ticker": t,
                        "data_found": True,
                        "close": 123.2,
                        "limit_price": 123.2,
                        "buy_signal": False,
                        "sell_signal": True,
                    }
                    for t in payload["tickers"]
                ],
            }

        class FailingKite(FakeKite):
            def place_order(self, **kwargs):
                raise RuntimeError("RMS rejected")

        run_scheduled_scan(
            db=db,
            signal_evaluator=fake_sell_eval,
            kite_factory=lambda **kw: FailingKite(),
        )
        db.expire_all()
        closed_paper = db.query(TradeLog).filter(TradeLog.UserID == paper_user.UserID).one()
        assert closed_paper.Status == "Closed"
        assert closed_paper.ExitPrice == 123.2
        assert closed_paper.PnL == 10.0

        # Failing LIVE SELL must NOT close the LIVE trade (zero ghost trades)
        still_open_live = db.query(TradeLog).filter(TradeLog.UserID == live_ok.UserID).one()
        assert still_open_live.Status == "Strategy Triggered"
        assert still_open_live.ExitDate is None

        user_jwt = create_access_token(paper_user.UserID, paper_user.Username, "user")
        admin_jwt = create_access_token(admin_user.UserID, admin_user.Username, "admin")

    # 4. Verify Gateway POST /api/orchestrator/run-scheduled-scan requires admin (403 vs 200)
    def override_get_db():
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    monkeypatch.setattr(broker_main, "init_db", lambda: None)
    monkeypatch.setattr(broker_main.settings, "ENABLE_AUTO_TRADE_SCHEDULER", False)
    broker_main.app.dependency_overrides[get_db] = override_get_db
    orig_proxy = gateway_main._proxy

    async def inproc_proxy(request, target_base_url, target_path):
        if target_base_url == gateway_main.settings.BROKER_SERVICE_URL:
            hdrs = {k: v for k, v in request.headers.items() if k.lower() in {"authorization", "content-type", "accept"}}
            body = await request.body()
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=broker_main.app), base_url=target_base_url) as c:
                r = await c.request(method=request.method, url=target_path, headers=hdrs, content=body)
            return Response(content=r.content, status_code=r.status_code)
        return await orig_proxy(request, target_base_url, target_path)

    gateway_main._proxy = inproc_proxy
    monkeypatch.setattr("services.broker_service.main.run_scheduled_scan", lambda **kw: {"users_scanned": 0, "executions": []})
    try:
        gw_client = TestClient(gateway_main.app)
        forbidden = gw_client.post(
            "/api/orchestrator/run-scheduled-scan",
            headers={"Authorization": f"Bearer {user_jwt}"},
        )
        assert forbidden.status_code == 403

        allowed = gw_client.post(
            "/api/orchestrator/run-scheduled-scan",
            headers={"Authorization": f"Bearer {admin_jwt}"},
        )
        assert allowed.status_code == 200
        assert allowed.json()["users_scanned"] == 0
    finally:
        gateway_main._proxy = orig_proxy
        broker_main.app.dependency_overrides.clear()


def test_user_scan_now_honors_saved_strategy_paper_mode_and_tenant_isolation(isolated_stage1_db, monkeypatch):
    _, TestSessionLocal = isolated_stage1_db
    from shared.database import get_db
    from shared.models import TradeLog, User, UserStrategy
    from shared.security import create_access_token, hash_password
    import services.broker_service.main as broker_main
    import services.broker_service.scheduler as broker_scheduler

    with TestSessionLocal() as db:
        u_paper = User(
            Username="scan_paper",
            Email="scan_paper@t.local",
            PasswordHash=hash_password("Pass123!"),
            Role="user",
            AutoTradeEnabled=False,
            AutoTradeMode="PAPER",
        )
        u_other = User(
            Username="scan_other",
            Email="scan_other@t.local",
            PasswordHash=hash_password("Pass123!"),
            Role="user",
            AutoTradeEnabled=False,
            AutoTradeMode="LIVE",
        )
        db.add_all([u_paper, u_other])
        db.commit()
        db.refresh(u_paper)
        db.refresh(u_other)

        strat_paper = UserStrategy(
            UserID=u_paper.UserID,
            Ticker="TCS",
            StrategyName="Custom Momentum",
            BuyRule="Close > SMA(20)",
            SellRule="Close < SMA(20)",
        )
        strat_other = UserStrategy(
            UserID=u_other.UserID,
            Ticker="INFY",
            StrategyName="Other Rule",
            BuyRule="Close > SMA(9)",
            SellRule="Close < SMA(9)",
        )
        db.add_all([strat_paper, strat_other])
        db.commit()
        db.refresh(strat_paper)
        db.refresh(strat_other)

        u_paper_id, strat_paper_id, strat_other_id = u_paper.UserID, strat_paper.StrategyID, strat_other.StrategyID

    tok_paper = create_access_token(u_paper_id, "scan_paper", "user")

    captured_payloads = []

    def fake_eval(payload):
        captured_payloads.append(payload)
        return {
            "strategy_name": payload["strategy_name"],
            "items": [
                {
                    "ticker": t,
                    "data_found": True,
                    "close": 3500.0,
                    "limit_price": 3500.0,
                    "buy_signal": True,
                    "sell_signal": False,
                    "reason": "BUY: Close > SMA(20)",
                }
                for t in payload["tickers"]
            ],
        }

    def override_get_db():
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    monkeypatch.setattr(broker_main, "init_db", lambda: None)
    monkeypatch.setattr(broker_main.settings, "ENABLE_AUTO_TRADE_SCHEDULER", False)
    monkeypatch.setattr(broker_scheduler, "_default_signal_evaluator", fake_eval)
    broker_main.app.dependency_overrides[get_db] = override_get_db

    try:
        client = TestClient(broker_main.app)

        # 1. Tenant isolation: cannot scan using another user's strategy_id
        forbid = client.post(
            "/broker/scan-now",
            headers={"Authorization": f"Bearer {tok_paper}"},
            json={"tickers": ["TCS"], "strategy_id": strat_other_id, "auto_execute": True},
        )
        assert forbid.status_code == 404

        # 2. Dry-run scan evaluates user's saved BuyRule/SellRule without writing TradeLog
        dry = client.post(
            "/broker/scan-now",
            headers={"Authorization": f"Bearer {tok_paper}"},
            json={"tickers": ["TCS"], "strategy_id": strat_paper_id, "auto_execute": False},
        )
        assert dry.status_code == 200
        assert dry.json()["mode"] == "PAPER"
        assert len(dry.json()["buy_candidates"]) == 1
        assert dry.json()["executions"][0]["executed"] is False
        assert captured_payloads[-1]["buy_rule"] == "Close > SMA(20)"

        with TestSessionLocal() as db:
            assert db.query(TradeLog).filter(TradeLog.UserID == u_paper_id).count() == 0

        # 3. Auto-execute in PAPER mode creates PAPER order even when AutoTradeEnabled=False
        paper_exec = client.post(
            "/broker/scan-now",
            headers={"Authorization": f"Bearer {tok_paper}"},
            json={"tickers": ["TCS"], "strategy_id": strat_paper_id, "auto_execute": True, "quantity": 2},
        )
        assert paper_exec.status_code == 200
        body = paper_exec.json()
        assert body["executions"][0]["executed"] is True
        assert body["executions"][0]["mode"] == "PAPER"
        assert body["executions"][0]["order_id"].startswith("PAPER-")

        with TestSessionLocal() as db:
            logs = db.query(TradeLog).filter(TradeLog.UserID == u_paper_id).all()
            assert len(logs) == 1
            assert logs[0].Status == "Paper Executed"
            assert logs[0].BrokerOrderID == body["executions"][0]["order_id"]
    finally:
        broker_main.app.dependency_overrides.clear()


def test_listing_month_december_breakout_and_per_user_watchlist_isolation(isolated_stage1_db, monkeypatch):
    _, TestSessionLocal = isolated_stage1_db
    from shared.database import get_db
    from shared.models import User, UserStrategy
    from shared.security import create_access_token, hash_password
    from services.engine_service.custom_strategy import evaluate_latest_custom_signals
    from services.broker_service.scheduler import run_daily_watchlist_scans, warm_watchlist_caches
    import services.broker_service.main as broker_main
    import services.broker_service.scheduler as broker_scheduler

    # 1. Verify Nov 19 listing month high ($115.10) -> Dec 3 breakout triggers BUY + 5% Limit Price
    nov_dates = [datetime.date(2026, 11, d) for d in (19, 20, 23, 24, 25, 27, 30)]
    dec_dates = [datetime.date(2026, 12, d) for d in (1, 2, 3)]
    all_dates = nov_dates + dec_dates
    highs = [108.0, 112.0, 115.10, 113.5, 111.0, 112.5, 114.0, 114.5, 115.0, 118.2]
    closes = [105.0, 110.0, 114.0, 112.0, 110.5, 111.8, 113.0, 113.9, 114.8, 117.5]
    df_ipo = pd.DataFrame(
        {
            "Open": closes,
            "High": highs,
            "Low": [c - 2.0 for c in closes],
            "Close": closes,
            "Volume": [500000] * len(all_dates),
        },
        index=all_dates,
    )
    buy_rule = "Close Is Greater Than (>) Listing Month High AND Arm Limit Order (5% Zone) Tomorrow"
    sell_rule = "Lock Ticker on 50% Profit OR Close Is Less Than (<) Listing Month High"
    sig = evaluate_latest_custom_signals(df_ipo, buy_rule, sell_rule)
    assert sig["buy_signal"] is True
    assert sig["sell_signal"] is False
    assert sig["signal_date"] == "2026-12-03"
    assert sig["limit_price"] == round(115.10 * 1.05, 2)
    assert "Listing Month High" in sig["buy_reason"]

    # 2. Verify multi-tenant watchlist persistence, GET /broker/watchlist/signals, and targeted cache warming
    with TestSessionLocal() as db:
        u1 = User(Username="wl_user1", Email="wl1@t.local", PasswordHash=hash_password("Pass123!"), Role="user")
        u2 = User(Username="wl_user2", Email="wl2@t.local", PasswordHash=hash_password("Pass123!"), Role="user")
        db.add_all([u1, u2])
        db.commit()
        db.refresh(u1)
        db.refresh(u2)
        s1 = UserStrategy(UserID=u1.UserID, Ticker="PORTFOLIO", StrategyName="IPO Breakout", BuyRule=buy_rule, SellRule=sell_rule)
        s2 = UserStrategy(UserID=u2.UserID, Ticker="PORTFOLIO", StrategyName="U2 Strat", BuyRule="Close > SMA(9)", SellRule="Close < SMA(9)")
        db.add_all([s1, s2])
        db.commit()
        db.refresh(s1)
        db.refresh(s2)
        u1_id, u2_id, s1_id, s2_id = u1.UserID, u2.UserID, s1.StrategyID, s2.StrategyID

    tok1 = create_access_token(u1_id, "wl_user1", "user")
    tok2 = create_access_token(u2_id, "wl_user2", "user")

    eval_calls = []

    def fake_eval(payload):
        eval_calls.append(payload)
        return {
            "strategy_name": payload["strategy_name"],
            "items": [
                {
                    "ticker": t,
                    "data_found": True,
                    "close": 117.5,
                    "limit_price": 120.86,
                    "signal_date": "2026-12-03",
                    "buy_signal": t == "ANTP",
                    "sell_signal": False,
                    "buy_reason": "Close Is Greater Than (>) Listing Month High" if t == "ANTP" else "",
                    "sell_reason": "",
                    "reason": "BUY" if t == "ANTP" else "No signal",
                }
                for t in payload["tickers"]
            ],
        }

    def override_get_db():
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    monkeypatch.setattr(broker_main, "init_db", lambda: None)
    monkeypatch.setattr(broker_main.settings, "ENABLE_AUTO_TRADE_SCHEDULER", False)
    monkeypatch.setattr(broker_scheduler, "_default_signal_evaluator", fake_eval)
    broker_main.app.dependency_overrides[get_db] = override_get_db
    try:
        client = TestClient(broker_main.app)

        # User 2 cannot bind User 1's strategy in /broker/config
        bad_cfg = client.put(
            "/broker/config",
            headers={"Authorization": f"Bearer {tok2}"},
            json={"auto_trade_strategy_id": s1_id, "watchlist": ["INFY"]},
        )
        assert bad_cfg.status_code == 404

        # User 1 scans US watchlist -> persists watchlist, strategy, market cleanly
        scan1 = client.post(
            "/broker/scan-now",
            headers={"Authorization": f"Bearer {tok1}"},
            json={"tickers": ["ANTP", "NVDA"], "strategy_id": s1_id, "auto_execute": False, "market": "US"},
        )
        assert scan1.status_code == 200
        assert scan1.json()["watchlist"] == ["ANTP", "NVDA"]
        assert scan1.json()["market"] == "US"
        assert [c["ticker"] for c in scan1.json()["buy_candidates"]] == ["ANTP"]

        # User 2 has independent empty watchlist until they configure their own
        wl2 = client.get("/broker/watchlist/signals", headers={"Authorization": f"Bearer {tok2}"})
        assert wl2.status_code == 200
        assert wl2.json()["watchlist"] == []
        assert wl2.json()["evaluated"] == []

        # User 1 logs back in -> GET /broker/watchlist/signals evaluates only User 1's watchlist
        wl1 = client.get("/broker/watchlist/signals", headers={"Authorization": f"Bearer {tok1}"})
        assert wl1.status_code == 200
        assert wl1.json()["watchlist"] == ["ANTP", "NVDA"]
        assert [c["ticker"] for c in wl1.json()["buy_candidates"]] == ["ANTP"]
        assert eval_calls[-1]["market"] == "US"
        assert eval_calls[-1]["tickers"] == ["ANTP", "NVDA"]

        # Cache warmer fetches ONLY tickers present in users' watchlists
        warmed_pairs = []
        with TestSessionLocal() as db:
            res = warm_watchlist_caches(db, fetcher=lambda sym, mkt: warmed_pairs.append((sym, mkt)))
        assert res == {"tickers_requested": 2, "warmed": 2}
        assert sorted(warmed_pairs) == [("ANTP", "US"), ("NVDA", "US")]

        # Daily scheduled watchlist scan runs for User 1 (has saved watchlist), skips User 2 (empty),
        # and persists User 1's snapshot without leaking to User 2
        with TestSessionLocal() as db:
            daily_res = run_daily_watchlist_scans(db, signal_evaluator=fake_eval)
            assert daily_res == {"users_scanned": 1, "tickers_evaluated": 2}
            db_u1 = db.query(User).filter(User.UserID == u1_id).one()
            db_u2 = db.query(User).filter(User.UserID == u2_id).one()
            assert db_u1.LastWatchlistScanAt is not None
            assert "ANTP" in (db_u1.LastWatchlistScanJson or "")
            assert db_u2.LastWatchlistScanAt is None
    finally:
        broker_main.app.dependency_overrides.clear()


def test_manual_scan_nse_resolution_persistence_and_explicit_error_propagation(isolated_stage1_db, monkeypatch):
    _, TestSessionLocal = isolated_stage1_db
    from shared.database import get_db
    from shared.models import TradeLog, User
    from shared.security import create_access_token, hash_password
    import services.broker_service.main as broker_main
    import services.broker_service.scheduler as broker_scheduler

    with TestSessionLocal() as db:
        u = User(
            Username="dmart_trader",
            Email="dmart@t.local",
            PasswordHash=hash_password("Pass123!"),
            Role="user",
        )
        db.add(u)
        db.commit()
        db.refresh(u)
        uid = u.UserID

    tok = create_access_token(uid, "dmart_trader", "user")

    def override_get_db():
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    monkeypatch.setattr(broker_main, "init_db", lambda: None)
    monkeypatch.setattr(broker_main.settings, "ENABLE_AUTO_TRADE_SCHEDULER", False)
    broker_main.app.dependency_overrides[get_db] = override_get_db

    try:
        client = TestClient(broker_main.app)

        # 1. Default config for new user is OFF
        cfg0 = client.get("/broker/config", headers={"Authorization": f"Bearer {tok}"})
        assert cfg0.status_code == 200
        assert cfg0.json()["auto_trade_enabled"] is False
        assert cfg0.json()["auto_trade_mode"] == "PAPER"

        # 2. Manual scan with DMART.NS normalizes to DMART for display while resolving market_ticker DMART.NS,
        # and syncs Still Holding state into buy_candidates
        def eval_ok(payload):
            assert payload["market"] == "NSE"
            assert payload["tickers"] == ["DMART", "TCS"]
            return {
                "strategy_name": payload["strategy_name"],
                "items": [
                    {
                        "ticker": "DMART",
                        "data_found": True,
                        "close": 3845.5,
                        "limit_price": 3845.5,
                        "signal_date": "2026-12-11",
                        "buy_signal": True,
                        "sell_signal": False,
                        "entry_met": True,
                        "exit_met": False,
                        "is_fresh_entry": False,
                        "still_holding": True,
                        "entry_trigger_date": "2026-11-27",
                        "position_status": "BUY Ready (Holding since 2026-11-27)",
                        "signal_reason": "SMA(9) Crosses Above SMA(50) — Still Holding since 2026-11-27",
                        "reason": "BUY: SMA(9) Crosses Above SMA(50) — Still Holding since 2026-11-27",
                        "error": None,
                    },
                    {
                        "ticker": "TCS",
                        "data_found": True,
                        "close": 4120.0,
                        "limit_price": 4120.0,
                        "signal_date": "2026-12-11",
                        "buy_signal": True,
                        "sell_signal": False,
                        "entry_met": True,
                        "exit_met": False,
                        "is_fresh_entry": True,
                        "still_holding": False,
                        "entry_trigger_date": "2026-12-11",
                        "position_status": "BUY Ready (Fresh)",
                        "buy_reason": "Close > SMA(9)",
                        "signal_reason": "Close > SMA(9) (Triggered 2026-12-11)",
                        "reason": "SMA_9 signal=BUY",
                        "error": None,
                    },
                ],
            }

        monkeypatch.setattr(broker_scheduler, "_default_signal_evaluator", eval_ok)
        scan_ok = client.post(
            "/broker/scan-now",
            headers={"Authorization": f"Bearer {tok}"},
            json={"tickers": ["DMART.NS", "TCS"], "market": "NSE", "auto_execute": False},
        )
        assert scan_ok.status_code == 200
        body_ok = scan_ok.json()
        assert body_ok["auto_executed"] is False
        assert body_ok["watchlist"] == ["DMART", "TCS"]
        assert body_ok["errors"] == []
        dmart_row = next(r for r in body_ok["evaluated"] if r["ticker"] == "DMART")
        assert dmart_row["market_ticker"] == "DMART.NS"
        assert dmart_row["signal_date"] == "2026-12-11"
        assert dmart_row["close"] == 3845.5
        assert dmart_row["entry_met"] is True
        assert dmart_row["still_holding"] is True
        assert dmart_row["entry_trigger_date"] == "2026-11-27"
        assert dmart_row["exit_met"] is False
        assert dmart_row["preview_status"] == "BUY AMO Ready (Holding since 2026-11-27)"
        assert dmart_row["error"] is None

        tcs_row = next(r for r in body_ok["evaluated"] if r["ticker"] == "TCS")
        assert tcs_row["entry_met"] is True
        assert tcs_row["preview_status"] == "BUY AMO Ready"
        assert [c["ticker"] for c in body_ok["buy_candidates"]] == ["DMART", "TCS"]

        # Tier 1 manual scan NEVER writes orders to TradeLog
        with TestSessionLocal() as db:
            assert db.query(TradeLog).filter(TradeLog.UserID == uid).count() == 0

        # Persisted scan snapshot is returned on /broker/config for instant hydration
        cfg1 = client.get("/broker/config", headers={"Authorization": f"Bearer {tok}"})
        assert cfg1.status_code == 200
        assert cfg1.json()["last_watchlist_scan"] is not None
        assert len(cfg1.json()["last_watchlist_scan"]["evaluated"]) == 2

        # 3. Evaluator failure on manual scan (auto_execute=False) is NEVER silently swallowed,
        # and does NOT pollute executions with skipped failure noise
        def eval_boom(payload):
            raise RuntimeError("engine timeout for DMART.NS")

        monkeypatch.setattr(broker_scheduler, "_default_signal_evaluator", eval_boom)
        scan_err = client.post(
            "/broker/scan-now",
            headers={"Authorization": f"Bearer {tok}"},
            json={"tickers": ["DMART"], "market": "NSE", "auto_execute": False},
        )
        assert scan_err.status_code == 200
        body_err = scan_err.json()
        assert body_err["auto_executed"] is False
        assert body_err["executions"] == []
        assert len(body_err["evaluated"]) == 1
        assert body_err["evaluated"][0]["ticker"] == "DMART"
        assert body_err["evaluated"][0]["data_found"] is False
        assert body_err["evaluated"][0]["preview_status"] == "Data Lookup Failed"
        assert "engine timeout for DMART.NS" in body_err["evaluated"][0]["error"]
        assert len(body_err["errors"]) == 1

        # 4. Evaluator failure when auto_execute=True includes real ticker in execution log
        scan_exec_err = client.post(
            "/broker/scan-now",
            headers={"Authorization": f"Bearer {tok}"},
            json={"tickers": ["DMART"], "market": "NSE", "auto_execute": True},
        )
        assert scan_exec_err.status_code == 200
        exec_body = scan_exec_err.json()
        assert exec_body["auto_executed"] is True
        assert len(exec_body["executions"]) == 1
        assert exec_body["executions"][0]["ticker"] == "DMART"
        assert exec_body["executions"][0]["executed"] is False
    finally:
        broker_main.app.dependency_overrides.clear()

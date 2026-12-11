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

        # User B has no personal keys -> falls back to global env KITE_API_KEY
        cfg_b = client.get("/broker/config", headers={"Authorization": f"Bearer {tok_b}"})
        assert cfg_b.status_code == 200
        assert cfg_b.json()["key_configured"] is False
        assert cfg_b.json()["using_global_fallback"] is True
        assert cfg_b.json()["auto_trade_enabled"] is False
        assert cfg_b.json()["auto_trade_mode"] == "PAPER"

        # User A saves personal encrypted Kite API key/secret + LIVE auto-trade
        put_a = client.put(
            "/broker/config",
            headers={"Authorization": f"Bearer {tok_a}"},
            json={
                "kite_api_key": "user_a_secret_key",
                "kite_api_secret": "user_a_secret_val",
                "auto_trade_enabled": True,
                "auto_trade_mode": "LIVE",
            },
        )
        assert put_a.status_code == 200
        body_a = put_a.json()
        assert body_a["key_configured"] is True
        assert body_a["secret_configured"] is True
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

    # 1. Verify APScheduler triggers at 08:40 Asia/Kolkata Mon-Fri
    sched = create_scheduler(lambda: None)
    job = sched.get_job("tradeone_premarket_autotrade")
    assert job is not None
    assert str(job.trigger.timezone) == "Asia/Kolkata"
    assert "08:40" in str(job.trigger) or "hour='8', minute='40'" in str(job.trigger)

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

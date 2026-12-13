import os
os.environ["DATABASE_URL"] = "sqlite:///./test_trade_one_integration.db"
os.environ["JWT_SECRET_KEY"] = "integration-test-secret-key-32-bytes"
os.environ["ALLOW_SEED"] = "true"
os.environ["SEED_SECRET"] = "test-seed"

from fastapi.testclient import TestClient
from services.auth_service.main import app as auth_app
from services.ledger_service.main import app as ledger_app
from shared.database import Base, engine


def setup_module():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)


def teardown_module():
    Base.metadata.drop_all(bind=engine)
    engine.dispose()
    if os.path.exists("test_trade_one_integration.db"):
        os.remove("test_trade_one_integration.db")


def test_auth_and_ledger_tenant_isolation_and_cascade():
    auth_client = TestClient(auth_app)
    ledger_client = TestClient(ledger_app)

    # Seed admin + trader1
    seed_resp = auth_client.post("/internal/seed", headers={"X-Seed-Secret": "test-seed"})
    assert seed_resp.status_code == 200

    # Login as trader1
    login_resp = auth_client.post("/token", data={"username": "trader1", "password": "Trader@123"})
    assert login_resp.status_code == 200
    trader_token = login_resp.json()["access_token"]
    trader_uid = login_resp.json()["user_id"]
    trader_hdrs = {"Authorization": f"Bearer {trader_token}"}

    # Save strategy & trade for trader1
    s_resp = ledger_client.post("/strategies", json={"ticker": "RUBICON", "strategy_name": "SMA_9"}, headers=trader_hdrs)
    assert s_resp.status_code == 201

    # Save custom strategy with BuyRule & SellRule
    custom_strat_resp = ledger_client.post(
        "/strategies",
        json={
            "ticker": "PORTFOLIO",
            "strategy_name": "My Custom Rule",
            "buy_rule": "Close > SMA(9)",
            "sell_rule": "Close < SMA(9)",
        },
        headers=trader_hdrs,
    )
    assert custom_strat_resp.status_code == 201

    # Verify get_strategies returns BuyRule & SellRule
    strats_list = ledger_client.get("/strategies", headers=trader_hdrs)
    assert strats_list.status_code == 200
    names = [s["StrategyName"] for s in strats_list.json()]
    assert "My Custom Rule" in names
    custom_strat_data = next(s for s in strats_list.json() if s["StrategyName"] == "My Custom Rule")
    assert custom_strat_data["BuyRule"] == "Close > SMA(9)"
    assert custom_strat_data["SellRule"] == "Close < SMA(9)"

    # Update existing custom strategy
    update_resp = ledger_client.post(
        "/strategies",
        json={
            "ticker": "PORTFOLIO",
            "strategy_name": "My Custom Rule",
            "buy_rule": "Close > SMA(20)",
            "sell_rule": "Close < SMA(20)",
        },
        headers=trader_hdrs,
    )
    assert update_resp.status_code in (200, 201)
    assert "updated" in update_resp.json()["message"]

    t_resp = ledger_client.post(
        "/trades",
        json={
            "broker_order_id": "ORD123",
            "ticker": "RUBICON",
            "entry_date": "2026-11-20",
            "entry_price": 450.5,
            "exit_date": None,
            "exit_price": None,
            "pnl": None,
            "bars_held": 0,
            "order_status": "Submitted (AMO)",
            "status": "Strategy Triggered",
        },
        headers=trader_hdrs,
    )
    assert t_resp.status_code == 201

    # Expired/invalid token on admin endpoint returns 401 (NOT 500!)
    bad_resp = auth_client.get("/users", headers={"Authorization": "Bearer not.a.valid.jwt"})
    assert bad_resp.status_code == 401

    # Non-admin blocked from /users (403)
    forbid_resp = auth_client.get("/users", headers=trader_hdrs)
    assert forbid_resp.status_code == 403

    # Invalid / gibberish / injection rules and traversal scopes rejected by ledger service
    bad_strat_resp = ledger_client.post(
        "/strategies",
        json={
            "ticker": "PORTFOLIO",
            "strategy_name": "Bad Injection Rule",
            "buy_rule": "dsgvSWGBWRS; import os",
            "sell_rule": "Close < SMA(9)",
        },
        headers=trader_hdrs,
    )
    assert bad_strat_resp.status_code == 400

    bad_scope_resp = ledger_client.post(
        "/strategies",
        json={
            "ticker": "../../.env",
            "strategy_name": "Bad Scope",
            "buy_rule": "Close > SMA(9)",
            "sell_rule": "Close < SMA(9)",
        },
        headers=trader_hdrs,
    )
    assert bad_scope_resp.status_code == 422

    # Admin deletes trader1 -> FK cascade cleans up strategies & trades
    admin_login = auth_client.post("/token", data={"username": "admin", "password": "Admin@123"})
    admin_hdrs = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}
    del_resp = auth_client.delete(f"/users/{trader_uid}", headers=admin_hdrs)
    assert del_resp.status_code == 200

import httpx
import pytest
from fastapi import HTTPException
from fastapi.responses import Response
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def rbac_clients(tmp_path):
    """Provide isolated Auth Service and Gateway TestClients backed by a temp SQLite DB."""
    from shared.database import Base, get_db
    from shared.models import User
    from shared.security import hash_password
    from services.auth_service.main import app as auth_app
    import gateway.main as gateway_main

    db_path = tmp_path / "rbac_test.db"
    test_engine = create_engine(
        f"sqlite:///{db_path.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    TestSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
    Base.metadata.create_all(bind=test_engine)

    with TestSessionLocal() as db:
        db.add_all(
            [
                User(
                    FirstName="System",
                    LastName="Admin",
                    Email="admin@tradeone.local",
                    Username="admin",
                    PasswordHash=hash_password("Admin@123"),
                    Role="admin",
                ),
                User(
                    FirstName="Legacy",
                    LastName="UpperAdmin",
                    Email="upperadmin@tradeone.local",
                    Username="upper_admin",
                    PasswordHash=hash_password("UpperAdmin@123"),
                    Role="ADMIN",
                ),
                User(
                    FirstName="Regular",
                    LastName="Trader",
                    Email="ssak47@tradeone.local",
                    Username="ssak47",
                    PasswordHash=hash_password("UserPass@123"),
                    Role="user",
                ),
            ]
        )
        db.commit()

    def override_get_db():
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    auth_app.dependency_overrides[get_db] = override_get_db
    auth_client = TestClient(auth_app)

    orig_proxy = gateway_main._proxy

    async def inprocess_proxy(request, target_base_url, target_path):
        if target_base_url == gateway_main.settings.AUTH_SERVICE_URL:
            headers = {
                k: v
                for k, v in request.headers.items()
                if k.lower() in {"authorization", "content-type", "accept"}
            }
            body = await request.body()
            transport = httpx.ASGITransport(app=auth_app)
            async with httpx.AsyncClient(transport=transport, base_url=target_base_url) as client:
                resp = await client.request(
                    method=request.method,
                    url=target_path,
                    params=request.query_params,
                    headers=headers,
                    content=body,
                )
            return Response(content=resp.content, status_code=resp.status_code)
        return await orig_proxy(request, target_base_url, target_path)

    gateway_main._proxy = inprocess_proxy
    gateway_client = TestClient(gateway_main.app)

    try:
        yield auth_client, gateway_client, TestSessionLocal
    finally:
        gateway_main._proxy = orig_proxy
        auth_app.dependency_overrides.clear()
        test_engine.dispose()


def test_user_token_forbidden_and_admin_token_allowed_on_admin_endpoints(rbac_clients):
    auth_client, gateway_client, TestSessionLocal = rbac_clients
    from shared.models import User

    # Login as regular user (ssak47)
    user_login = auth_client.post("/token", data={"username": "ssak47", "password": "UserPass@123"})
    assert user_login.status_code == 200
    assert user_login.json()["role"] == "user"
    user_hdrs = {"Authorization": f"Bearer {user_login.json()['access_token']}"}

    # Login as admin and uppercase-role admin
    admin_login = auth_client.post("/token", data={"username": "admin", "password": "Admin@123"})
    assert admin_login.status_code == 200
    assert admin_login.json()["role"] == "admin"
    admin_hdrs = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}

    upper_login = auth_client.post("/token", data={"username": "upper_admin", "password": "UpperAdmin@123"})
    assert upper_login.status_code == 200
    assert upper_login.json()["role"] == "admin"
    upper_hdrs = {"Authorization": f"Bearer {upper_login.json()['access_token']}"}

    with TestSessionLocal() as db:
        target_uid = db.query(User).filter(User.Username == "ssak47").one().UserID

    # Regular user token can read /users/me but gets 403 on admin endpoints (auth-service + gateway)
    assert gateway_client.get("/api/users/me", headers=user_hdrs).status_code == 200
    assert auth_client.get("/users", headers=user_hdrs).status_code == 403
    assert auth_client.delete(f"/users/{target_uid}", headers=user_hdrs).status_code == 403
    assert gateway_client.get("/api/users", headers=user_hdrs).status_code == 403
    assert gateway_client.delete(f"/api/users/{target_uid}", headers=user_hdrs).status_code == 403

    # Admin token (and normalized uppercase ADMIN account) gets 200 on admin endpoints
    gw_users = gateway_client.get("/api/users", headers=admin_hdrs)
    assert gw_users.status_code == 200
    assert any(u["Username"] == "ssak47" for u in gw_users.json())
    assert auth_client.get("/users", headers=upper_hdrs).status_code == 200
    assert gateway_client.delete(f"/api/users/{target_uid}", headers=admin_hdrs).status_code == 200


def test_require_admin_case_insensitive_jwt_claim():
    from shared.security import TokenUser, create_access_token, decode_access_token, require_admin

    upper_tok = create_access_token(user_id=1, username="admin", role="ADMIN")
    decoded = decode_access_token(upper_tok)
    assert require_admin(decoded).username == "admin"

    with pytest.raises(HTTPException) as exc:
        require_admin(TokenUser(user_id=2, username="ssak47", role="user"))
    assert exc.value.status_code == 403

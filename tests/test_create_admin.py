import os
import subprocess
import sys

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def isolated_admin_cli(tmp_path, monkeypatch):
    """Provide create_admin wired to an isolated temporary SQLite database."""
    db_path = tmp_path / "test_admin_bootstrap.db"
    test_engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False},
    )
    TestSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

    from shared.database import Base
    import shared.models  # noqa: F401
    from services.auth_service import create_admin

    Base.metadata.create_all(bind=test_engine)
    monkeypatch.setattr(
        create_admin,
        "init_db",
        lambda: Base.metadata.create_all(bind=test_engine),
    )
    monkeypatch.setattr(create_admin, "SessionLocal", TestSessionLocal)

    for var in (
        "BOOTSTRAP_ADMIN_USERNAME",
        "BOOTSTRAP_ADMIN_EMAIL",
        "BOOTSTRAP_ADMIN_PASSWORD",
    ):
        monkeypatch.delenv(var, raising=False)

    try:
        yield create_admin, TestSessionLocal
    finally:
        test_engine.dispose()


def test_create_admin_creates_bcrypt_user_and_is_idempotent(isolated_admin_cli, capsys):
    create_admin, TestSessionLocal = isolated_admin_cli
    from shared.models import User
    from shared.security import verify_password

    secret = "Bootstrap!Pass2026"

    # (a) First run creates the admin user with a valid bcrypt hash
    exit_code_1 = create_admin.main(
        [
            "--username",
            "admin",
            "--email",
            "Admin@TradeOne.local",
            "--password",
            secret,
        ]
    )
    out_1 = capsys.readouterr()
    assert exit_code_1 == 0
    assert "Created admin user 'admin'" in out_1.out
    assert secret not in out_1.out
    assert secret not in out_1.err

    with TestSessionLocal() as db:
        users = db.query(User).filter(User.Username == "admin").all()
        assert len(users) == 1
        created = users[0]
        assert created.Role == "admin"
        assert created.Email == "admin@tradeone.local"
        assert created.PasswordHash.startswith("$2")
        assert verify_password(secret, created.PasswordHash) is True
        first_uid = created.UserID
        first_hash = created.PasswordHash

    # (b) Second run is idempotent: no duplicate, password unchanged without --reset-password
    exit_code_2 = create_admin.main(
        [
            "--username",
            "admin",
            "--password",
            "IgnoredDifferentPass!",
        ]
    )
    out_2 = capsys.readouterr()
    assert exit_code_2 == 0
    assert "already exists" in out_2.out
    assert "IgnoredDifferentPass!" not in out_2.out

    with TestSessionLocal() as db:
        users = db.query(User).filter(User.Username == "admin").all()
        assert len(users) == 1
        assert users[0].UserID == first_uid
        assert users[0].Role == "admin"
        assert users[0].PasswordHash == first_hash


def test_create_admin_promotes_existing_user_and_resets_password_on_flag(isolated_admin_cli):
    create_admin, TestSessionLocal = isolated_admin_cli
    from shared.models import User
    from shared.security import hash_password, verify_password

    with TestSessionLocal() as db:
        db.add(
            User(
                Username="ops_user",
                Email="ops@tradeone.local",
                PasswordHash=hash_password("OldPass!123"),
                Role="user",
            )
        )
        db.commit()

    # Without --reset-password: promotes role to admin, leaves password intact
    assert create_admin.main(["--username", "ops_user"]) == 0
    with TestSessionLocal() as db:
        user = db.query(User).filter(User.Username == "ops_user").one()
        assert user.Role == "admin"
        assert verify_password("OldPass!123", user.PasswordHash) is True

    # With --reset-password: updates password hash
    assert (
        create_admin.main(
            [
                "--username",
                "ops_user",
                "--password",
                "NewPass!456",
                "--reset-password",
            ]
        )
        == 0
    )
    with TestSessionLocal() as db:
        users = db.query(User).filter(User.Username == "ops_user").all()
        assert len(users) == 1
        assert users[0].Role == "admin"
        assert verify_password("NewPass!456", users[0].PasswordHash) is True
        assert verify_password("OldPass!123", users[0].PasswordHash) is False


def test_create_admin_env_fallback_and_interactive_prompt(isolated_admin_cli, monkeypatch, capsys):
    create_admin, TestSessionLocal = isolated_admin_cli
    from shared.models import User
    from shared.security import verify_password

    # Env var fallback (non-interactive)
    monkeypatch.setattr(create_admin, "_is_interactive", lambda: False)
    monkeypatch.setenv("BOOTSTRAP_ADMIN_USERNAME", "envadmin")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "envadmin@tradeone.local")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", "EnvSecret!99")

    assert create_admin.main([]) == 0
    out = capsys.readouterr()
    assert "EnvSecret!99" not in out.out

    with TestSessionLocal() as db:
        user = db.query(User).filter(User.Username == "envadmin").one()
        assert user.Role == "admin"
        assert user.Email == "envadmin@tradeone.local"
        assert verify_password("EnvSecret!99", user.PasswordHash) is True

    # Interactive prompt fallback when env vars and CLI args are absent
    for var in (
        "BOOTSTRAP_ADMIN_USERNAME",
        "BOOTSTRAP_ADMIN_EMAIL",
        "BOOTSTRAP_ADMIN_PASSWORD",
    ):
        monkeypatch.delenv(var, raising=False)

    prompts = iter(["ttyadmin", "ttyadmin@tradeone.local"])
    monkeypatch.setattr(create_admin, "_is_interactive", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(prompts))
    monkeypatch.setattr(create_admin.getpass, "getpass", lambda _prompt="": "TtySecret!88")

    assert create_admin.main([]) == 0
    out_tty = capsys.readouterr()
    assert "TtySecret!88" not in out_tty.out

    with TestSessionLocal() as db:
        user = db.query(User).filter(User.Username == "ttyadmin").one()
        assert user.Role == "admin"
        assert user.Email == "ttyadmin@tradeone.local"
        assert verify_password("TtySecret!88", user.PasswordHash) is True


def test_create_admin_non_interactive_missing_credentials_fails(isolated_admin_cli, monkeypatch, capsys):
    create_admin, _ = isolated_admin_cli
    monkeypatch.setattr(create_admin, "_is_interactive", lambda: False)

    assert create_admin.main([]) == 1
    assert "Missing admin username" in capsys.readouterr().err

    assert create_admin.main(["--username", "newadmin"]) == 1
    assert "Missing admin password" in capsys.readouterr().err


def test_create_admin_module_entrypoint_cli(tmp_path):
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    db_file = tmp_path / "cli_module.db"
    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite:///{db_file.as_posix()}"
    env["SQLSERVER_ODBC_STR"] = ""
    env.pop("BOOTSTRAP_ADMIN_USERNAME", None)
    env.pop("BOOTSTRAP_ADMIN_EMAIL", None)
    env.pop("BOOTSTRAP_ADMIN_PASSWORD", None)

    cmd = [
        sys.executable,
        "-m",
        "services.auth_service.create_admin",
        "--username",
        "cliadmin",
        "--password",
        "CliSecret!77",
    ]
    first = subprocess.run(cmd, cwd=repo_root, env=env, capture_output=True, text=True, check=False)
    assert first.returncode == 0, first.stderr
    assert "Created admin user 'cliadmin'" in first.stdout
    assert "CliSecret!77" not in first.stdout

    second = subprocess.run(cmd, cwd=repo_root, env=env, capture_output=True, text=True, check=False)
    assert second.returncode == 0, second.stderr
    assert "already exists" in second.stdout

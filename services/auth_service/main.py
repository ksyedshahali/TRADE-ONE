import os
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from shared.config import get_settings
from shared.database import SessionLocal, check_db_connection, get_db, init_db
from shared.models import User
from shared.observability import attach_observability, setup_logging
from shared.security import (
    TokenUser,
    create_access_token,
    get_current_user,
    hash_password,
    require_admin,
    verify_password,
)
from services.auth_service.create_admin import bootstrap_admin
from services.auth_service.schemas import UserCreate

logger = setup_logging("auth-service")
settings = get_settings()


def _auto_bootstrap_admin() -> None:
    """Idempotently create an initial admin user from BOOTSTRAP_ADMIN_* env vars."""
    username = (os.getenv("BOOTSTRAP_ADMIN_USERNAME") or "").strip()
    password = os.getenv("BOOTSTRAP_ADMIN_PASSWORD") or ""
    email = (os.getenv("BOOTSTRAP_ADMIN_EMAIL") or "").strip().lower() or None
    if not username or not password:
        return

    override = app.dependency_overrides.get(get_db)
    gen = override() if override is not None else None
    db = next(gen) if gen is not None else SessionLocal()
    try:
        existing = db.query(User).filter(User.Username == username).first()
        if existing is not None:
            logger.info(f"Admin bootstrap skipped: user={existing.Username} already exists")
            return
        result = bootstrap_admin(
            db=db,
            username=username,
            password=password,
            email=email,
            reset_password=False,
        )
        logger.info(f"Admin bootstrap {result.action}: user={result.username} uid={result.user_id}")
    except ValueError as exc:
        db.rollback()
        logger.warning(f"Admin bootstrap skipped: {exc}")
    finally:
        if gen is not None:
            try:
                next(gen)
            except StopIteration:
                pass
        else:
            db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    _auto_bootstrap_admin()
    logger.info("Auth & User Service started")
    yield


app = FastAPI(title="Trade One - Auth & User Service", version="2.0.0", lifespan=lifespan)
attach_observability(app, "auth-service", readiness_check=check_db_connection)


@app.post("/token")
def login(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.Username == form_data.username).first()
    if not user or not verify_password(form_data.password, user.PasswordHash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect username or password")

    role = (user.Role or "user").strip().lower()
    token = create_access_token(user_id=user.UserID, username=user.Username, role=role)
    logger.info(f"Issued JWT for user={user.Username} role={role}")
    return {"access_token": token, "token_type": "bearer", "role": role, "user_id": user.UserID}


@app.post("/register", status_code=status.HTTP_201_CREATED)
def register(user_data: UserCreate, db: Session = Depends(get_db)):
    if db.query(User).filter(User.Username == user_data.username).first():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Username already registered")
    if db.query(User).filter(User.Email == user_data.email).first():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email already registered")

    new_user = User(
        FirstName=user_data.first_name.strip(),
        LastName=user_data.last_name.strip(),
        DOB=user_data.dob,
        Email=user_data.email.strip().lower(),
        Username=user_data.username.strip(),
        PasswordHash=hash_password(user_data.password),
        Role="user",
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    logger.info(f"Registered new user={new_user.Username} uid={new_user.UserID}")
    return {"message": "User created successfully", "user_id": new_user.UserID}


@app.get("/users/me")
def get_user_me(current_user: TokenUser = Depends(get_current_user), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.UserID == current_user.user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return {
        "UserID": user.UserID,
        "Username": user.Username,
        "FirstName": user.FirstName,
        "LastName": user.LastName,
        "Email": user.Email,
        "DOB": user.DOB,
        "Role": (user.Role or "user").strip().lower(),
        "KiteConnected": bool(user.KiteAccessTokenEncrypted),
    }


@app.get("/users")
def list_users(admin_user: TokenUser = Depends(require_admin), db: Session = Depends(get_db)):
    users = db.query(User).order_by(User.UserID.asc()).all()
    return [
        {
            "UserID": u.UserID,
            "Username": u.Username,
            "Email": u.Email,
            "Role": u.Role,
            "KiteConnected": bool(u.KiteAccessTokenEncrypted),
        }
        for u in users
    ]


@app.delete("/users/{user_id}")
def delete_user(user_id: int, admin_user: TokenUser = Depends(require_admin), db: Session = Depends(get_db)):
    if user_id == admin_user.user_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot delete your own admin account")

    user_to_delete = db.query(User).filter(User.UserID == user_id).first()
    if not user_to_delete:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    db.delete(user_to_delete)
    db.commit()
    logger.info(f"Admin {admin_user.username} deleted user_id={user_id} (cascaded strategies & trades)")
    return {"message": f"User {user_id} deleted"}


@app.post("/internal/seed")
def seed_database(
    x_seed_secret: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    if not settings.ALLOW_SEED:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Seeding is disabled")
    if settings.SEED_SECRET and x_seed_secret != settings.SEED_SECRET:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid seed secret")

    if db.query(User).first():
        return {"message": "Database already seeded."}

    admin = User(
        FirstName="System",
        LastName="Admin",
        Email="admin@tradeone.local",
        Username="admin",
        PasswordHash=hash_password("Admin@123"),
        Role="admin",
    )
    trader = User(
        FirstName="Demo",
        LastName="Trader",
        Email="trader1@tradeone.local",
        Username="trader1",
        PasswordHash=hash_password("Trader@123"),
        Role="user",
    )
    db.add_all([admin, trader])
    db.commit()
    logger.info("Seeded default admin and trader1 accounts")
    return {"message": "Admin (admin/Admin@123) and Trader (trader1/Trader@123) accounts created."}

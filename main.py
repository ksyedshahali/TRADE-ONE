# main.py

import os
from dotenv import load_dotenv

load_dotenv(override=True)

from fastapi import FastAPI, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from database import engine, Base, get_db
from models import User
from auth import hash_password

from routers import auth, users, strategies, broker

# Ensure tables are created
Base.metadata.create_all(bind=engine)

for col_query in [
    "ALTER TABLE Users ADD FirstName VARCHAR(50)",
    "ALTER TABLE Users ADD LastName VARCHAR(50)",
    "ALTER TABLE Users ADD DOB VARCHAR(20)",
    "ALTER TABLE Users ADD Email VARCHAR(100)",
    "ALTER TABLE Users ADD KiteAccessToken VARCHAR(255)"
]:
    try:
        with engine.begin() as conn:
            conn.execute(text(col_query))
    except Exception:
        pass

app = FastAPI()

app.include_router(auth.router)
app.include_router(users.router)
app.include_router(strategies.router)
app.include_router(broker.router)

@app.post("/seed")
def seed_database(db: Session = Depends(get_db)):
    if db.query(User).first():
        return {"message": "Database already seeded."}
    
    admin = User(Username="admin", PasswordHash=hash_password("Admin@123"), Role="admin")
    trader = User(Username="trader1", PasswordHash=hash_password("Trader@123"), Role="user")
    db.add_all([admin, trader])
    db.commit()
    return {"message": "Admin and User accounts created in SQL Server."}
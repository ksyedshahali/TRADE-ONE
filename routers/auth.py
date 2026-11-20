from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session
from datetime import datetime, timedelta, timezone
from jose import jwt

from database import get_db
from models import User
from schemas import UserCreate
from auth import verify_password, hash_password, SECRET_KEY, ALGORITHM

router = APIRouter(tags=["Auth"])

@router.post("/token")
def login(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.Username == form_data.username).first()
    if not user or not verify_password(form_data.password, user.PasswordHash):
        raise HTTPException(status_code=401, detail="Incorrect credentials")
    
    expire = datetime.now(timezone.utc) + timedelta(minutes=60)
    token = jwt.encode({"sub": user.Username, "role": user.Role, "exp": expire}, SECRET_KEY, algorithm=ALGORITHM)
    return {"access_token": token, "token_type": "bearer", "role": user.Role}

@router.post("/register")
def register(user_data: UserCreate, db: Session = Depends(get_db)):
    if db.query(User).filter(User.Username == user_data.username).first():
        raise HTTPException(status_code=400, detail="Username already registered")
    
    new_user = User(
        FirstName=user_data.first_name,
        LastName=user_data.last_name,
        DOB=user_data.dob,
        Email=user_data.email,
        Username=user_data.username,
        PasswordHash=hash_password(user_data.password),
        Role="user"
    )
    db.add(new_user)
    db.commit()
    return {"message": "User created successfully"}

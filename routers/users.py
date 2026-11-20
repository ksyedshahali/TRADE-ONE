from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from jose import jwt, JWTError

from database import get_db
from models import User
from auth import oauth2_scheme, SECRET_KEY, ALGORITHM

router = APIRouter(tags=["Users"])

@router.get("/users")
def get_users(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)):
    payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    if payload.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    users = db.query(User.UserID, User.Username, User.Role).all()
    return [{"UserID": u.UserID, "Username": u.Username, "Role": u.Role} for u in users]

@router.delete("/users/{user_id}")
def delete_user(user_id: int, token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)):
    payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    if payload.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    
    user_to_delete = db.query(User).filter(User.UserID == user_id).first()
    if not user_to_delete:
        raise HTTPException(status_code=404, detail="User not found")
        
    db.delete(user_to_delete)
    db.commit()
    return {"message": f"User {user_id} deleted"}

@router.get("/users/me")
def get_user_me(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)):
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username = payload.get("sub")
        if not username:
            raise HTTPException(status_code=401, detail="Invalid token")
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
        
    user = db.query(User).filter(User.Username == username).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
        
    return {
        "UserID": user.UserID,
        "Username": user.Username,
        "FirstName": user.FirstName,
        "LastName": user.LastName,
        "Email": user.Email,
        "DOB": user.DOB,
        "Role": user.Role,
        "KiteConnected": bool(user.KiteAccessToken)
    }

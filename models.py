from sqlalchemy import Column, Integer, String, Float
from database import Base

class User(Base):
    __tablename__ = "Users"
    UserID = Column(Integer, primary_key=True, autoincrement=True)
    FirstName = Column(String(50), nullable=True)
    LastName = Column(String(50), nullable=True)
    DOB = Column(String(20), nullable=True)
    Email = Column(String(100), nullable=True)
    Username = Column(String(50), unique=True, nullable=False)
    PasswordHash = Column(String(255), nullable=False)
    Role = Column(String(20), default="user", nullable=False)
    KiteAccessToken = Column(String(255), nullable=True)

class UserStrategy(Base):
    __tablename__ = "UserStrategies"
    StrategyID = Column(Integer, primary_key=True, autoincrement=True)
    Username = Column(String(50), nullable=False)
    Ticker = Column(String(50), nullable=False)
    StrategyName = Column(String(50), nullable=False)

class TradeLog(Base):
    __tablename__ = "TradeLogs"
    TradeID = Column(Integer, primary_key=True, autoincrement=True)
    Username = Column(String(50), nullable=False)
    Ticker = Column(String(50), nullable=False)
    EntryDate = Column(String(20), nullable=True)
    EntryPrice = Column(Float, nullable=True)
    ExitDate = Column(String(20), nullable=True)
    ExitPrice = Column(String(20), nullable=True)
    PnL = Column(String(20), nullable=True)
    BarsHeld = Column(Integer, default=0)
    OrderStatus = Column(String(50), nullable=True)
    Status = Column(String(50), nullable=True)

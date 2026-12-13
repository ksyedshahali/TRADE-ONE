from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, Integer, String, Float, DateTime, ForeignKey, Index, Text
from sqlalchemy.orm import relationship
from shared.database import Base


def _utcnow():
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "Users"

    UserID = Column(Integer, primary_key=True, autoincrement=True)
    FirstName = Column(String(50), nullable=True)
    LastName = Column(String(50), nullable=True)
    DOB = Column(String(20), nullable=True)
    Email = Column(String(100), unique=True, index=True, nullable=True)
    Username = Column(String(50), unique=True, index=True, nullable=False)
    PasswordHash = Column(String(255), nullable=False)
    Role = Column(String(20), default="user", nullable=False)
    # Encrypted at rest using Fernet (never plaintext)
    KiteAccessTokenEncrypted = Column(String(512), nullable=True)
    KiteApiKeyEncrypted = Column(String(512), nullable=True)
    KiteApiSecretEncrypted = Column(String(512), nullable=True)
    AutoTradeEnabled = Column(Boolean, default=False, nullable=True)
    AutoTradeMode = Column(String(20), default="PAPER", nullable=True)
    AutoTradeWatchlist = Column(Text, nullable=True)
    AutoTradeStrategyID = Column(Integer, nullable=True)
    AutoTradeMarket = Column(String(20), default="NSE", nullable=True)
    LastWatchlistScanAt = Column(String(40), nullable=True)
    LastWatchlistScanJson = Column(Text, nullable=True)
    CreatedAt = Column(DateTime, default=_utcnow, nullable=False)

    strategies = relationship(
        "UserStrategy",
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    trades = relationship(
        "TradeLog",
        back_populates="user",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class UserStrategy(Base):
    __tablename__ = "UserStrategies"

    StrategyID = Column(Integer, primary_key=True, autoincrement=True)
    UserID = Column(Integer, ForeignKey("Users.UserID", ondelete="CASCADE"), nullable=False, index=True)
    Ticker = Column(String(50), nullable=False, default="PORTFOLIO")
    StrategyName = Column(String(120), nullable=False)
    BuyRule = Column(Text, nullable=True)
    SellRule = Column(Text, nullable=True)
    CreatedAt = Column(DateTime, default=_utcnow, nullable=False)

    user = relationship("User", back_populates="strategies")

    __table_args__ = (
        Index("ix_user_strategies_user_ticker", "UserID", "Ticker"),
    )


class TradeLog(Base):
    __tablename__ = "TradeLogs"

    TradeID = Column(Integer, primary_key=True, autoincrement=True)
    UserID = Column(Integer, ForeignKey("Users.UserID", ondelete="CASCADE"), nullable=False, index=True)
    BrokerOrderID = Column(String(100), nullable=True, index=True)
    Ticker = Column(String(50), nullable=False)
    EntryDate = Column(String(20), nullable=True)
    EntryPrice = Column(Float, nullable=True)
    ExitDate = Column(String(20), nullable=True)
    ExitPrice = Column(Float, nullable=True)
    PnL = Column(Float, nullable=True)
    BarsHeld = Column(Integer, default=0, nullable=False)
    OrderStatus = Column(String(50), nullable=True)
    Status = Column(String(50), nullable=True)
    CreatedAt = Column(DateTime, default=_utcnow, nullable=False)

    user = relationship("User", back_populates="trades")

    __table_args__ = (
        Index("ix_trade_logs_user_created", "UserID", "CreatedAt"),
    )

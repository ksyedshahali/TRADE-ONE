import os
import urllib.parse
from functools import lru_cache
from dotenv import load_dotenv

load_dotenv(override=False)


class Settings:
    # Application
    APP_ENV: str = os.getenv("APP_ENV", "development")
    LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO")
    ENABLE_METRICS: bool = os.getenv("ENABLE_METRICS", "true").lower() == "true"

    # Security
    JWT_SECRET_KEY: str = os.getenv("JWT_SECRET_KEY", "dev-only-insecure-change-me-in-env-32bytes")
    JWT_ALGORITHM: str = os.getenv("JWT_ALGORITHM", "HS256")
    JWT_EXPIRE_MINUTES: int = int(os.getenv("JWT_EXPIRE_MINUTES", "60"))
    TOKEN_ENCRYPTION_KEY: str = os.getenv("TOKEN_ENCRYPTION_KEY", "")

    # Seed Guard
    ALLOW_SEED: bool = os.getenv("ALLOW_SEED", "false").lower() == "true"
    SEED_SECRET: str = os.getenv("SEED_SECRET", "")

    # Admin Auto-Bootstrap (idempotent auth_service startup)
    BOOTSTRAP_ADMIN_USERNAME: str = os.getenv("BOOTSTRAP_ADMIN_USERNAME", "").strip()
    BOOTSTRAP_ADMIN_EMAIL: str = os.getenv("BOOTSTRAP_ADMIN_EMAIL", "").strip().lower()
    BOOTSTRAP_ADMIN_PASSWORD: str = os.getenv("BOOTSTRAP_ADMIN_PASSWORD", "")

    # Database
    SQLSERVER_ODBC_STR: str = os.getenv("SQLSERVER_ODBC_STR", "")
    RAW_DATABASE_URL: str = os.getenv("DATABASE_URL", "")

    # Redis Cache
    REDIS_URL: str = os.getenv("REDIS_URL", "")
    MARKET_CACHE_TTL_SECONDS: int = int(os.getenv("MARKET_CACHE_TTL_SECONDS", "3600"))

    # Service Endpoints
    GATEWAY_URL: str = os.getenv("GATEWAY_URL", "http://127.0.0.1:8000").rstrip("/")
    AUTH_SERVICE_URL: str = os.getenv("AUTH_SERVICE_URL", "http://127.0.0.1:8001").rstrip("/")
    MARKET_DATA_SERVICE_URL: str = os.getenv("MARKET_DATA_SERVICE_URL", "http://127.0.0.1:8002").rstrip("/")
    ENGINE_SERVICE_URL: str = os.getenv("ENGINE_SERVICE_URL", "http://127.0.0.1:8003").rstrip("/")
    BROKER_SERVICE_URL: str = os.getenv("BROKER_SERVICE_URL", "http://127.0.0.1:8004").rstrip("/")
    LEDGER_SERVICE_URL: str = os.getenv("LEDGER_SERVICE_URL", "http://127.0.0.1:8005").rstrip("/")
    AI_ASSISTANT_URL: str = os.getenv("AI_ASSISTANT_URL", "http://127.0.0.1:8006").rstrip("/")
    FRONTEND_URL: str = os.getenv("FRONTEND_URL", "http://127.0.0.1:8501").rstrip("/")

    # Rate Limiting & CORS
    AUTH_RATE_LIMIT_PER_MINUTE: int = int(os.getenv("AUTH_RATE_LIMIT_PER_MINUTE", "15"))
    BACKTEST_RATE_LIMIT_PER_MINUTE: int = int(os.getenv("BACKTEST_RATE_LIMIT_PER_MINUTE", "10"))
    AI_RATE_LIMIT_PER_MINUTE: int = int(os.getenv("AI_RATE_LIMIT_PER_MINUTE", "10"))
    ALLOWED_ORIGINS: str = os.getenv("ALLOWED_ORIGINS", "http://localhost:5173")

    # AIOps / Observability
    PROMETHEUS_URL: str = os.getenv("PROMETHEUS_URL", "http://127.0.0.1:9090").rstrip("/")
    CLOUDWATCH_LOG_GROUP: str = os.getenv("CLOUDWATCH_LOG_GROUP", "/tradeone/prod")
    HEALTH_CHECK_TOKEN: str = os.getenv("HEALTH_CHECK_TOKEN", "")

    # Zerodha Kite & Auto-Trader Scheduler
    KITE_API_KEY: str = os.getenv("KITE_API_KEY", "")
    KITE_API_SECRET: str = os.getenv("KITE_API_SECRET", "")
    AUTO_TRADE_WATCHLIST: str = os.getenv("AUTO_TRADE_WATCHLIST", "RELIANCE,TCS,INFY")
    AUTO_TRADE_DEFAULT_QTY: int = int(os.getenv("AUTO_TRADE_DEFAULT_QTY", "1"))
    ENABLE_AUTO_TRADE_SCHEDULER: bool = os.getenv("ENABLE_AUTO_TRADE_SCHEDULER", "true").lower() == "true"

    @property
    def database_url(self) -> str:
        if self.SQLSERVER_ODBC_STR:
            return f"mssql+pyodbc:///?odbc_connect={urllib.parse.quote_plus(self.SQLSERVER_ODBC_STR)}"
        if self.RAW_DATABASE_URL:
            url = self.RAW_DATABASE_URL.strip()
            if url.startswith("postgres://"):
                return "postgresql+psycopg2://" + url[len("postgres://"):]
            if url.startswith("postgresql://"):
                return "postgresql+psycopg2://" + url[len("postgresql://"):]
            return url
        return "sqlite:///./trade_one_local.db"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()

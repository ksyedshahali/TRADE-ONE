import logging
import time
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.exc import IntegrityError, OperationalError, ProgrammingError
from sqlalchemy.orm import declarative_base, sessionmaker
from shared.config import get_settings

logger = logging.getLogger("shared.database")

settings = get_settings()
db_url = settings.database_url

engine_kwargs = {"pool_pre_ping": True}
if db_url.startswith("sqlite"):
    engine_kwargs["connect_args"] = {"check_same_thread": False}
else:
    engine_kwargs["pool_size"] = 10
    engine_kwargs["max_overflow"] = 20
    if db_url.startswith("postgresql"):
        engine_kwargs["connect_args"] = {"connect_timeout": 2}

engine = create_engine(db_url, **engine_kwargs)

if db_url.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def ensure_schema_columns(target_engine=None) -> None:
    """Safely add newer nullable columns to pre-existing SQLite/PostgreSQL tables."""
    eng = target_engine or engine
    try:
        inspector = inspect(eng)
        tables = set(inspector.get_table_names())
        is_pg = eng.dialect.name == "postgresql"
        bool_type = "BOOLEAN" if is_pg else "INTEGER"

        with eng.begin() as conn:
            if "Users" in tables:
                u_cols = {c["name"] for c in inspector.get_columns("Users")}
                user_alters = [
                    ("KiteApiKeyEncrypted", "VARCHAR(512)"),
                    ("KiteApiSecretEncrypted", "VARCHAR(512)"),
                    ("AutoTradeEnabled", f"{bool_type} DEFAULT FALSE" if is_pg else f"{bool_type} DEFAULT 0"),
                    ("AutoTradeMode", "VARCHAR(20) DEFAULT 'PAPER'"),
                    ("AutoTradeWatchlist", "TEXT"),
                    ("AutoTradeStrategyID", "INTEGER"),
                    ("AutoTradeMarket", "VARCHAR(20) DEFAULT 'NSE'"),
                    ("LastWatchlistScanAt", "VARCHAR(40)"),
                    ("LastWatchlistScanJson", "TEXT"),
                ]
                for col_name, col_def in user_alters:
                    if col_name not in u_cols:
                        conn.execute(text(f'ALTER TABLE "Users" ADD COLUMN "{col_name}" {col_def}'))
                        logger.info(f"Added column {col_name} to Users")

            if "UserStrategies" in tables:
                s_cols = {c["name"] for c in inspector.get_columns("UserStrategies")}
                for col_name in ("BuyRule", "SellRule"):
                    if col_name not in s_cols:
                        conn.execute(text(f'ALTER TABLE "UserStrategies" ADD COLUMN "{col_name}" TEXT'))
                        logger.info(f"Added column {col_name} to UserStrategies")
    except Exception as exc:
        logger.warning(f"Schema column verification skipped: {exc}")


def init_db(max_attempts: int = 6, delay_seconds: float = 2.0) -> None:
    """Create tables if they do not exist (use Alembic for production migrations)."""
    import shared.models  # noqa: F401

    for attempt in range(1, max_attempts + 1):
        try:
            Base.metadata.create_all(bind=engine)
            ensure_schema_columns(engine)
            return
        except (OperationalError, IntegrityError, ProgrammingError) as exc:
            if attempt == max_attempts:
                raise
            logger.warning(f"Database init attempt {attempt}/{max_attempts} retrying: {exc}")
            time.sleep(delay_seconds)


def check_db_connection() -> bool:
    """Readiness probe helper verifying database connectivity."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False

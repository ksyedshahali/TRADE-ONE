import logging
import time
from sqlalchemy import create_engine, event, text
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


def init_db(max_attempts: int = 6, delay_seconds: float = 2.0) -> None:
    """Create tables if they do not exist (use Alembic for production migrations)."""
    import shared.models  # noqa: F401

    for attempt in range(1, max_attempts + 1):
        try:
            Base.metadata.create_all(bind=engine)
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

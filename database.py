import urllib.parse
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

odbc_str = 'DRIVER={ODBC Driver 17 for SQL Server};SERVER=localhost;DATABASE=TradeOneDB;Trusted_Connection=yes;'
engine = create_engine(f'mssql+pyodbc:///?odbc_connect={urllib.parse.quote_plus(odbc_str)}')
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


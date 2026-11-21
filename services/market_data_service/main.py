import datetime
from typing import Optional

from fastapi import FastAPI, HTTPException, Query

from shared.observability import attach_observability, setup_logging
from services.market_data_service.provider import get_historical_data

logger = setup_logging("market-data-service")

app = FastAPI(title="Trade One - Market Data Service", version="2.0.0")
attach_observability(app, "market-data-service")


@app.get("/market/historical/{ticker}")
def fetch_historical(
    ticker: str,
    start_date: Optional[datetime.date] = Query(default=None),
    end_date: Optional[datetime.date] = Query(default=None),
):
    df = get_historical_data(ticker=ticker, start_date=start_date, end_date=end_date)
    if df.empty:
        raise HTTPException(status_code=404, detail=f"No historical market data found for ticker '{ticker.upper()}'")

    records = []
    for dt, row in df.iterrows():
        records.append(
            {
                "Date": dt.isoformat() if hasattr(dt, "isoformat") else str(dt),
                "Open": float(row["Open"]),
                "High": float(row["High"]),
                "Low": float(row["Low"]),
                "Close": float(row["Close"]),
                "Volume": float(row["Volume"]),
            }
        )
    return {
        "ticker": ticker.strip().upper(),
        "count": len(records),
        "records": records,
    }

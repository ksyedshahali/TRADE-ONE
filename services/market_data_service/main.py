import datetime
from typing import Optional

from fastapi import FastAPI, HTTPException, Query

from shared.observability import attach_observability, setup_logging
from services.market_data_service.provider import get_historical_data, search_symbols

logger = setup_logging("market-data-service")

app = FastAPI(title="Trade One - Market Data Service", version="2.0.0")
attach_observability(app, "market-data-service")


@app.get("/market/search")
def search_market(
    q: str = Query(default="", min_length=0, max_length=60),
    market: str = Query(default="US"),
    limit: int = Query(default=12, ge=1, le=25),
):
    items = search_symbols(query=q, market=market, limit=limit)
    return {"query": q, "market": market, "results": items}


@app.get("/market/historical/{ticker}")
def fetch_historical(
    ticker: str,
    start_date: Optional[datetime.date] = Query(default=None),
    end_date: Optional[datetime.date] = Query(default=None),
    market: str = Query(default="NSE"),
    interval: str = Query(default="1d"),
    from_listing: bool = Query(default=False),
):
    try:
        df = get_historical_data(
            ticker=ticker,
            start_date=start_date,
            end_date=end_date,
            market=market,
            interval=interval,
            from_listing=from_listing,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if df.empty:
        raise HTTPException(
            status_code=404,
            detail=f"No historical market data found for ticker '{ticker.upper()}' ({market}, {interval})",
        )

    records = []
    for dt, row in df.iterrows():
        if hasattr(dt, "strftime") and interval in {"5m", "15m", "30m", "1h"}:
            dt_str = dt.strftime("%Y-%m-%d %H:%M")
        elif hasattr(dt, "isoformat"):
            dt_str = dt.isoformat()
        else:
            dt_str = str(dt)

        records.append(
            {
                "Date": dt_str,
                "Open": float(row["Open"]),
                "High": float(row["High"]),
                "Low": float(row["Low"]),
                "Close": float(row["Close"]),
                "Volume": float(row["Volume"]),
            }
        )
    return {
        "ticker": ticker.strip().upper(),
        "market": market,
        "interval": interval,
        "count": len(records),
        "records": records,
    }

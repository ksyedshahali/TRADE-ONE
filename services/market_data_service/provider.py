import datetime
import io
import os
import random
import time
from typing import Optional

import pandas as pd

from shared.config import get_settings
from shared.observability import setup_logging

logger = setup_logging("market-data-service")
settings = get_settings()

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data")
os.makedirs(DATA_DIR, exist_ok=True)


def _get_redis_client():
    if not settings.REDIS_URL:
        return None
    try:
        import redis
        client = redis.from_url(settings.REDIS_URL, decode_responses=True, socket_connect_timeout=1)
        client.ping()
        return client
    except Exception as exc:
        logger.warning(f"Redis unavailable, falling back to disk cache: {exc}")
        return None


def _fetch_from_nse(ticker: str, from_date: datetime.date, to_date: datetime.date) -> pd.DataFrame:
    """Fetch OHLCV data from NSE via jugaad_data with polite jitter."""
    from jugaad_data.nse import stock_df

    time.sleep(random.uniform(0.5, 1.5))
    df_raw = stock_df(symbol=ticker, from_date=from_date, to_date=to_date, series="EQ")
    if df_raw is None or df_raw.empty:
        return pd.DataFrame()

    dates = pd.to_datetime(df_raw["DATE"])
    if dates.dt.tz is None:
        dates = dates.dt.tz_localize("UTC").dt.tz_convert("Asia/Kolkata")
    else:
        dates = dates.dt.tz_convert("Asia/Kolkata")

    df_raw["DATE"] = dates.dt.date
    df_raw = df_raw.set_index("DATE").sort_index(ascending=True)
    df_raw = df_raw.rename(
        columns={"OPEN": "Open", "HIGH": "High", "LOW": "Low", "CLOSE": "Close", "VOLUME": "Volume"}
    )
    df = df_raw[["Open", "High", "Low", "Close", "Volume"]]
    return df[df["Volume"] > 0].dropna()


def _fetch_from_yfinance_fallback(ticker: str, from_date: datetime.date, to_date: datetime.date) -> pd.DataFrame:
    """Fallback to Yahoo Finance (.NS suffix) if NSE directly throttles or blocks."""
    import yfinance as yf

    yf_symbol = ticker if "." in ticker else f"{ticker}.NS"
    df_raw = yf.download(
        yf_symbol,
        start=from_date.isoformat(),
        end=(to_date + datetime.timedelta(days=1)).isoformat(),
        progress=False,
        auto_adjust=False,
    )
    if df_raw is None or df_raw.empty:
        return pd.DataFrame()

    if isinstance(df_raw.columns, pd.MultiIndex):
        df_raw.columns = df_raw.columns.get_level_values(0)

    df = df_raw[["Open", "High", "Low", "Close", "Volume"]].copy()
    df.index = pd.to_datetime(df.index).date
    df.index.name = "DATE"
    df = df.sort_index(ascending=True)
    return df[df["Volume"] > 0].dropna()


def get_historical_data(
    ticker: str,
    start_date: Optional[datetime.date] = None,
    end_date: Optional[datetime.date] = None,
) -> pd.DataFrame:
    """Retrieve historical daily OHLCV via Redis -> local CSV -> NSE/yfinance incremental fetch."""
    ticker = ticker.strip().upper()
    if end_date is None:
        end_date = datetime.date.today()

    redis_key = f"tradeone:ohlcv:{ticker}:{end_date.isoformat()}"
    redis_client = _get_redis_client()

    # 1. Check Redis Cache
    if redis_client is not None:
        try:
            cached_csv = redis_client.get(redis_key)
            if cached_csv:
                df_redis = pd.read_csv(io.StringIO(cached_csv), index_col="DATE", parse_dates=True)
                df_redis.index = df_redis.index.date
                return _slice_range(df_redis, start_date, end_date)
        except Exception as exc:
            logger.warning(f"Redis read failed for {ticker}: {exc}")

    # 2. Check Local Disk Cache
    cache_path = os.path.join(DATA_DIR, f"{ticker}.csv")
    df_cached = pd.DataFrame()
    fetch_start = datetime.date(2005, 1, 1)

    if os.path.exists(cache_path):
        try:
            df_cached = pd.read_csv(cache_path, index_col="DATE", parse_dates=True)
            df_cached.index = df_cached.index.date
            if not df_cached.empty:
                last_date = df_cached.index[-1]
                if last_date >= end_date:
                    _write_redis(redis_client, redis_key, df_cached)
                    return _slice_range(df_cached, start_date, end_date)
                fetch_start = last_date + datetime.timedelta(days=1)
        except Exception as exc:
            logger.warning(f"Disk cache corrupt for {ticker}, rebuilding: {exc}")
            df_cached = pd.DataFrame()

    # 3. Network Fetch (NSE primary, yfinance fallback)
    df_new = pd.DataFrame()
    if fetch_start <= end_date:
        try:
            df_new = _fetch_from_nse(ticker, fetch_start, end_date)
        except Exception as exc:
            logger.warning(f"NSE fetch failed for {ticker}, attempting yfinance fallback: {exc}")
            try:
                df_new = _fetch_from_yfinance_fallback(ticker, fetch_start, end_date)
            except Exception as yf_exc:
                logger.error(f"Both NSE and yfinance failed for {ticker}: {yf_exc}")

    if not df_new.empty:
        if not df_cached.empty:
            df_combined = pd.concat([df_cached, df_new])
            df_combined = df_combined[~df_combined.index.duplicated(keep="last")].sort_index(ascending=True)
        else:
            df_combined = df_new
        df_combined.index.name = "DATE"
        df_combined.to_csv(cache_path)
        _write_redis(redis_client, redis_key, df_combined)
        return _slice_range(df_combined, start_date, end_date)

    if not df_cached.empty:
        _write_redis(redis_client, redis_key, df_cached)
        return _slice_range(df_cached, start_date, end_date)

    return pd.DataFrame()


def _write_redis(redis_client, key: str, df: pd.DataFrame) -> None:
    if redis_client is None or df.empty:
        return
    try:
        df_copy = df.copy()
        df_copy.index.name = "DATE"
        redis_client.setex(key, settings.MARKET_CACHE_TTL_SECONDS, df_copy.to_csv())
    except Exception as exc:
        logger.warning(f"Redis write failed for {key}: {exc}")


def _slice_range(
    df: pd.DataFrame,
    start_date: Optional[datetime.date],
    end_date: Optional[datetime.date],
) -> pd.DataFrame:
    if df.empty:
        return df
    sliced = df
    if start_date is not None:
        sliced = sliced[sliced.index >= start_date]
    if end_date is not None:
        sliced = sliced[sliced.index <= end_date]
    return sliced.copy()

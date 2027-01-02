import csv
import datetime
import io
import json
import os
import random
import time
import urllib.error
import urllib.request
from typing import Any, Optional

import pandas as pd
from prometheus_client import Counter

from shared.config import get_settings
from shared.observability import setup_logging
from shared.rule_parser import validate_ticker_symbol

logger = setup_logging("market-data-service")
settings = get_settings()

MARKET_CACHE_REQUESTS_TOTAL = Counter(
    "tradeone_market_cache_requests_total",
    "Market data cache lookups by result and tier",
    ["result", "tier"],
)

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "data")
os.makedirs(DATA_DIR, exist_ok=True)

INTRADAY_INTERVALS = {"5m", "15m", "30m", "1h"}
VALID_INTERVALS = {"5m", "15m", "30m", "1h", "1d", "1wk", "1mo"}
MARKET_SUFFIXES = {
    "NSE": ".NS",
    "INDIA (NSE)": ".NS",
    "BSE": ".BO",
    "INDIA (BSE)": ".BO",
    "US": "",
    "USA": "",
    "US (NASDAQ/NYSE)": "",
    "US (NASDAQ)": "",
    "US (NYSE)": "",
    "NASDAQ": "",
    "NYSE": "",
}


TICKER_DIRECTORY_TTL_SECONDS = 86400
TICKER_DIRECTORY_FALLBACK_COOLDOWN_SECONDS = 900

NSE_EQUITY_CSV_URLS = (
    "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv",
    "https://archives.nseindia.com/content/equities/EQUITY_L.csv",
)
NASDAQ_LISTED_URL = "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt"
OTHER_LISTED_URL = "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt"

_ALLOWED_NSE_SERIES = {"EQ", "BE", "BZ", "SM", "ST"}
_OTHER_EXCHANGE_NAMES = {
    "N": "NYSE",
    "A": "NYSE American",
    "P": "NYSE Arca",
    "Z": "Cboe BZX",
    "V": "IEX",
}
_ticker_dir_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def _strip_exchange_suffix(ticker: str, market_code: str) -> str:
    clean = (ticker or "").strip().upper()
    if market_code == "NSE" and clean.endswith(".NS"):
        return clean[:-3]
    if market_code == "BSE" and clean.endswith(".BO"):
        return clean[:-3]
    return clean


def _normalize_market(market: str) -> tuple[str, str]:
    key = (market or "NSE").strip().upper()
    suffix = MARKET_SUFFIXES.get(key, ".NS")
    if suffix == "":
        code = "US"
    elif suffix == ".BO":
        code = "BSE"
    else:
        code = "NSE"
    return code, suffix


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
    """Fetch daily OHLCV data from NSE via jugaad_data with polite jitter."""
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


def _fetch_from_yfinance(
    ticker: str,
    from_date: Optional[datetime.date],
    to_date: datetime.date,
    suffix: str = ".NS",
    interval: str = "1d",
    from_listing: bool = False,
) -> pd.DataFrame:
    """Fetch OHLCV data from Yahoo Finance across NSE/BSE/US and 5m..1mo intervals."""
    import yfinance as yf

    if suffix == "" and "." in ticker:
        yf_symbol = ticker.replace(".", "-")
    else:
        yf_symbol = ticker if "." in ticker else f"{ticker}{suffix}"
    is_intraday = interval in INTRADAY_INTERVALS

    kwargs: dict = {
        "interval": interval,
        "progress": False,
        "auto_adjust": False,
        "threads": False,
    }

    if from_listing and not is_intraday:
        kwargs["period"] = "max"
    else:
        today = datetime.date.today()
        effective_end = min(to_date, today)
        if from_date is None:
            if interval in {"5m", "15m", "30m"}:
                from_date = effective_end - datetime.timedelta(days=59)
            elif interval == "1h":
                from_date = effective_end - datetime.timedelta(days=729)
            else:
                from_date = datetime.date(1995, 1, 1)
        elif interval in {"5m", "15m", "30m"}:
            min_allowed = today - datetime.timedelta(days=59)
            from_date = max(from_date, min_allowed)
        elif interval == "1h":
            min_allowed = today - datetime.timedelta(days=729)
            from_date = max(from_date, min_allowed)

        kwargs["start"] = from_date.isoformat()
        kwargs["end"] = (effective_end + datetime.timedelta(days=1)).isoformat()

    df_raw = yf.download(yf_symbol, **kwargs)
    if df_raw is None or df_raw.empty:
        hist_kwargs = {k: v for k, v in kwargs.items() if k not in {"progress", "threads"}}
        df_raw = yf.Ticker(yf_symbol).history(**hist_kwargs)
    if df_raw is None or df_raw.empty:
        return pd.DataFrame()

    if isinstance(df_raw.columns, pd.MultiIndex):
        df_raw.columns = df_raw.columns.get_level_values(0)

    df = df_raw[["Open", "High", "Low", "Close", "Volume"]].copy()
    idx = pd.to_datetime(df.index)
    if is_intraday:
        target_tz = "America/New_York" if suffix == "" else "Asia/Kolkata"
        if idx.tz is not None:
            idx = idx.tz_convert(target_tz).tz_localize(None)
        df.index = idx
    else:
        df.index = idx.date

    df.index.name = "DATE"
    df = df.sort_index(ascending=True)
    return df[df["Volume"] > 0].dropna()


def _empty_ticker_directory(market_code: str) -> dict[str, Any]:
    return {
        "market": market_code,
        "source": "fallback",
        "cached": False,
        "updated_at": None,
        "count": 0,
        "tickers": [],
    }


def _fetch_remote_text(
    url: str,
    *,
    referer: Optional[str] = None,
    timeout: float = 10.0,
) -> Optional[str]:
    """Fetch plain-text/CSV feed safely; 403/network blocks return None quietly for silent fallback."""
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "text/csv,text/plain,application/xhtml+xml,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status_code = getattr(resp, "status", 200)
            if status_code == 403:
                logger.info(f"Upstream ticker feed returned HTTP 403 for {url}; using fallback")
                return None
            if status_code and status_code >= 400:
                logger.info(f"Upstream ticker feed returned HTTP {status_code} for {url}; using fallback")
                return None
            raw_bytes = resp.read()
        return raw_bytes.decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        if exc.code == 403:
            logger.info(f"Upstream ticker feed returned HTTP 403 for {url}; falling back silently")
        else:
            logger.info(f"Upstream ticker feed HTTP {exc.code} for {url}; using fallback")
        return None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        logger.info(f"Upstream ticker feed unavailable for {url}: {exc}")
        return None


def _parse_nse_equity_csv(raw_csv: str) -> list[dict[str, str]]:
    """Parse NSE EQUITY_L.csv into validated {symbol, name, exchange} rows."""
    cleaned = (raw_csv or "").lstrip("\ufeff").strip()
    if not cleaned:
        return []
    reader = csv.DictReader(io.StringIO(cleaned))
    items: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in reader:
        if not isinstance(row, dict):
            continue
        norm = {(k or "").strip().upper(): (v or "").strip() for k, v in row.items()}
        series = (norm.get("SERIES") or "").upper()
        if series and series not in _ALLOWED_NSE_SERIES:
            continue
        raw_sym = norm.get("SYMBOL") or ""
        try:
            sym = validate_ticker_symbol(raw_sym)
        except ValueError:
            continue
        if sym in seen:
            continue
        seen.add(sym)
        name = (norm.get("NAME OF COMPANY") or sym)[:120].strip() or sym
        items.append({"symbol": sym, "name": name, "exchange": "NSE"})
    return items


def _parse_nasdaq_trader_txt(raw_txt: str, *, other_listed: bool = False) -> list[dict[str, str]]:
    """Parse Nasdaq Trader nasdaqlisted.txt / otherlisted.txt into validated ticker rows."""
    cleaned = (raw_txt or "").lstrip("\ufeff").strip()
    if not cleaned:
        return []
    reader = csv.DictReader(io.StringIO(cleaned), delimiter="|")
    items: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in reader:
        if not isinstance(row, dict):
            continue
        norm = {(k or "").strip().upper(): (v or "").strip() for k, v in row.items()}
        if other_listed:
            raw_sym = norm.get("ACT SYMBOL") or norm.get("CQS SYMBOL") or ""
        else:
            raw_sym = norm.get("SYMBOL") or ""
        if not raw_sym or raw_sym.upper().startswith("FILE CREATION TIME"):
            continue
        if (norm.get("TEST ISSUE") or "").upper() == "Y":
            continue
        try:
            sym = validate_ticker_symbol(raw_sym)
        except ValueError:
            continue
        if sym in seen:
            continue
        seen.add(sym)
        name = (norm.get("SECURITY NAME") or sym)[:120].strip() or sym
        if other_listed:
            exch_code = (norm.get("EXCHANGE") or "").upper()
            exchange = _OTHER_EXCHANGE_NAMES.get(exch_code, "NYSE")
        else:
            exchange = "NASDAQ"
        items.append({"symbol": sym, "name": name, "exchange": exchange})
    return items


def _fetch_nse_directory() -> Optional[list[dict[str, str]]]:
    for url in NSE_EQUITY_CSV_URLS:
        raw_csv = _fetch_remote_text(url, referer="https://www.nseindia.com/")
        if raw_csv:
            parsed = _parse_nse_equity_csv(raw_csv)
            if parsed:
                return parsed
    return None


def _fetch_us_directory() -> Optional[list[dict[str, str]]]:
    nasdaq_raw = _fetch_remote_text(NASDAQ_LISTED_URL)
    other_raw = _fetch_remote_text(OTHER_LISTED_URL)
    combined: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in _parse_nasdaq_trader_txt(nasdaq_raw or "", other_listed=False):
        if row["symbol"] not in seen:
            seen.add(row["symbol"])
            combined.append(row)
    for row in _parse_nasdaq_trader_txt(other_raw or "", other_listed=True):
        if row["symbol"] not in seen:
            seen.add(row["symbol"])
            combined.append(row)
    return combined or None


def get_ticker_directory(market: str = "NSE") -> dict[str, Any]:
    """Return 24h Redis-cached exchange ticker list, failing over silently on upstream/403 errors."""
    market_code, _ = _normalize_market(market)
    if market_code == "BSE":
        return _empty_ticker_directory("BSE")

    cache_key = f"tradeone:tickers:{market_code}:v1"
    cooldown_key = f"tradeone:tickers:{market_code}:cooldown"
    redis_client = _get_redis_client()

    if redis_client is not None:
        try:
            raw_cached = redis_client.get(cache_key)
            if raw_cached:
                parsed = json.loads(raw_cached)
                if isinstance(parsed, dict) and isinstance(parsed.get("tickers"), list) and parsed["tickers"]:
                    return {**parsed, "cached": True}
            if redis_client.get(cooldown_key):
                return _empty_ticker_directory(market_code)
        except Exception as exc:
            logger.warning(f"Redis ticker directory read failed for {market_code}: {exc}")
    else:
        entry = _ticker_dir_cache.get(market_code)
        if entry is not None:
            expires_at, cached_payload = entry
            if time.time() < expires_at:
                return {**cached_payload, "cached": bool(cached_payload.get("tickers"))}

    items = _fetch_nse_directory() if market_code == "NSE" else _fetch_us_directory()
    if not items:
        fallback = _empty_ticker_directory(market_code)
        if redis_client is not None:
            try:
                redis_client.set(cooldown_key, "1", ex=TICKER_DIRECTORY_FALLBACK_COOLDOWN_SECONDS)
            except Exception as exc:
                logger.warning(f"Redis cooldown write failed for {market_code}: {exc}")
        else:
            _ticker_dir_cache[market_code] = (
                time.time() + TICKER_DIRECTORY_FALLBACK_COOLDOWN_SECONDS,
                fallback,
            )
        return fallback

    updated_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
    payload: dict[str, Any] = {
        "market": market_code,
        "source": "nse_live" if market_code == "NSE" else "nasdaq_trader",
        "cached": False,
        "updated_at": updated_at,
        "count": len(items),
        "tickers": items,
    }
    if redis_client is not None:
        try:
            redis_client.set(cache_key, json.dumps(payload), ex=TICKER_DIRECTORY_TTL_SECONDS)
        except Exception as exc:
            logger.warning(f"Redis ticker directory write failed for {market_code}: {exc}")
    else:
        _ticker_dir_cache[market_code] = (time.time() + TICKER_DIRECTORY_TTL_SECONDS, payload)
    return payload


def _is_weekend_only_range(start_d: datetime.date, end_d: datetime.date) -> bool:
    if start_d > end_d or (end_d - start_d).days > 4:
        return False
    cur = start_d
    while cur <= end_d:
        if cur.weekday() < 5:
            return False
        cur += datetime.timedelta(days=1)
    return True


def get_historical_data(
    ticker: str,
    start_date: Optional[datetime.date] = None,
    end_date: Optional[datetime.date] = None,
    market: str = "NSE",
    interval: str = "1d",
    from_listing: bool = False,
) -> pd.DataFrame:
    """Retrieve historical OHLCV via Redis -> local CSV -> NSE/yfinance."""
    ticker = validate_ticker_symbol(ticker)
    if interval not in VALID_INTERVALS:
        interval = "1d"
    market_code, suffix = _normalize_market(market)
    canonical_ticker = _strip_exchange_suffix(ticker, market_code)
    is_intraday = interval in INTRADAY_INTERVALS

    if end_date is None:
        end_date = datetime.date.today()

    # For intraday, BSE, US, weekly/monthly, or full IPO history: Redis -> Disk CSV -> yfinance
    if is_intraday or market_code != "NSE" or interval != "1d" or from_listing:
        cache_tag = f"{market_code}_{interval}"
        range_tag = "max" if from_listing else str(start_date)
        redis_key = f"tradeone:ohlcv:{canonical_ticker}:{cache_tag}:{end_date.isoformat()}:{range_tag}"
        redis_client = _get_redis_client()

        if redis_client is not None:
            try:
                cached_csv = redis_client.get(redis_key)
                if cached_csv:
                    df_redis = pd.read_csv(io.StringIO(cached_csv), index_col="DATE", parse_dates=True)
                    if not is_intraday:
                        df_redis.index = df_redis.index.date
                    MARKET_CACHE_REQUESTS_TOTAL.labels(result="hit", tier="redis").inc()
                    return _slice_range(df_redis, None if from_listing else start_date, end_date, is_intraday)
            except Exception as exc:
                logger.warning(f"Redis read failed for {canonical_ticker}: {exc}")

        disk_cache_name = (
            f"{canonical_ticker}_{cache_tag}_max.csv"
            if from_listing
            else f"{canonical_ticker}_{cache_tag}.csv"
        )
        disk_cache_path = os.path.join(DATA_DIR, disk_cache_name)
        df_disk = pd.DataFrame()
        effective_end = min(end_date, datetime.date.today())
        if not is_intraday and os.path.exists(disk_cache_path):
            try:
                df_disk = pd.read_csv(disk_cache_path, index_col="DATE", parse_dates=True)
                df_disk.index = df_disk.index.date
                if not df_disk.empty:
                    last_date = df_disk.index[-1]
                    needs_earlier = (
                        not from_listing
                        and start_date is not None
                        and start_date < df_disk.index[0]
                    )
                    cache_fresh = (time.time() - os.path.getmtime(disk_cache_path)) < settings.MARKET_CACHE_TTL_SECONDS
                    covers_end = (
                        last_date >= effective_end
                        or _is_weekend_only_range(last_date + datetime.timedelta(days=1), effective_end)
                        or (
                            cache_fresh
                            and last_date >= effective_end - datetime.timedelta(days=4)
                            and (start_date is None or last_date >= start_date)
                        )
                    )
                    if not needs_earlier and covers_end:
                        _write_redis(redis_client, redis_key, df_disk)
                        MARKET_CACHE_REQUESTS_TOTAL.labels(result="hit", tier="disk").inc()
                        return _slice_range(df_disk, None if from_listing else start_date, end_date, False)
            except Exception as exc:
                logger.warning(f"Disk cache read failed for {canonical_ticker} ({cache_tag}): {exc}")
                df_disk = pd.DataFrame()

        try:
            df = _fetch_from_yfinance(
                ticker=canonical_ticker,
                from_date=start_date,
                to_date=end_date,
                suffix=suffix,
                interval=interval,
                from_listing=from_listing,
            )
            MARKET_CACHE_REQUESTS_TOTAL.labels(result="miss", tier="upstream").inc()
            if not df.empty:
                if not is_intraday:
                    df_to_save = df
                    if not df_disk.empty and not from_listing:
                        df_to_save = pd.concat([df_disk, df])
                        df_to_save = df_to_save[~df_to_save.index.duplicated(keep="last")].sort_index(ascending=True)
                    try:
                        df_save = df_to_save.copy()
                        df_save.index.name = "DATE"
                        df_save.to_csv(disk_cache_path)
                    except Exception as disk_exc:
                        logger.warning(f"Disk cache write failed for {canonical_ticker}: {disk_exc}")
                    _write_redis(redis_client, redis_key, df_to_save)
                    return _slice_range(df_to_save, None if from_listing else start_date, end_date, False)
                _write_redis(redis_client, redis_key, df)
                return _slice_range(df, None if from_listing else start_date, end_date, is_intraday)
        except Exception as exc:
            MARKET_CACHE_REQUESTS_TOTAL.labels(result="miss", tier="upstream").inc()
            logger.error(f"yfinance fetch failed for {canonical_ticker} ({market_code}, {interval}): {exc}")

        if not df_disk.empty:
            _write_redis(redis_client, redis_key, df_disk)
            MARKET_CACHE_REQUESTS_TOTAL.labels(result="hit", tier="disk").inc()
            return _slice_range(df_disk, None if from_listing else start_date, end_date, False)
        return pd.DataFrame()

    # Default daily NSE path with Redis + incremental local CSV cache
    redis_key = f"tradeone:ohlcv:{canonical_ticker}:NSE_1d:{end_date.isoformat()}"
    redis_client = _get_redis_client()

    if redis_client is not None:
        try:
            cached_csv = redis_client.get(redis_key)
            if cached_csv:
                df_redis = pd.read_csv(io.StringIO(cached_csv), index_col="DATE", parse_dates=True)
                df_redis.index = df_redis.index.date
                if start_date is None or df_redis.empty or df_redis.index[0] <= start_date:
                    MARKET_CACHE_REQUESTS_TOTAL.labels(result="hit", tier="redis").inc()
                    return _slice_range(df_redis, start_date, end_date, False)
        except Exception as exc:
            logger.warning(f"Redis read failed for {canonical_ticker}: {exc}")

    cache_path = os.path.join(DATA_DIR, f"{canonical_ticker}.csv")
    df_cached = pd.DataFrame()
    effective_end = min(end_date, datetime.date.today())
    fetch_start = min(start_date, datetime.date(2005, 1, 1)) if start_date else datetime.date(2005, 1, 1)

    needs_earlier = False
    if os.path.exists(cache_path):
        try:
            df_cached = pd.read_csv(cache_path, index_col="DATE", parse_dates=True)
            df_cached.index = df_cached.index.date
            if not df_cached.empty:
                needs_earlier = start_date is not None and start_date < df_cached.index[0]
                last_date = df_cached.index[-1]
                cache_fresh = (time.time() - os.path.getmtime(cache_path)) < settings.MARKET_CACHE_TTL_SECONDS
                if not needs_earlier and (last_date >= effective_end or cache_fresh):
                    _write_redis(redis_client, redis_key, df_cached)
                    MARKET_CACHE_REQUESTS_TOTAL.labels(result="hit", tier="disk").inc()
                    return _slice_range(df_cached, start_date, end_date, False)
                fetch_start = start_date if needs_earlier else (last_date + datetime.timedelta(days=1))
        except Exception as exc:
            logger.warning(f"Disk cache corrupt for {canonical_ticker}, rebuilding: {exc}")
            df_cached = pd.DataFrame()

    if not df_cached.empty and not needs_earlier and _is_weekend_only_range(fetch_start, effective_end):
        _write_redis(redis_client, redis_key, df_cached)
        MARKET_CACHE_REQUESTS_TOTAL.labels(result="hit", tier="disk").inc()
        return _slice_range(df_cached, start_date, end_date, False)

    df_new = pd.DataFrame()
    if fetch_start <= effective_end:
        requested_start = start_date if (start_date is not None and df_cached.empty) else fetch_start
        span_days = (effective_end - requested_start).days
        if span_days > 365:
            # Multi-year uncached NSE lookups resolve cleanly via Yahoo Finance (.NS) in one call
            # instead of chunking decades synchronously via jugaad_data.
            try:
                df_new = _fetch_from_yfinance(canonical_ticker, fetch_start, effective_end, suffix=".NS", interval="1d")
            except Exception as yf_exc:
                logger.warning(f"yfinance NSE fetch failed for {canonical_ticker}.NS, attempting jugaad_data fallback: {yf_exc}")
            if df_new.empty:
                try:
                    df_new = _fetch_from_nse(canonical_ticker, fetch_start, effective_end)
                except Exception as nse_exc:
                    logger.error(f"Both yfinance and NSE failed for {canonical_ticker}: {nse_exc}")
        else:
            try:
                df_new = _fetch_from_nse(canonical_ticker, fetch_start, effective_end)
            except Exception as exc:
                logger.warning(f"NSE fetch failed for {canonical_ticker}, attempting yfinance fallback: {exc}")
            if df_new.empty:
                try:
                    df_new = _fetch_from_yfinance(canonical_ticker, fetch_start, effective_end, suffix=".NS", interval="1d")
                except Exception as yf_exc:
                    logger.error(f"Both NSE and yfinance failed for {canonical_ticker}: {yf_exc}")

    if not df_new.empty:
        if not df_cached.empty:
            df_combined = pd.concat([df_cached, df_new])
            df_combined = df_combined[~df_combined.index.duplicated(keep="last")].sort_index(ascending=True)
        else:
            df_combined = df_new
        df_combined.index.name = "DATE"
        df_combined.to_csv(cache_path)
        _write_redis(redis_client, redis_key, df_combined)
        MARKET_CACHE_REQUESTS_TOTAL.labels(result="miss", tier="upstream").inc()
        return _slice_range(df_combined, start_date, end_date, False)

    if not df_cached.empty:
        _write_redis(redis_client, redis_key, df_cached)
        MARKET_CACHE_REQUESTS_TOTAL.labels(result="hit", tier="disk").inc()
        return _slice_range(df_cached, start_date, end_date, False)

    MARKET_CACHE_REQUESTS_TOTAL.labels(result="miss", tier="upstream").inc()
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
    is_intraday: bool,
) -> pd.DataFrame:
    if df.empty:
        return df
    sliced = df
    idx_dates = pd.to_datetime(sliced.index).date if is_intraday else sliced.index
    mask = pd.Series(True, index=sliced.index)
    if start_date is not None:
        mask &= idx_dates >= start_date
    if end_date is not None:
        mask &= idx_dates <= end_date
    return sliced.loc[mask].copy()

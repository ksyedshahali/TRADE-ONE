import asyncio
from types import SimpleNamespace
from typing import Optional

import pytest
from fastapi import HTTPException
from redis.exceptions import RedisError

from services.engine_service import main as engine_main
from services.engine_service.concurrency import BacktestConcurrencySemaphore


class FakeAsyncRedis:
    """In-memory stand-in for the Redis ZSET Lua semaphore."""

    def __init__(self, fail_with: Optional[Exception] = None):
        self.fail_with = fail_with
        self.zsets: dict[str, dict[str, float]] = {}

    async def eval(self, script, numkeys, key, now, expires_at, max_slots, ttl, token):
        if self.fail_with:
            raise self.fail_with
        now_f = float(now)
        exp_f = float(expires_at)
        limit = int(max_slots)
        bucket = self.zsets.setdefault(key, {})
        for existing_tok in [k for k, score in bucket.items() if score <= now_f]:
            del bucket[existing_tok]
        if len(bucket) < limit:
            bucket[token] = exp_f
            return 1
        return 0

    async def zrem(self, key, token):
        if self.fail_with:
            raise self.fail_with
        self.zsets.get(key, {}).pop(token, None)
        return 1


def test_redis_semaphore_enforces_cap_and_releases():
    fake = FakeAsyncRedis()
    sem = BacktestConcurrencySemaphore(max_concurrency=2, ttl_seconds=60, redis_client=fake)

    async def _run():
        t1 = await sem.acquire()
        t2 = await sem.acquire()
        t3 = await sem.acquire()
        assert t1 and t1.startswith("redis:")
        assert t2 and t2.startswith("redis:")
        assert t3 is None

        await sem.release(t1)
        t4 = await sem.acquire()
        assert t4 and t4.startswith("redis:")
        await sem.release(t2)
        await sem.release(t4)
        assert fake.zsets[sem.key] == {}

    asyncio.run(_run())


def test_redis_semaphore_reaps_expired_slots():
    fake = FakeAsyncRedis()
    sem = BacktestConcurrencySemaphore(max_concurrency=1, ttl_seconds=60, redis_client=fake)
    # Simulate a leaked slot from a crashed worker whose expiry is in the past
    fake.zsets[sem.key] = {"redis:crashed-worker": 1.0}

    async def _run():
        t1 = await sem.acquire()
        assert t1 is not None
        assert "redis:crashed-worker" not in fake.zsets[sem.key]
        await sem.release(t1)

    asyncio.run(_run())


def test_redis_error_falls_back_to_local_limiter():
    broken = FakeAsyncRedis(fail_with=RedisError("connection refused"))
    sem = BacktestConcurrencySemaphore(max_concurrency=1, ttl_seconds=60, redis_client=broken)

    async def _run():
        t1 = await sem.acquire()
        t2 = await sem.acquire()
        assert t1 and t1.startswith("local:")
        assert t2 is None
        await sem.release(t1)
        t3 = await sem.acquire()
        assert t3 and t3.startswith("local:")
        await sem.release(t3)

    asyncio.run(_run())


def test_execute_backtest_returns_429_when_saturated_and_releases_on_error(monkeypatch):
    sem = BacktestConcurrencySemaphore(redis_url="", max_concurrency=1, ttl_seconds=60)
    monkeypatch.setattr(engine_main, "backtest_semaphore", sem)

    req = SimpleNamespace(
        data_only=True,
        strategy_name="SMA_9",
        tickers=["RELIANCE"],
        allocation_strategy="equal",
        total_capital=100000.0,
        fixed_limit=10000.0,
        buy_rule=None,
        sell_rule=None,
    )

    async def _boom(client, ticker, request):
        raise RuntimeError("simulated crash")

    monkeypatch.setattr(engine_main, "_process_backtest_ticker", _boom)

    async def _run():
        # Hold the only slot -> execute_backtest must reject with 429 + Retry-After
        held = await sem.acquire()
        assert held is not None
        with pytest.raises(HTTPException) as exc_info:
            await engine_main.execute_backtest(req)
        assert exc_info.value.status_code == 429
        assert exc_info.value.headers == {"Retry-After": "5"}

        # Release slot, then verify an internal crash still releases the slot cleanly
        await sem.release(held)
        with pytest.raises(RuntimeError, match="simulated crash"):
            await engine_main.execute_backtest(req)

        # Slot must be free again
        reacquired = await sem.acquire()
        assert reacquired is not None
        await sem.release(reacquired)

    asyncio.run(_run())

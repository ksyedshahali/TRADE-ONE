import logging
import os
import time
import uuid
from typing import Any, Optional

import redis.asyncio as aioredis
from redis.exceptions import RedisError

logger = logging.getLogger("engine-service.concurrency")

# Atomic Redis ZSET counting semaphore:
# 1) Prune expired slots (self-heals after crashes/OOMs)
# 2) Acquire slot if active count < max_slots
_ACQUIRE_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local expires_at = tonumber(ARGV[2])
local max_slots = tonumber(ARGV[3])
local ttl = tonumber(ARGV[4])
local token = ARGV[5]

redis.call("ZREMRANGEBYSCORE", key, "-inf", now)
if redis.call("ZCARD", key) < max_slots then
    redis.call("ZADD", key, expires_at, token)
    redis.call("EXPIRE", key, ttl + 60)
    return 1
end
return 0
"""


class BacktestConcurrencySemaphore:
    """Distributed Redis semaphore with TTL self-healing and in-process fallback."""

    def __init__(
        self,
        redis_url: str = "",
        key: str = "tradeone:sem:backtest",
        max_concurrency: int = 2,
        ttl_seconds: int = 180,
        redis_client: Optional[Any] = None,
    ) -> None:
        self.redis_url = redis_url.strip()
        self.key = key
        self.max_concurrency = max(1, int(max_concurrency))
        self.ttl_seconds = max(10, int(ttl_seconds))
        self._client = redis_client
        self._local_slots: dict[str, float] = {}

    @classmethod
    def from_env(cls) -> "BacktestConcurrencySemaphore":
        return cls(
            redis_url=os.getenv("REDIS_URL", ""),
            key=os.getenv("BACKTEST_SEM_KEY", "tradeone:sem:backtest"),
            max_concurrency=int(os.getenv("BACKTEST_MAX_CONCURRENCY", "2")),
            ttl_seconds=int(os.getenv("BACKTEST_LOCK_TTL_SECONDS", "180")),
        )

    def _get_client(self) -> Optional[Any]:
        if self._client is not None:
            return self._client
        if not self.redis_url:
            return None
        self._client = aioredis.from_url(
            self.redis_url,
            decode_responses=True,
            socket_connect_timeout=1.0,
            socket_timeout=1.0,
        )
        return self._client

    def _acquire_local(self, now: float) -> Optional[str]:
        expired = [tok for tok, exp in self._local_slots.items() if exp <= now]
        for tok in expired:
            del self._local_slots[tok]
        if len(self._local_slots) >= self.max_concurrency:
            return None
        token = f"local:{uuid.uuid4().hex}"
        self._local_slots[token] = now + self.ttl_seconds
        return token

    async def acquire(self) -> Optional[str]:
        now = time.time()
        expires_at = now + self.ttl_seconds
        client = self._get_client()

        if client is not None:
            token = f"redis:{uuid.uuid4().hex}"
            try:
                acquired = await client.eval(
                    _ACQUIRE_LUA,
                    1,
                    self.key,
                    str(now),
                    str(expires_at),
                    str(self.max_concurrency),
                    str(self.ttl_seconds),
                    token,
                )
                return token if int(acquired) == 1 else None
            except (RedisError, OSError) as exc:
                logger.warning(
                    "Redis semaphore unavailable (%s); falling back to local limiter",
                    exc,
                )

        return self._acquire_local(now)

    async def release(self, token: Optional[str]) -> None:
        if not token:
            return
        if token.startswith("local:"):
            self._local_slots.pop(token, None)
            return

        client = self._get_client()
        if client is None:
            return
        try:
            await client.zrem(self.key, token)
        except (RedisError, OSError) as exc:
            logger.warning("Failed to release Redis semaphore token %s: %s", token, exc)

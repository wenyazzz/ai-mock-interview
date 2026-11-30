import hashlib
import time
from collections import defaultdict, deque

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import settings

# Redis shares limits across API processes; local buckets cover temporary outages.
_buckets: dict[str, deque[float]] = defaultdict(deque)
_redis: Redis | None = None


def redis_client() -> Redis:
    global _redis
    if _redis is None:
        _redis = Redis.from_url(settings.redis_url, socket_connect_timeout=1, socket_timeout=1)
    return _redis


async def check_redis_connection() -> None:
    await redis_client().ping()


async def close_limits() -> None:
    global _redis
    client, _redis = _redis, None
    if client is not None:
        await client.aclose()


async def allow_request(scope: str, subject: str, limit: int, period: int) -> bool:
    digest = hashlib.sha256(subject.encode()).hexdigest()
    now = time.time()
    key = f"rate:{scope}:{digest}:{int(now // period)}"
    try:
        count = await redis_client().eval(
            "local n = redis.call('INCR', KEYS[1]); if n == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end; return n",
            1,
            key,
            period,
        )
        return int(count) <= limit
    except RedisError:
        # Redis unavailability still leaves a process-local abuse limit.
        pass
    bucket = _buckets[key]
    while bucket and bucket[0] <= now - period:
        bucket.popleft()
    if len(bucket) >= limit:
        return False
    bucket.append(now)
    if len(_buckets) > 10000:
        for old_key in list(_buckets):
            if not _buckets[old_key] or _buckets[old_key][-1] <= now - 900:
                _buckets.pop(old_key, None)
    return True


def clear_limits():
    _buckets.clear()

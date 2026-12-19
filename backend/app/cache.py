"""Cache: Redis when REDIS_URL is configured and reachable, otherwise an in-process TTL cache."""
from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from .config import get_settings

log = logging.getLogger(__name__)


class _MemoryCache:
    backend = "memory"

    def __init__(self, max_items: int = 2000):
        self._d: dict[str, tuple[float, str]] = {}
        self._lock = threading.Lock()
        self._max = max_items

    def get(self, key: str) -> str | None:
        with self._lock:
            v = self._d.get(key)
            if not v:
                return None
            if v[0] < time.time():
                self._d.pop(key, None)
                return None
            return v[1]

    def set(self, key: str, value: str, ttl: int) -> None:
        with self._lock:
            if len(self._d) >= self._max:
                for k in sorted(self._d, key=lambda k: self._d[k][0])[: self._max // 10]:
                    self._d.pop(k, None)
            self._d[key] = (time.time() + ttl, value)

    def delete_prefix(self, prefix: str) -> None:
        with self._lock:
            for k in [k for k in self._d if k.startswith(prefix)]:
                self._d.pop(k, None)

    def incr(self, key: str, ttl: int) -> int:
        with self._lock:
            now = time.time()
            exp, val = self._d.get(key, (now + ttl, "0"))
            if exp < now:
                exp, val = now + ttl, "0"
            n = int(val) + 1
            self._d[key] = (exp, str(n))
            return n


class _RedisCache:
    backend = "redis"

    def __init__(self, url: str):
        import redis  # optional dependency
        self.r = redis.Redis.from_url(url, socket_timeout=2, decode_responses=True)
        self.r.ping()

    def get(self, key):
        return self.r.get(key)

    def set(self, key, value, ttl):
        self.r.set(key, value, ex=ttl)

    def delete_prefix(self, prefix):
        for k in self.r.scan_iter(f"{prefix}*"):
            self.r.delete(k)

    def incr(self, key, ttl):
        p = self.r.pipeline()
        p.incr(key)
        p.expire(key, ttl, nx=True)
        return int(p.execute()[0])


def _build():
    url = get_settings().redis_url
    if url:
        try:
            return _RedisCache(url)
        except Exception as e:  # pragma: no cover - depends on infra
            log.warning("Redis unavailable (%s); falling back to in-memory cache", e)
    return _MemoryCache()


cache = _build()


def jsonable(o):
    """numpy / NaN / datetime safe conversion for JSON."""
    import math
    from datetime import date, datetime

    import numpy as np
    if isinstance(o, dict):
        return {str(k): jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple, set)):
        return [jsonable(v) for v in o]
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, (float, np.floating)):
        f = float(o)
        return None if math.isnan(f) or math.isinf(f) else f
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, np.ndarray):
        return jsonable(o.tolist())
    if isinstance(o, datetime):
        return o.isoformat() + ("Z" if o.tzinfo is None else "")
    if isinstance(o, date):
        return o.isoformat()
    return o


def cached(key: str, ttl: int, fn: Callable[[], Any]) -> Any:
    hit = cache.get(key)
    if hit is not None:
        return json.loads(hit)
    val = jsonable(fn())
    cache.set(key, json.dumps(val, default=str), ttl)
    return val


def invalidate_analytics() -> None:
    cache.delete_prefix("an:")


def incr(key: str, ttl: int) -> int:
    return cache.incr(key, ttl)

